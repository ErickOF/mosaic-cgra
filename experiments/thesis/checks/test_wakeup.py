"""Independent checks of the anticipated wake-up calendar and its request agent."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cases import scenarios
import wakeup

SETTINGS = dict(wake_latency=17, off_latency=16, margin=2, minimum_off=64)


def power(tile, cycle, state, good=1, ack=1):
    return dict(kind="power", tile=tile, cycle=cycle, state=list(state), power_good=good,
                isolation_ack=ack, phase="kernel")


class PlanTests(unittest.TestCase):
    def test_request_is_first_use_minus_latency_minus_margin(self):
        result = wakeup.plan({3: [[100, 150]]}, [[3]], **SETTINGS)
        wake, off = result["requests"]
        self.assertEqual((wake["state"], wake["cycle"], wake["clipped"]),
                         (wakeup.ACTIVE, 100 - 17 - 2, 0))
        self.assertEqual((off["state"], off["cycle"]), (wakeup.OFF, 152))

    def test_unannounced_work_cannot_be_anticipated(self):
        wake = wakeup.plan({3: [[5, 50]]}, [[3]], **SETTINGS)["requests"][0]
        self.assertEqual((wake["cycle"], wake["clipped"]), (0, 14))
        wake = wakeup.plan({3: [[5, 50]]}, [[3]], notice=20, **SETTINGS)["requests"][0]
        self.assertEqual((wake["cycle"], wake["clipped"]), (-14, 0))

    def test_unused_domain_stays_off(self):
        result = wakeup.plan({3: [[100, 150]]}, [[3], [4, 5]], **SETTINGS)
        self.assertEqual({r["tile"] for r in result["requests"]}, {3})

    def test_one_wake_at_a_time_ends_before_the_deadline_without_overlap(self):
        domain = list(range(7))
        result = wakeup.plan({0: [[300, 400]]}, [domain], parallel=1, **SETTINGS)
        starts = [r["cycle"] for r in result["requests"] if r["state"] == wakeup.ACTIVE]
        self.assertEqual(len(starts), 7)
        self.assertEqual(max(starts) + 17 + 2, 300)
        for a, b in zip(starts, starts[1:]):
            self.assertGreater(b - a, 17)

    def test_gap_is_used_only_when_it_pays_the_round_trip(self):
        for gap, expected in ((99, 1), (101, 2)):
            calendar = {3: [[100, 200], [200 + gap, 400]]}
            wakes = [r for r in wakeup.plan(calendar, [[3]], **SETTINGS)["requests"]
                     if r["state"] == wakeup.ACTIVE]
            self.assertEqual(len(wakes), expected, gap)

    def test_domain_window_covers_every_member(self):
        result = wakeup.plan({3: [[100, 150]], 4: [[160, 200]]}, [[3, 4]], **SETTINGS)
        self.assertEqual(result["domains"][0]["windows"], [[100, 200]])

    def test_uses_end_when_the_shell_reports_idle(self):
        trace = [dict(kind="body_use", tile=3, cycle=c) for c in (110, 118)] + [
            power(3, 126, (wakeup.STALLED, 1, 0)), power(3, 190, (wakeup.IDLE, 1, 0))]
        self.assertEqual(wakeup.uses(trace, [3, 4], 100, 500), {3: [[10, 90]], 4: []})


class AgentTests(unittest.TestCase):
    def run_agent(self, agent, answer, cycles=40):
        for cycle in range(cycles):
            values = agent.drive(cycle)
            observed = {}
            for name in agent.names():
                tile = int(name.split("_")[2])
                observed[name] = answer(tile, name, cycle, values)
            agent.observe(observed, cycle)

    def test_waits_for_ready_and_holds_the_request(self):
        agent = wakeup.PowerAgent()
        agent.add(3, wakeup.ACTIVE, 5)
        seen = []

        def answer(tile, name, cycle, values):
            seen.append((cycle, values[f"i_tile_{tile}_power_request_valid"]))
            return int(cycle >= 9) if name.endswith("ready") else int(
                name.endswith("response_valid") and cycle >= 20)

        self.run_agent(agent, answer)
        op = agent.log[0]
        self.assertEqual((op["requested"], op["accepted"], op["done"]), (5, 9, 20))
        self.assertTrue(all(valid == (cycle <= 9) for cycle, valid in seen))

    def test_parallel_limit(self):
        agent = wakeup.PowerAgent(parallel=1)
        for tile in (1, 2):
            agent.add(tile, wakeup.ACTIVE, 0)
        started = {}

        def answer(tile, name, cycle, values):
            started.setdefault(tile, cycle)
            return int(name.endswith("ready") or name.endswith("response_valid")
                       and cycle >= started[tile] + 5)

        self.run_agent(agent, answer)
        first, second = agent.log
        self.assertGreater(second["requested"], first["done"])

    def test_rejected_off_is_retried_and_rejected_wake_fails(self):
        agent = wakeup.PowerAgent()
        agent.add(3, wakeup.OFF, 0)
        self.run_agent(agent, lambda tile, name, cycle, values: int(
            cycle < 10 if name.endswith("error") else True))
        self.assertEqual([op["error"] for op in agent.log][-1], False)
        self.assertGreater(sum(op["error"] for op in agent.log), 0)
        agent = wakeup.PowerAgent()
        agent.add(3, wakeup.ACTIVE, 0)
        with self.assertRaises(AssertionError):
            self.run_agent(agent, lambda *_: 1)

    def test_needed_tile_drops_an_overdue_off_only(self):
        agent = wakeup.PowerAgent()
        agent.add(3, wakeup.OFF, 10)
        agent.add(3, wakeup.OFF, 90)
        agent.cancel_off(3, 20)
        self.assertEqual([op["planned"] for op in agent.queue], [90])


    def test_calendar_stops_while_the_program_waits(self):
        agent = wakeup.PowerAgent()
        agent.add(3, wakeup.OFF, 90, origin="calendar")
        agent.add(4, wakeup.ACTIVE, 90, origin="demand")
        agent.postpone(7)
        self.assertEqual({op["tile"]: op["planned"] for op in agent.queue}, {3: 97, 4: 90})

    def test_waiting_work_brings_forward_only_its_next_wake(self):
        agent = wakeup.PowerAgent()
        for cycle in (30, 200):
            agent.add(3, wakeup.ACTIVE, cycle, origin="calendar")
        agent.hurry(3, 10)
        self.assertEqual([op["planned"] for op in agent.queue], [10, 200])
        agent.drive(10)
        agent.hurry(3, 11)
        self.assertEqual([op["planned"] for op in agent.queue], [200])

    def test_held_domain_is_not_switched_off(self):
        agent = wakeup.PowerAgent([[3, 4], [5]])
        for tile in (4, 5):
            agent.add(tile, wakeup.OFF, 0)
        agent.hold(3)
        self.assertEqual({n for n, v in agent.drive(0).items() if n.endswith("valid") and v},
                         {"i_tile_5_power_request_valid"})
        agent.started(3)
        status = "o_tile_3_status_power_state"
        idle = {name: 0 for name in agent.names()}
        agent.observe(idle | {status: wakeup.IDLE}, 1)     # not running yet
        self.assertTrue(agent.in_use(4))
        agent.observe(idle | {status: wakeup.STALLED}, 2)
        agent.observe(idle | {status: wakeup.IDLE}, 3)
        self.assertFalse(agent.in_use(4))
        self.assertIn("i_tile_4_power_request_valid", agent.drive(4))


class EvidenceTests(unittest.TestCase):
    def test_powered_cycles(self):
        trace = [power(3, 10, (4, 0, 1)), power(3, 50, (5, 1, 1)), power(3, 90, (4, 0, 1))]
        self.assertEqual(wakeup.powered(trace, [3, 4], 20, 100), {3: 40, 4: 80})

    def test_sequence_violations_are_detected(self):
        good = [power(3, 1, (5, 1, 1)), power(3, 5, (5, 0, 1)), power(3, 9, (4, 0, 1), good=0),
                power(3, 20, (5, 1, 1), good=0), power(3, 30, (0, 1, 0))]
        self.assertEqual(wakeup.check_sequence(good, [3]), dict(off=1, on=1))
        with self.assertRaises(ValueError):
            wakeup.check_sequence([power(3, 5, (5, 0, 0))], [3])
        with self.assertRaises(ValueError):
            wakeup.check_sequence([*good[:4], power(3, 30, (0, 1, 0), good=0)], [3])
        with self.assertRaises(ValueError):
            wakeup.check_sequence([*good[:3], dict(kind="transfer", tile=3, cycle=12)], [3])

    def test_every_batch_starts_with_its_reference_on_the_same_arrival(self):
        batches = {}
        for job in scenarios("D0W"):
            batches.setdefault(job["batch"], []).append(job)
        for name, jobs in batches.items():
            self.assertEqual(jobs[0]["policy"], "always_on", name)
            for job in jobs[1:]:
                for key in ("case", "scenario", "prelude_cycles", "alignment", "memory_first"):
                    self.assertEqual(job.get(key), jobs[0].get(key), name)


if __name__ == "__main__":
    unittest.main()
