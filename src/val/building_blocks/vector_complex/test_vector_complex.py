"""PyUVM test of the combinational complex vector unit against the integer oracle."""

import json
import os
import random
from pathlib import Path

import cocotb
from cocotb.triggers import Timer
from pyuvm import test, uvm_test

from vector_complex import model

OPS = tuple(range(9, 16))


def env(name, default):
    return int(os.getenv('VECTOR_COMPLEX_' + name, str(default)), 0)


@test(timeout_time=120, timeout_unit='sec')
class VectorComplexTest(uvm_test):
    async def run_phase(self):
        self.raise_objection()
        lanes, width = env('NUM_LANES', 4), env('ELEMENT_WIDTH', 16)
        seed, cycles = env('SEED', 1), env('RANDOM_CYCLES', 1000)
        coverage_file = Path(os.environ['VECTOR_COMPLEX_COVERAGE_FILE'])
        rng = random.Random(seed)
        dut = cocotb.top
        mask_all = (1 << lanes) - 1
        half = width // 2
        seen = dict(overflow=0, saturated=0, illegal=0, partial=0, disabled=0, empty=0)
        ops_seen = set()
        checked = 0

        def words(count, mode):
            if mode == 0:
                return [rng.getrandbits(width) for _ in range(count)]
            edge = (1 << (half - 1), (1 << (half - 1)) - 1, 0, (1 << half) - 1, 1)
            return [rng.choice(edge) << half | rng.choice(edge) for _ in range(count)]

        async def check(op, a, b, c, mask, shift, saturate, enable=1):
            nonlocal checked
            pack = lambda v: sum(x << width * k for k, x in enumerate(v))  # noqa: E731
            dut.i_enable.value = enable
            dut.i_opcode.value = op
            dut.i_mask.value = mask
            dut.i_shift.value = shift
            dut.i_saturate.value = saturate
            dut.i_operand_a.value = pack(a)
            dut.i_operand_b.value = pack(b)
            dut.i_operand_c.value = pack(c)
            await Timer(2, unit='ns')
            legal = op in OPS
            got = int(dut.o_vector.value)
            if not enable or not legal:
                assert got == 0 and int(dut.o_overflow.value) == 0
                assert int(dut.o_illegal_operation.value) == int(bool(enable) and not legal)
                seen['disabled'] += not enable
                seen['illegal'] += bool(enable) and not legal
                return
            expected, overflow, saturated = model.evaluate(op, lanes, width, a, b, c, mask,
                                                           shift, saturate)
            assert got == pack(expected), (op, a, b, c, mask, shift, saturate, hex(got),
                                           hex(pack(expected)))
            assert int(dut.o_overflow.value) == overflow, (op, a, b, shift)
            assert int(dut.o_saturated.value) == saturated
            assert int(dut.o_illegal_operation.value) == 0
            ops_seen.add(op)
            seen['overflow'] += overflow != 0
            seen['saturated'] += saturated != 0
            seen['partial'] += 0 < mask < mask_all
            seen['empty'] += mask == 0
            checked += 1

        zero = [0] * lanes
        await check(9, zero, zero, zero, mask_all, 0, 0, enable=0)
        await check(8, zero, zero, zero, mask_all, 0, 0)
        await check(16, zero, zero, zero, mask_all, 0, 0)
        for op in OPS:
            for shift in range(0, min(2 * half, 31) + 1, max(1, half // 2)):
                for saturate in (0, 1):
                    for mode in (0, 1):
                        await check(op, words(lanes, mode), words(lanes, mode), words(lanes, mode),
                                    mask_all, shift, saturate)
            await check(op, words(lanes, 0), words(lanes, 0), words(lanes, 0), 0, 3, 1)
        for _ in range(cycles):
            await check(rng.choice(OPS), words(lanes, rng.getrandbits(1)),
                        words(lanes, rng.getrandbits(1)), words(lanes, rng.getrandbits(1)),
                        rng.getrandbits(lanes), rng.randrange(0, 2 * half), rng.getrandbits(1))
        goals = {f'op_{op}': op in ops_seen for op in OPS} | {
            'overflow': seen['overflow'] > 0, 'saturated': seen['saturated'] > 0,
            'illegal': seen['illegal'] > 0, 'disabled': seen['disabled'] > 0,
            'partial_mask': seen['partial'] > 0 or lanes == 1, 'empty_mask': seen['empty'] > 0}
        coverage_file.write_text(json.dumps(dict(
            status='PASS' if all(goals.values()) else 'FAIL', goals=goals,
            parameters=dict(NUM_LANES=lanes, ELEMENT_WIDTH=width), seed=seed,
            random_transactions=cycles, checked=checked, latency_registered_cycles=0,
            initiation_interval=1), indent=2) + '\n')
        assert all(goals.values()), goals
        self.drop_objection()
