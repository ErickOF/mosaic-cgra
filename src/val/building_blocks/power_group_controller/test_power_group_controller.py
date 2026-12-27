"""Directed and random checks of one power request for a set of tiles."""

import json
import os
import random

import cocotb
from cocotb.triggers import Timer
from pyuvm import test, uvm_test

ACTIVE, STALLED, IDLE, RETENTION, OFF, WAKEUP = range(6)
OK, REQUEST, BUSY, TILE, TIMEOUT = range(5)


def env(name, default):
    return int(os.getenv("POWER_GROUP_CONTROLLER_" + name, str(default)), 0)


class Tile:
    """Native shell peer: one request, one held response, no combinational answer."""

    def __init__(self):
        self.state, self.target, self.count = ACTIVE, ACTIVE, -1
        self.latency, self.work, self.refuse, self.hang = 3, False, False, False
        self.response, self.error, self.log = False, False, []

    def ready(self, response_ready):
        return self.count < 0 and (not self.response or response_ready)

    def clock(self, valid, state, response_ready, cycle, native):
        accept = valid and self.ready(response_ready)
        if self.response and response_ready:
            self.response = False
        if self.count > 0 and not self.hang:
            self.count -= 1
        elif self.count == 0 and not self.hang:
            self.count, self.response, self.error = -1, True, False
            self.state = self.target
        if accept:
            refused = (self.work or self.refuse) and state >= IDLE
            self.log.append((cycle, state, native, refused))
            if refused:
                self.response, self.error = True, True
            else:
                self.target, self.count = state, self.latency
                if state != self.state:
                    self.state = WAKEUP


@test(timeout_time=50, timeout_unit="ms")
class PowerGroupTest(uvm_test):
    async def run_phase(self):
        self.raise_objection()
        self.top = cocotb.top
        self.n, self.timeout = env("TILES", 4), env("TIMEOUT_CYCLES", 40)
        self.stagger, self.precheck = env("STAGGER_CYCLES", 0), env("PRECHECK", 1)
        self.gateable = env("GATEABLE_MASK", (1 << self.n) - 1)
        self.all = self.gateable
        self.rng = random.Random(env("SEED", 1))
        self.goals = {}
        await self.reset()
        await self.directed()
        await self.reset()
        await self.stress()
        with open(os.environ["POWER_GROUP_CONTROLLER_COVERAGE_FILE"], "w", encoding="utf-8") as f:
            json.dump(dict(status="PASS" if all(self.goals.values()) else "FAIL",
                           goals=self.goals), f)
        assert all(self.goals.values()), self.goals
        self.drop_objection()

    async def reset(self):
        self.tiles = [Tile() for _ in range(self.n)]
        self.cycle, self.native_valid = 0, [None] * self.n
        self.native_pending = [None] * self.n
        self.native_answers = [[] for _ in range(self.n)]
        self.native_accepts = [[] for _ in range(self.n)]
        self.group, self.response_ready, self.native_ready = None, 1, (1 << self.n) - 1
        self.top.i_rstb.value = 0
        for _ in range(3):
            await self.step()
        self.top.i_rstb.value = 1
        self.tiles = [Tile() for _ in range(self.n)]
        await self.step()

    async def step(self):
        """One clock. Drive at the low phase, observe before the edge, then update peers."""
        top, n = self.top, self.n
        pack = lambda items, w=1: sum(int(v) << (w * i) for i, v in enumerate(items))
        # Registers are unknown only until the first reset edge.
        resetting = self.cycle == 0
        read = lambda k: 0 if resetting and not getattr(top, k).value.is_resolvable \
            else int(getattr(top, k).value)
        top.i_clk.value = 0
        top.i_request_valid.value = int(self.group is not None)
        mask, state, tag = self.group or (0, 0, 0)
        top.i_request_mask.value, top.i_request_state.value = mask, state
        top.i_request_tag.value = tag
        top.i_response_ready.value = self.response_ready
        top.i_tile_request_valid.value = pack(v is not None for v in self.native_valid)
        top.i_tile_request_state.value = pack((v or 0 for v in self.native_valid), 3)
        top.i_tile_response_ready.value = self.native_ready
        top.i_shell_response_valid.value = pack(t.response for t in self.tiles)
        top.i_shell_response_error.value = pack(t.response and t.error for t in self.tiles)
        top.i_shell_power_state.value = pack((t.state for t in self.tiles), 3)
        await Timer(1, unit="ns")
        response_ready = read("o_shell_response_ready")
        top.i_shell_request_ready.value = pack(t.ready(response_ready >> i & 1)
                                               for i, t in enumerate(self.tiles))
        await Timer(1, unit="ns")
        offered = read("o_shell_request_valid")
        top.i_shell_quiescent.value = pack(not t.work and t.count < 0 and not t.response and
            not offered >> i & 1 for i, t in enumerate(self.tiles))
        await Timer(3, unit="ns")
        self.seen = {k: read(k) for k in (
            "o_request_ready", "o_response_valid", "o_response_error_code",
            "o_response_failed_mask", "o_response_tag", "o_busy", "o_tile_request_ready",
            "o_tile_response_valid", "o_shell_request_valid", "o_shell_request_state",
            "o_shell_response_ready")}
        s = self.seen
        reset = not int(top.i_rstb.value)
        top.i_clk.value = 1
        await Timer(5, unit="ns")
        self.cycle += 1
        if reset:
            return s
        for i, tile in enumerate(self.tiles):
            taken = self.native_valid[i] is not None and s["o_tile_request_ready"] >> i & 1
            if taken:
                self.native_accepts[i].append((self.cycle, self.native_valid[i]))
                assert self.native_pending[i] is None, "native request accepted twice"
                assert s["o_shell_request_state"] >> (3 * i) & 7 == self.native_valid[i]
                self.native_pending[i], self.native_valid[i] = self.native_valid[i], None
            if s["o_tile_response_valid"] >> i & 1 and self.native_ready >> i & 1:
                assert self.native_pending[i] is not None, ("answer without native request", i)
                self.native_answers[i].append((self.cycle, tile.error))
                self.native_pending[i] = None
            tile.clock(bool(s["o_shell_request_valid"] >> i & 1),
                       s["o_shell_request_state"] >> (3 * i) & 7,
                       bool(s["o_shell_response_ready"] >> i & 1), self.cycle, bool(taken))
        if self.group is not None and s["o_request_ready"]:
            self.group = None
        return s

    async def request(self, mask, state, *, limit=400):
        """Offer one group request; return (error, failed mask, cycles, accept cycle)."""
        self.tag = (getattr(self, "tag", 0) + 1) % 256
        tag, self.group = self.tag, (mask, state, self.tag)
        while self.group is not None:
            await self.step()
        start = self.cycle
        for _ in range(limit):
            s = await self.step()
            if s["o_response_valid"] and self.response_ready:
                assert s["o_response_tag"] == tag
                return s["o_response_error_code"], s["o_response_failed_mask"], self.cycle - start, start
        raise AssertionError(("group request without answer", mask, state))

    def states(self):
        return [t.state for t in self.tiles]

    async def directed(self):
        g, n, full = self.goals, self.n, self.all
        members = [i for i in range(n) if full >> i & 1]
        first, last = members[0], members[-1]
        counts = lambda: [len(t.log) for t in self.tiles]

        assert (await self.request(full, OFF))[:2] == (OK, 0)
        assert all(self.states()[i] == OFF for i in members)
        g["off_one_request"] = counts() == [int(i in members) for i in range(n)]
        # Already OFF: answered without touching a tile.
        before = counts()
        assert (await self.request(full, OFF))[:2] == (OK, 0) and counts() == before
        g["settled_skipped"] = True

        for tile in self.tiles:
            tile.log.clear()
        error, failed, cycles, _ = await self.request(full, ACTIVE)
        assert (error, failed) == (OK, 0) and all(self.states()[i] == ACTIVE for i in members)
        offers = [self.tiles[i].log[0][0] for i in members]
        gaps = {b - a for a, b in zip(offers, offers[1:])}
        assert gaps <= {self.stagger}, (offers, self.stagger)
        g["wake_spacing"] = True

        # Only part of the set moves.
        assert (await self.request(1 << last, OFF))[:2] == (OK, 0)
        assert self.states()[last] == OFF and all(self.states()[i] == ACTIVE for i in members[:-1])
        assert (await self.request(full, ACTIVE))[:2] == (OK, 0)
        g["subset"] = True

        before = counts()
        for mask, state in ((0, OFF), (full, STALLED), (full, IDLE), (full, 5), (full, 7),
                            *(((1 << n) - 1, OFF),) * (full != (1 << n) - 1)):
            assert (await self.request(mask, state))[:2] == (REQUEST, mask)
        g["illegal_untouched"] = counts() == before

        # Pending work. The check names the tile and leaves the domain on.
        self.tiles[last].work = True
        error, failed, _, _ = await self.request(full, OFF)
        if self.precheck:
            assert (error, failed) == (BUSY, 1 << last) and counts() == before
            assert all(s == ACTIVE for s in self.states())
        else:
            assert (error, failed) == (TILE, 1 << last)
            assert all(self.states()[i] == OFF for i in members[:-1])
        self.tiles[last].work = False
        assert (await self.request(full, ACTIVE))[:2] == (OK, 0)
        g["pending_work"] = True

        # Work that appears after the check: the tile itself refuses.
        self.tiles[first].refuse = True
        assert (await self.request(full, OFF))[:2] == (TILE, 1 << first)
        assert self.states()[first] == ACTIVE and all(self.states()[i] == OFF for i in members[1:])
        self.tiles[first].refuse = False
        assert (await self.request(full, ACTIVE))[:2] == (OK, 0)
        g["late_refusal_named"] = True

        # Late but inside the limit, then never.
        assert (await self.request(full, OFF))[:2] == (OK, 0)
        self.tiles[last].latency = self.timeout - 6
        error, failed, cycles, _ = await self.request(full, ACTIVE)
        assert (error, failed) == (OK, 0) and cycles >= self.timeout - 6
        g["late_answer"] = True
        self.tiles[last].latency = 3
        assert (await self.request(full, OFF))[:2] == (OK, 0)
        self.tiles[last].hang = True
        error, failed, cycles, _ = await self.request(full, ACTIVE)
        assert (error, failed) == (TIMEOUT, 1 << last), (error, failed)
        g["missing_answer"] = cycles <= self.timeout + 8 + self.stagger * len(members)
        # A request on the other tiles still works while that answer is missing.
        rest = full & ~(1 << last)
        if rest:
            assert (await self.request(rest, OFF))[:2] == (OK, 0)
            assert (await self.request(rest, ACTIVE))[:2] == (OK, 0)
        assert (await self.request(1 << last, OFF))[:2] == (TIMEOUT, 1 << last)
        # The old ACTIVE answer arrives now, while an OFF request waits: it must not count.
        self.tag += 1
        self.group = (1 << last, OFF, self.tag)
        for _ in range(4):
            await self.step()
        self.tiles[last].hang = False
        for _ in range(100):
            s = await self.step()
            if s["o_response_valid"]:
                break
        assert (s["o_response_error_code"], s["o_response_tag"]) == (OK, self.tag)
        g["stale_answer_ignored"] = self.states()[last] == OFF
        assert (await self.request(full, ACTIVE))[:2] == (OK, 0)

        # A second request waits for the first answer.
        self.response_ready = 0
        self.group = (full, OFF, 200)
        while self.group is not None:
            await self.step()
        self.group = (full, ACTIVE, 201)
        for _ in range(40 + self.stagger * n):
            s = await self.step()
            assert not s["o_request_ready"] and self.group is not None
        assert s["o_response_valid"] and s["o_response_tag"] == 200
        self.response_ready = 1
        for tag in (200, 201):
            for _ in range(100 + self.stagger * n):
                s = await self.step()
                if s["o_response_valid"]:
                    break
            assert (s["o_response_tag"], s["o_response_error_code"]) == (tag, OK)
        g["second_request_waits"] = all(self.states()[i] == ACTIVE for i in members)

        # A native request in flight finishes first; a new one waits for the group.
        self.tiles[first].latency = 8
        self.native_valid[first] = OFF
        await self.step()
        self.group = (full, ACTIVE, 210)
        await self.step()
        self.native_valid[last] = OFF
        blocked = 0
        for _ in range(200):
            s = await self.step()
            if s["o_response_valid"]:
                break
            blocked += self.native_valid[last] is not None
        # With one tile the waiting native OFF enters together with the group answer.
        assert s["o_response_error_code"] == OK
        assert self.states()[first] == ACTIVE or first == last
        for _ in range(20):
            await self.step()
        assert len(self.native_answers[first]) == 1 + (first == last)
        g["native_order"] = blocked > 0 and self.states()[last] == OFF
        self.tiles[first].latency = 3

        # Reset in the middle returns to idle.
        assert (await self.request(full, ACTIVE))[:2] == (OK, 0)
        self.group = (full, OFF, 220)
        for _ in range(4):
            await self.step()
        await self.reset()
        g["reset"] = not self.seen["o_busy"] and (await self.request(full, OFF))[:2] == (OK, 0)

    async def stress(self):
        rng, n = self.rng, self.n
        groups = natives = refusals = 0
        active, base = None, None
        for _ in range(6000):
            self.response_ready = int(rng.random() < 0.7)
            self.native_ready = sum(int(rng.random() < 0.8) << i for i in range(n))
            for i, tile in enumerate(self.tiles):
                if rng.random() < 0.1:
                    tile.latency, tile.refuse = rng.randrange(12), rng.random() < 0.2
                    tile.work = rng.random() < 0.15
                if self.native_valid[i] is None and self.native_pending[i] is None \
                        and rng.random() < 0.03:
                    self.native_valid[i] = rng.choice((ACTIVE, OFF, RETENTION))
            if active is None and self.group is None and rng.random() < 0.3:
                mask = rng.randrange(1, 1 << n) & self.gateable
                if mask:
                    self.group = active = (mask, rng.choice((ACTIVE, OFF, RETENTION)),
                                           rng.randrange(256))
                    accepted = False
            s = await self.step()
            if active and self.group is None and not accepted:
                accepted = True
                base = [len(t.log) for t in self.tiles]
                native_base = [len(a) for a in self.native_accepts]
                continue
            if active and accepted:
                mask, state, tag = active
                if s["o_busy"] and not s["o_response_valid"]:
                    held = [i for i in range(n) if mask >> i & 1]
                    assert all(len(self.native_accepts[i]) == native_base[i] for i in held), (
                        "native request entered a tile held by the group")
                if s["o_response_valid"] and self.response_ready:
                    assert s["o_response_tag"] == tag
                    code, failed = s["o_response_error_code"], s["o_response_failed_mask"]
                    asks = {i: [e for e in t.log[base[i]:] if not e[2]]
                            for i, t in enumerate(self.tiles)}
                    asked = [i for i in asks if asks[i]]
                    assert all(len(asks[i]) == 1 and asks[i][0][1] == state and mask >> i & 1
                               for i in asked), ("each tile is asked once", asks)
                    assert not failed & ~mask
                    if code == OK:
                        assert failed == 0 and not any(asks[i][0][3] for i in asked)
                    elif code == BUSY:
                        assert self.precheck and failed and not asked
                    else:
                        assert code == TILE and failed == sum(
                            1 << i for i in asked if asks[i][0][3])
                        refusals += 1
                    groups += 1
                    active = None
            natives = sum(map(len, self.native_answers))
        # Every accepted native request was answered natively.
        self.group, self.native_valid = None, [None] * n
        self.response_ready, self.native_ready = 1, (1 << n) - 1
        for _ in range(100 + self.stagger * n):
            await self.step()
        assert self.native_pending == [None] * n
        assert [len(a) for a in self.native_accepts] == [len(a) for a in self.native_answers]
        assert not self.seen["o_busy"]
        self.goals.update(random_groups=groups > 100, random_natives=natives > 100,
                          random_refusals=refusals > 3)
