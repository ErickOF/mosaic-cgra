"""PyUVM test of the registered SFT function unit against the bit-exact integer model."""

import json
import os
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge
from pyuvm import test, uvm_test

from sft_function_unit import model

NAMES = ('FUNCTION', 'INPUT_WIDTH', 'INPUT_FRACTION_WIDTH', 'OUTPUT_WIDTH',
         'OUTPUT_FRACTION_WIDTH', 'ASYNC_RESET')


def env(name, default):
    return int(os.getenv('SFT_FUNCTION_UNIT_' + name, str(default)), 0)


@test(timeout_time=60, timeout_unit='sec')
class SftFunctionUnitTest(uvm_test):
    async def run_phase(self):
        self.raise_objection()
        p = {name: env(name, dict(FUNCTION=0, INPUT_WIDTH=16, INPUT_FRACTION_WIDTH=8,
                                  OUTPUT_WIDTH=16, OUTPUT_FRACTION_WIDTH=12,
                                  ASYNC_RESET=0)[name]) for name in NAMES}
        seed, cycles = env('SEED', 1), env('RANDOM_CYCLES', 1000)
        coverage_file = Path(os.environ['SFT_FUNCTION_UNIT_COVERAGE_FILE'])
        rng = random.Random(seed)
        dut = cocotb.top
        iw, ow = p['INPUT_WIDTH'], p['OUTPUT_WIDTH']
        cocotb.start_soon(Clock(dut.i_clk, 10, unit='ns').start())
        dut.i_rstb.value = 0
        dut.i_flush.value = 0
        dut.i_request_valid.value = 0
        dut.i_result_ready.value = 0
        for name in ('i_request_operand', 'i_request_operand_b', 'i_request_input_signed',
                     'i_request_base', 'i_request_context_id', 'i_request_tag'):
            getattr(dut, name).value = 0
        await ClockCycles(dut.i_clk, 3)
        dut.i_rstb.value = 1
        await ClockCycles(dut.i_clk, 2)
        goals = dict(reset=int(dut.o_result_valid.value) == 0 and int(dut.o_request_ready.value) == 1)
        flags_seen = dict(saturated=0, invalid=0, zero=0)
        checked = 0

        async def request(a, b, signed_input, base, hold, flush_after=False):
            nonlocal checked
            await FallingEdge(dut.i_clk)
            assert int(dut.o_request_ready.value) == 1, 'unit busy before request'
            dut.i_request_operand.value = a
            dut.i_request_operand_b.value = b
            dut.i_request_input_signed.value = signed_input
            dut.i_request_base.value = base
            tag, context = rng.getrandbits(16), rng.getrandbits(8)
            dut.i_request_tag.value = tag
            dut.i_request_context_id.value = context
            dut.i_request_valid.value = 1
            dut.i_result_ready.value = 0
            await RisingEdge(dut.i_clk)
            await FallingEdge(dut.i_clk)
            dut.i_request_valid.value = 0
            # A second request while busy must be refused and not disturb the result.
            assert int(dut.o_result_valid.value) == 1 and int(dut.o_request_ready.value) == 0
            dut.i_request_valid.value = 1
            dut.i_request_operand.value = a ^ 1
            expected, flags = model.evaluate(p['FUNCTION'], a, b, iw, p['INPUT_FRACTION_WIDTH'],
                                             ow, p['OUTPUT_FRACTION_WIDTH'], base, signed_input)
            for _ in range(hold):
                await FallingEdge(dut.i_clk)
                assert int(dut.o_result_valid.value) == 1
                assert int(dut.o_result_data.value) == expected, (a, b, expected,
                                                                 int(dut.o_result_data.value))
            dut.i_request_valid.value = 0
            assert int(dut.o_result_data.value) == expected, (
                p, hex(a), hex(b), signed_input, base, hex(expected),
                hex(int(dut.o_result_data.value)))
            assert int(dut.o_result_saturated.value) == flags['saturated'], (hex(a), hex(b))
            assert int(dut.o_result_invalid.value) == flags.get('invalid', 0), (hex(a), hex(b))
            assert int(dut.o_result_zero.value) == flags.get('zero', 0), (hex(a), hex(b))
            assert int(dut.o_result_tag.value) == tag
            assert int(dut.o_result_context_id.value) == context
            for key in flags_seen:
                flags_seen[key] += flags.get(key, 0)
            if flush_after:
                dut.i_flush.value = 1
            else:
                dut.i_result_ready.value = 1
            await RisingEdge(dut.i_clk)
            await FallingEdge(dut.i_clk)
            dut.i_result_ready.value = 0
            dut.i_flush.value = 0
            assert int(dut.o_result_valid.value) == 0 and int(dut.o_request_ready.value) == 1
            checked += 1

        modulus = 1 << iw
        specials = [0, 1, 2, modulus - 1, modulus - 2, modulus // 2, modulus // 2 - 1,
                    modulus // 2 + 1, 3 << (iw - 3), (1 << p['INPUT_FRACTION_WIDTH'])]
        kind = p['FUNCTION']
        directed = 0
        for a in specials:
            for b in specials if kind == model.ATAN2 else (0,):
                for base in ((0, 1, 2) if kind == model.LOG else (0,)):
                    for signed_input in ((0, 1) if kind == model.LOG else (1,)):
                        await request(a, b, signed_input, base, directed % 3)
                        directed += 1
        await request(0, 0, 1, 0, 0, flush_after=True)
        goals['flush'] = True
        for index in range(cycles):
            a = rng.choice(specials) if rng.random() < 0.1 else rng.getrandbits(iw)
            if rng.random() < 0.3:
                a >>= rng.randrange(iw)
            b = rng.getrandbits(iw) >> (rng.randrange(iw) if rng.random() < 0.3 else 0)
            await request(a, b, rng.getrandbits(1) if kind == model.LOG else 1,
                          rng.randrange(3) if kind == model.LOG else 0, rng.randrange(3))
        goals['random'] = True
        goals['checked'] = checked >= cycles
        if kind == model.LOG:
            goals['saturated'] = flags_seen['saturated'] > 0
            goals['invalid'] = flags_seen['invalid'] > 0
            goals['zero'] = flags_seen['zero'] > 0
        if kind == model.ATAN2:
            goals['zero'] = flags_seen['zero'] > 0
        status = 'PASS' if all(goals.values()) else 'FAIL'
        coverage_file.write_text(json.dumps(dict(
            status=status, goals=goals, parameters=p, seed=seed,
            random_transactions=cycles, flags=flags_seen, checked=checked,
            latency_registered_cycles=1, ready_valid='one request in flight',
            architectural_state=False)) + '\n')
        assert status == 'PASS', goals
        self.drop_objection()
