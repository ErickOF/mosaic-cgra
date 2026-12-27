"""Bad cases of one power request per domain, on real BCT and VCT shells."""

import json
import os
from pathlib import Path
import sys

import cocotb
from pyuvm import test, uvm_test

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validation.executor import ThesisExecutor
from cases import workload

ACTIVE, OFF, SAFE = 0, 4, 6
OK, REQUEST, BUSY, TILE, TIMEOUT = range(5)


class PowerGroupCases(ThesisExecutor):
    async def run_phase(self):
        self.raise_objection()
        reports = []
        self.compute = [i for i, t in self.tiles.items() if t["module"] in ("bct", "vct")]
        self.msts = [i for i, t in self.tiles.items() if t["module"] == "mst"]
        self.bct = next(i for i in self.compute if self.tiles[i]["module"] == "bct")
        self.vct = next(i for i in self.compute if self.tiles[i]["module"] == "vct")
        self.active_compute = [self.bct, self.vct]
        self.capacity = self.manifest["geometry"]["capacity"]
        self.job = dict(power_request="group", backpressure=False, policy="phase_aware")
        self.driver.backpressure = False
        for name in ("round_trip", "late_supply", "late_isolation", "missing_supply",
                     "missing_isolation", "started_tile", "illegal_request", "overlapped_groups",
                     "native_overlap", "configuration_overlap", "supply_sweep"):
            if os.environ.get("THESIS_POWER_CASE", name) != name:
                continue
            self.current = dict(windows={}, configuration_responses=[], descriptors=[])
            self.driver.stuck_peers, self.driver.faulted_tiles = {}, set()
            await self.reset()
            self.driver.phase = name
            detail = await getattr(self, name)() or {}
            reports.append(dict(case=name, status="PASS", **detail,
                                requests=self.current.get("power_requests", [])))
            print(f"power group {name}: PASS {detail}", flush=True)
        (self.output / "power_group.json").write_text(json.dumps(reports, indent=2) + "\n")
        Path(os.environ["THESIS_COVERAGE_FILE"]).write_text(json.dumps(dict(
            status="PASS", goals={r["case"]: True for r in reports})) + "\n")
        self.drop_objection()

    def level(self, name):
        return int(getattr(cocotb.top, name).value)

    def states(self):
        return {i: self.level(f"o_tile_{i}_status_power_state") for i in self.compute}

    def check(self, off=(), safe=()):
        """On means ACTIVE, STALLED or IDLE; supply and isolation must agree."""
        for ident, state in self.states().items():
            supply = self.level(f"o_tile_{ident}_body_power_enable")
            isolated = self.level(f"o_tile_{ident}_body_isolate")
            if ident in off:
                assert (state, supply, isolated) == (OFF, 0, 1), (ident, state, supply, isolated)
            elif ident in safe:
                assert state == SAFE and isolated == 1, (ident, state)
            else:
                assert state <= 2 and (supply, isolated) == (1, 0), (ident, state)

    def delay(self, ident, output, cycles):
        request = f"o_tile_{ident}_{output}"
        self.driver.peer_history[request] = [self.level(request)] * cycles

    def last(self):
        r = self.current["power_requests"][-1]
        return dict(cycles=r["answered_cycle"] - r["offered_cycle"])

    async def round_trip(self):
        await self.power_group(self.compute, OFF)
        self.check(off=self.compute)
        off = self.last()["cycles"]
        await self.power_group(self.compute, ACTIVE)
        self.check()
        on = self.last()["cycles"]
        # The other domain keeps its state.
        half = self.compute[: len(self.compute) // 2]
        await self.power_group(half, OFF)
        self.check(off=half)
        return dict(off_cycles=off, on_cycles=on)

    async def late_supply(self):
        await self.power_group(self.compute, OFF)
        self.delay(self.vct, "body_power_enable", 40)
        await self.power_group(self.compute, ACTIVE)
        self.check()
        return self.last()

    async def late_isolation(self):
        self.delay(self.bct, "body_isolate", 30)
        await self.power_group(self.compute, OFF)
        self.check(off=self.compute)
        return self.last()

    async def missing_supply(self):
        await self.power_group(self.compute, OFF)
        self.driver.stuck_peers = {f"i_tile_{self.vct}_body_power_good": 0}
        self.driver.faulted_tiles = {self.vct}
        await self.power_group(self.compute, ACTIVE, error=TILE, failed=[self.vct])
        self.check(safe=[self.vct])
        detail = self.last()
        # The rest of the domain still obeys; the faulted tile is refused, not waited for.
        rest = [i for i in self.compute if i != self.vct]
        await self.power_group(rest, OFF)
        self.check(off=rest, safe=[self.vct])
        return detail

    async def missing_isolation(self):
        self.driver.stuck_peers = {f"i_tile_{self.bct}_body_isolation_ack": 0}
        self.driver.faulted_tiles = {self.bct}
        await self.power_group(self.compute, OFF, error=TILE, failed=[self.bct])
        rest = [i for i in self.compute if i != self.bct]
        self.check(off=rest, safe=[self.bct])
        # Without the acknowledgement the supply is never removed.
        assert self.level(f"o_tile_{self.bct}_body_power_enable") == 1
        return self.last()

    async def started_tile(self):
        await self.provision_memory(bytearray(self.capacity))
        await self.configure(workload("axpy", 8))
        self.driver.phase = "started_tile"
        await self.request(self.bct, "runtime", 1)
        await self.power_group(self.compute, OFF, error=BUSY, failed=[self.bct])
        self.check()
        others = [i for i in self.compute if i != self.bct]
        await self.power_group(others, OFF)
        self.check(off=others)
        return self.last()

    async def illegal_request(self):
        await self.power_group([], OFF, error=REQUEST)
        await self.power_group(self.compute, 1, error=REQUEST, failed=self.compute)
        self.check()

    async def overlapped_groups(self):
        """The second request is offered while the first runs, and waits for its answer."""
        order = self.manifest["experiment"]["power_group"]["tiles"]
        full, port = (1 << len(order)) - 1, "power_group_"
        first = {f"i_{port}request_valid": 1, f"i_{port}request_mask": full,
                 f"i_{port}request_state": OFF, f"i_{port}request_tag": 1}
        await self.driver.cycle(first)
        second = first | {f"i_{port}request_state": ACTIVE, f"i_{port}request_tag": 2}
        names = [f"o_{port}{n}" for n in ("request_ready", "response_valid",
                                          "response_tag", "response_error_code")]
        answers, accepted = [], None
        for _ in range(300):
            observed = await self.driver.cycle(second if accepted is None else
                                               {f"i_{port}request_valid": 0}, names)
            if observed[names[1]]:
                answers.append((observed[names[2]], observed[names[3]], self.driver.cycles))
                if len(answers) == 1:
                    assert accepted is None, "second request accepted before the first answer"
                    self.check(off=self.compute)
            if accepted is None and observed[names[0]]:
                accepted = self.driver.cycles
            if len(answers) == 2:
                break
        assert [a[:2] for a in answers] == [(1, OK), (2, OK)], answers
        self.check()
        return dict(first=answers[0][2], second=answers[1][2])

    async def native_overlap(self):
        """A native OFF on a member waits for the group wake and is then served."""
        await self.power_group(self.compute, OFF)
        order = self.manifest["experiment"]["power_group"]["tiles"]
        port, native = "i_power_group_request_", f"tile_{self.bct}_power_"
        await self.driver.cycle({port + "valid": 1, port + "mask": (1 << len(order)) - 1,
                                 port + "state": ACTIVE, port + "tag": 9})
        values = {port + "valid": 0, f"i_{native}request_valid": 1,
                  f"i_{native}request_state": OFF}
        group = taken = answered = None
        for _ in range(300):
            observed = await self.driver.cycle(values, [
                "o_power_group_response_valid", "o_power_group_response_error_code",
                f"o_{native}request_ready", f"o_{native}response_valid",
                f"o_{native}response_error"])
            if observed["o_power_group_response_valid"]:
                assert observed["o_power_group_response_error_code"] == OK
                group = self.driver.cycles
            if taken is None and observed[f"o_{native}request_ready"]:
                taken = self.driver.cycles
                values = {f"i_{native}request_valid": 0}
            elif taken and observed[f"o_{native}response_valid"]:
                assert not observed[f"o_{native}response_error"]
                answered = self.driver.cycles
                break
        assert group and taken and answered and taken >= group, (group, taken, answered)
        self.check(off=[self.bct])
        return dict(group_answer=group, native_accept=taken)

    async def configuration_overlap(self):
        """A context selection accepted one cycle before the request does not disturb it."""
        await self.provision_memory(bytearray(self.capacity))
        await self.configure(workload("axpy", 8))
        self.driver.phase = "configuration_overlap"
        prefix = f"tile_{self.bct}_cfg_"
        ready = await self.driver.cycle({f"i_{prefix}request_valid": 1,
            f"i_{prefix}request_command": 3, f"i_{prefix}request_context_id": 0,
            f"i_{prefix}request_owner_id": 5, f"i_{prefix}request_tag": 77,
            f"i_{prefix}request_tile_id": self.bct}, [f"o_{prefix}request_ready"])
        assert ready[f"o_{prefix}request_ready"]
        self.driver.stuck_peers = {f"i_{prefix}request_valid": 0}
        await self.power_group(self.compute, OFF)
        self.check(off=self.compute)
        return self.last()

    async def supply_sweep(self):
        """Cycles of one domain against the modeled supply delay, for the three request styles."""
        domain = self.compute[: (len(self.compute) + 1) // 2]
        rows = []
        for delay in (0, 1, 3, 8, 16):
            self.driver.supply_delay = delay
            for ident in self.tiles:
                for output in ("body_power_enable", "body_isolate"):
                    self.delay(ident, output, delay)
            for mode in ("serial", "parallel", "group"):
                for state, action in ((OFF, "off"), (ACTIVE, "wake")):
                    self.current["power_requests"] = []
                    start = self.driver.cycles
                    self.job["power_request"], self.power_groups = mode, [domain]
                    await self.power_tiles(domain, state)
                    r = self.current["power_requests"]
                    rows.append(dict(delay=delay, mode=mode, action=action, tiles=len(domain),
                        cycles=self.driver.cycles - start,
                        accept=sum(x["accepted_cycle"] - x["offered_cycle"] for x in r),
                        answer=sum(x["answered_cycle"] - x["accepted_cycle"] for x in r),
                        bench_idle=sum(x["released_cycle"] - x["answered_cycle"] for x in r)))
                    await self.idle(delay + 2)
        self.driver.supply_delay = 3
        self.current["power_requests"] = []
        return dict(sweep=rows)


@test(timeout_time=20, timeout_unit="ms")
class PowerGroupTest(uvm_test):
    def build_phase(self):
        self.cases = PowerGroupCases("cases", self)
