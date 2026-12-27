"""Round-trip and error checks for link_width_adapter (spec 9.6 serialization)."""

import json
import os
import random

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge, Timer
from cocotb.clock import Clock
from pyuvm import test, uvm_test


def env(name, default):
    return int(os.getenv('LINK_WIDTH_ADAPTER_' + name, str(default)), 0)


@test(timeout_time=20, timeout_unit='ms')
class AdapterTest(uvm_test):
    async def run_phase(self):
        self.raise_objection()
        top = cocotb.top
        wide, link, meta = env('WIDE_WIDTH', 128), env('LINK_WIDTH', 32), env('METADATA_WIDTH', 8)
        serialize = env('SERIALIZE', 1)
        beats = -(-wide // link)
        rng = random.Random(env('SEED', 1))
        cocotb.start_soon(Clock(top.i_clk, 10, unit='ns').start())
        for name in ('i_flush', 'i_error_clear', 'i_wide_valid', 'i_wide_data', 'i_wide_metadata',
                     'i_wide_ready', 'i_link_valid', 'i_link_data', 'i_link_last',
                     'i_link_metadata', 'i_link_ready'):
            getattr(top, name).value = 0
        top.i_rstb.value = 0
        for _ in range(3):
            await RisingEdge(top.i_clk)
        top.i_rstb.value = 1
        goals = {}
        if serialize:
            await self.serializer(top, rng, wide, link, meta, beats, goals)
        else:
            await self.deserializer(top, rng, wide, link, meta, beats, goals)
        coverage = os.getenv('LINK_WIDTH_ADAPTER_COVERAGE_FILE')
        if coverage:
            with open(coverage, 'w', encoding='utf-8') as handle:
                json.dump(dict(status='PASS' if all(goals.values()) else 'FAIL', goals=goals),
                          handle)
        assert all(goals.values()), goals
        self.drop_objection()

    async def serializer(self, top, rng, wide, link, meta, beats, goals):
        sent, received, current = [], [], []
        pending = None
        for cycle in range(3000):
            await Timer(1, unit='ns')
            if pending is None and rng.random() < 0.6 and len(sent) < 300:
                pending = (rng.getrandbits(wide), rng.getrandbits(meta))
            top.i_wide_valid.value = int(pending is not None)
            if pending is not None:
                top.i_wide_data.value, top.i_wide_metadata.value = pending
            top.i_link_ready.value = int(rng.random() < 0.7)
            await ReadOnly()
            if top.o_link_valid.value and top.i_link_ready.value:
                current.append((int(top.o_link_data.value), int(top.o_link_metadata.value)))
                if top.o_link_last.value:
                    assert len(current) == beats, ('beat count', len(current))
                    value = sum(data << (k * link) for k, (data, _) in enumerate(current))
                    metas = {m for _, m in current}
                    assert len(metas) == 1, 'metadata changed within a value'
                    received.append((value, metas.pop()))
                    current = []
            if top.i_wide_valid.value and top.o_wide_ready.value:
                sent.append(pending)
                pending = None
            await RisingEdge(top.i_clk)
        assert received == sent[:len(received)] and len(sent) - len(received) <= 1
        goals.update(values=len(received) > 100, multi_beat=beats > 1 or len(received) > 0)

    async def deserializer(self, top, rng, wide, link, meta, beats, goals):
        expected, received, errors = [], [], 0
        sequence = []
        error_seen = False
        cases = dict(short=0, exact=0, overflow=0, excess=0)
        for cycle in range(4000):
            await Timer(1, unit='ns')
            if not sequence:
                kind = rng.choice(('short', 'exact', 'exact', 'overflow', 'excess'))
                if kind == 'excess' and wide % link == 0:
                    kind = 'exact'
                if kind == 'short' and beats == 1:
                    kind = 'exact'
                count = dict(short=rng.randrange(1, beats) if beats > 1 else 1, exact=beats,
                             overflow=beats + 1 + rng.randrange(2), excess=beats)[kind]
                m = rng.getrandbits(meta)
                datas = [rng.getrandbits(link) for _ in range(count)]
                if kind == 'excess':
                    datas[-1] |= 1 << (link - 1)
                elif kind != 'overflow' and wide % link and count == beats:
                    datas[-1] &= (1 << (wide % link)) - 1
                sequence = [(d, m, k == count - 1) for k, d in enumerate(datas)]
                if kind in ('short', 'exact'):
                    expected.append((sum(d << (k * link) for k, d in enumerate(datas)), m))
                cases[kind] += 1
            data, m, last = sequence[0]
            top.i_link_valid.value = 1
            top.i_link_data.value, top.i_link_metadata.value = data, m
            top.i_link_last.value = int(last)
            top.i_wide_ready.value = int(rng.random() < 0.7)
            await ReadOnly()
            if top.o_wide_valid.value and top.i_wide_ready.value:
                received.append((int(top.o_wide_data.value), int(top.o_wide_metadata.value)))
            if top.o_link_ready.value:
                sequence.pop(0)
            error_seen |= bool(top.o_error.value)
            await RisingEdge(top.i_clk)
        assert received == expected[:len(received)], 'reconstructed values differ'
        assert len(expected) - len(received) <= 1
        goals.update(values=len(received) > 50, overflow=cases['overflow'] > 0,
                     error_flag=error_seen, short=cases['short'] > 0 or beats == 1,
                     excess=cases['excess'] > 0 or wide % link == 0)
