"""PyUVM test of the combinational microscaling dot product against the exact oracle."""

import json
import os
import random
from pathlib import Path

import cocotb
from cocotb.triggers import Timer
from pyuvm import test, uvm_test

from vector_mx import model


def env(name, default):
    return int(os.getenv('VECTOR_MX_' + name, str(default)), 0)


@test(timeout_time=300, timeout_unit='sec')
class VectorMxTest(uvm_test):
    async def run_phase(self):
        self.raise_objection()
        lanes = env('NUM_TERMS', 4)
        seed, cycles = env('SEED', 1), env('RANDOM_CYCLES', 1000)
        coverage_file = Path(os.environ['VECTOR_MX_COVERAGE_FILE'])
        rng = random.Random(seed)
        dut = cocotb.top
        full = (1 << lanes) - 1
        seen = dict(invalid=set(), overflow=set(), underflow=set(), inexact=set(), nan_scale=0,
                    illegal=0, disabled=0, accumulate=0, empty=0, partial=0)
        formats_seen = set()
        checked = 0

        async def check(fmt, a, b, sa, sb, mask, accumulate, accumulator, enable=1):
            nonlocal checked
            pack = lambda v: sum(x << 8 * k for k, x in enumerate(v))  # noqa: E731
            dut.i_enable.value = enable
            dut.i_format.value = fmt
            dut.i_scale_a.value = sa
            dut.i_scale_b.value = sb
            dut.i_term_mask.value = mask
            dut.i_operand_a.value = pack(a)
            dut.i_operand_b.value = pack(b)
            dut.i_accumulate.value = accumulate
            dut.i_accumulator.value = accumulator
            await Timer(2, unit='ns')
            got = {n: int(getattr(dut, 'o_' + n).value) for n in
                   ('result', 'invalid', 'overflow', 'underflow', 'inexact', 'illegal_format')}
            if not enable or fmt > 5:
                assert got['result'] == 0 and not (got['invalid'] or got['overflow'] or
                                                   got['underflow'] or got['inexact'])
                assert got['illegal_format'] == int(bool(enable) and fmt > 5)
                seen['disabled'] += not enable
                seen['illegal'] += bool(enable) and fmt > 5
                return
            word, flags = model.dot(list(zip(a, b)), fmt, sa, sb, mask, accumulate, accumulator)
            assert got['result'] == word, (fmt, [hex(x) for x in a], [hex(x) for x in b], sa, sb,
                                           mask, accumulate, hex(accumulator), hex(got['result']),
                                           hex(word))
            for name in flags:
                assert got[name] == flags[name], (name, fmt, a, b, sa, sb, mask, got, flags)
                if flags[name]:
                    seen[name].add(fmt)
            assert got['illegal_format'] == 0
            formats_seen.add(fmt)
            seen['nan_scale'] += 255 in (sa, sb)
            seen['accumulate'] += accumulate
            seen['empty'] += mask == 0
            seen['partial'] += 0 < mask < full
            checked += 1

        zero = [0] * lanes
        await check(0, zero, zero, 127, 127, full, 0, 0, enable=0)
        await check(6, zero, zero, 127, 127, full, 0, 0)
        await check(7, zero, zero, 127, 127, full, 0, 0)
        words = (0x00, 0x01, 0x7f, 0x80, 0xff, 0x7e, 0x7b, 0x7c, 0x7d, 0x3f, 0x0f, 0x08, 0x07)
        scales = (127, 0, 1, 254, 100, 150, 119, 135, 255)
        for fmt in range(6):
            for x in words:
                for y in words:
                    await check(fmt, [x] * lanes, [y] * lanes, 127, 127, full, 0, 0)
            for sa in scales:
                for sb in (127, 1, 254):
                    await check(fmt, [rng.getrandbits(8) for _ in range(lanes)],
                                [rng.getrandbits(8) for _ in range(lanes)], sa, sb, full,
                                rng.getrandbits(1), rng.getrandbits(32))
            await check(fmt, words[:lanes] * (lanes // len(words) + 1),
                        words[1:lanes + 1] * (lanes // len(words) + 1), 127, 127, 0, 0, 0)
        for _ in range(cycles):
            fmt = rng.randrange(6)
            pick = lambda: rng.choice(words) if rng.random() < 0.3 else rng.getrandbits(8)  # noqa: E731
            await check(fmt, [pick() for _ in range(lanes)], [pick() for _ in range(lanes)],
                        rng.choice(scales) if rng.random() < 0.7 else rng.getrandbits(8),
                        rng.choice(scales) if rng.random() < 0.7 else rng.getrandbits(8),
                        rng.getrandbits(lanes), rng.getrandbits(1),
                        rng.choice((0x80000000, 0x3f800000, 0x7f7fffff, 0x7f800000,
                                    rng.getrandbits(32))))
        goals = {f'format_{n}': n in formats_seen for n in range(6)} | {
            'invalid': bool(seen['invalid']), 'overflow': bool(seen['overflow']),
            'underflow': bool(seen['underflow']), 'inexact': bool(seen['inexact']),
            'nan_scale': seen['nan_scale'] > 0, 'illegal_format': seen['illegal'] > 0,
            'disabled': seen['disabled'] > 0, 'accumulate': seen['accumulate'] > 0,
            'empty_mask': seen['empty'] > 0, 'partial_mask': seen['partial'] > 0 or lanes == 1}
        coverage_file.write_text(json.dumps(dict(
            status='PASS' if all(goals.values()) else 'FAIL', goals=goals,
            parameters=dict(NUM_TERMS=lanes), seed=seed, random_transactions=cycles,
            checked=checked, latency_registered_cycles=0, initiation_interval=1), indent=2) + '\n')
        assert all(goals.values()), goals
        self.drop_objection()
