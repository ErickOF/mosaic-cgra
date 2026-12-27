"""Static in-network reduction (spec 9.14, optional) on one router."""

import json
import os
import random

import cocotb
from cocotb.triggers import ReadOnly, Timer
from pyuvm import test, uvm_test

FIELDS = (
    'data keep head tail fragment_index vc source_node source_endpoint destination_node '
    'destination_endpoint context_id message_type traffic_class packet_id stream_last '
    'user_metadata error epoch'
).split()
WEST = 4


def width(name):
    return len(getattr(cocotb.top, name)) // 5


def part(value, port, bits):
    return (value >> (port * bits)) & ((1 << bits) - 1)


class Harness:
    def __init__(self, mask, message_type):
        self.top = cocotb.top
        self.mask = mask
        self.type = message_type
        self.inputs = {}
        self.out = []

    async def cycle(self):
        top = self.top
        await Timer(1, unit='ns')
        await ReadOnly()
        valid = int(top.o_out_valid.value)
        for port in range(5):
            if valid >> port & 1:
                self.out.append((port, {name: part(int(getattr(top, f'o_out_{name}').value), port,
                                                   width(f'o_out_{name}')) for name in FIELDS}))
        accepted = int(top.o_in_ready.value) & int(top.i_in_valid.value)
        await Timer(1, unit='ns')
        top.i_clk.value = 1
        await Timer(1, unit='ns')
        top.i_clk.value = 0
        for port in range(5):
            if accepted >> port & 1:
                self.inputs.pop(port, None)
        self.drive()

    def drive(self):
        top = self.top
        valid = 0
        values = {name: 0 for name in FIELDS}
        for port, f in self.inputs.items():
            valid |= 1 << port
            for name in FIELDS:
                values[name] |= f.get(name, 0) << (port * width(f'i_in_{name}'))
        top.i_in_valid.value = valid
        for name in FIELDS:
            getattr(top, f'i_in_{name}').value = values[name]

    def flit(self, data, packet, *, op=0, reduce=True, destination=0):
        return dict(data=data, keep=(1 << width('i_in_keep')) - 1, head=1, tail=1, vc=0,
                    source_node=5, destination_node=destination, packet_id=packet,
                    message_type=self.type if reduce else 1, user_metadata=op)

    async def offer(self, port, f):
        self.inputs[port] = f
        self.drive()

    async def run(self, cycles):
        for _ in range(cycles):
            await self.cycle()

    async def until_empty(self, limit=40):
        for _ in range(limit):
            if not self.inputs:
                return
            await self.cycle()
        raise AssertionError(('inputs not accepted', sorted(self.inputs)))


@test(timeout_time=1, timeout_unit='ms')
class ReductionTest(uvm_test):
    async def run_phase(self):
        self.raise_objection()
        top = cocotb.top
        mask = int(os.getenv('NOC_ROUTER_REDUCTION_MASK', '6'))
        message_type = int(os.getenv('NOC_ROUTER_REDUCTION_TYPE', '15'))
        rng = random.Random(int(os.getenv('NOC_ROUTER_REDUCTION_SEED', '1')))
        members = [p for p in range(5) if mask >> p & 1]
        for name in ('i_clk', 'i_drain', 'i_flush', 'i_error_clear', 'i_config_valid',
                     'i_config_port_enable', 'i_config_fault_port_mask', 'i_in_valid',
                     'i_in_parity', 'i_out_credit_valid', 'i_out_credit_vc', 'i_out_credit_epoch',
                     *(f'i_in_{name}' for name in FIELDS)):
            getattr(top, name).value = 0
        top.i_out_ready.value = 0x1f
        top.i_rstb.value = 0
        h = Harness(mask, message_type)
        await h.run(3)
        top.i_rstb.value = 1
        top.i_config_valid.value = 1
        top.i_config_port_enable.value = 0x1f
        for _ in range(10):
            await h.cycle()
            if int(top.o_config_accepted.value):
                break
        top.i_config_valid.value = 0
        await h.run(2)
        assert int(top.o_active_port_enable.value) == 0x1f
        checks = 0
        # Zero-load hop latency (published per hop in the global NoC contract):
        # clock edges from the edge that accepts a single-flit packet into an
        # empty router until the edge after which it is visible on the output.
        probe = next(p for p in range(4) if not mask >> p & 1)
        await h.offer(probe, h.flit(0x55, 300, reduce=False))
        edges = 0
        while h.inputs:
            await h.cycle()
            edges += 1
            assert edges < 10, 'probe not accepted'
        latency = 0
        while not h.out:
            await h.cycle()
            latency += 1
            assert latency < 20, 'probe not forwarded'
        expected = int(os.getenv('NOC_ROUTER_REDUCTION_HOP_CYCLES', '-1'))
        print('ZERO_LOAD_HOP_CYCLES', latency)
        assert expected < 0 or latency == expected, ('hop latency', latency, expected)
        h.out.clear()
        await h.run(4)
        checks += 1
        operations = {0: lambda a, b: (a + b) & 0xffffffff, 1: max, 2: min, 3: lambda a, b: a | b}
        for trial in range(16):
            op = trial % 4
            values = {p: rng.getrandbits(32) for p in members}
            packet = trial + 1
            # All but the last contribution wait: nothing leaves the router.
            for p in members[:-1]:
                await h.offer(p, h.flit(values[p], packet, op=op))
            await h.run(8)
            assert not h.out, ('partial reduction forwarded', h.out)
            # Ordinary traffic on a non-member input passes while contributions wait.
            if 0 not in members:
                await h.offer(0, h.flit(0x1234 + trial, 200, reduce=False))
                await h.until_empty()
                await h.run(6)
                assert [(port, f['data']) for port, f in h.out] == [(WEST, 0x1234 + trial)], h.out
                h.out.clear()
                checks += 1
            await h.offer(members[-1], h.flit(values[members[-1]], packet, op=op))
            await h.until_empty()
            await h.run(6)
            expected = values[members[0]]
            for p in members[1:]:
                expected = operations[op](expected, values[p])
            assert len(h.out) == 1, h.out
            port, f = h.out[0]
            assert port == WEST and f['data'] == expected and f['packet_id'] == packet, (
                op, values, h.out)
            assert f['message_type'] == message_type and f['user_metadata'] == op
            h.out.clear()
            checks += 1
        # Mismatched packet IDs never combine; flush discards the held heads.
        await h.offer(members[0], h.flit(1, 90))
        await h.offer(members[1], h.flit(2, 91))
        await h.run(10)
        assert not h.out, h.out
        h.inputs.clear()
        h.drive()
        top.i_flush.value = 1
        await h.cycle()
        top.i_flush.value = 0
        await h.run(4)
        assert not h.out and int(top.o_error.value) == 0
        checks += 1
        coverage = os.getenv('NOC_ROUTER_REDUCTION_COVERAGE_FILE')
        if coverage:
            with open(coverage, 'w', encoding='utf-8') as handle:
                json.dump(dict(status='PASS', checks=checks), handle)
        self.drop_objection()
