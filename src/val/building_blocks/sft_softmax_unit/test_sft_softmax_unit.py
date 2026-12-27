"""PyUVM test of the registered SFT softmax unit against the bit-exact integer model."""

import json
import os
import random
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge
from pyuvm import test, uvm_test

from sft_softmax_unit import model

NAMES = ('INPUT_WIDTH', 'INPUT_FRACTION_WIDTH', 'OUTPUT_WIDTH', 'OUTPUT_FRACTION_WIDTH',
         'ASYNC_RESET')
DEFAULTS = dict(INPUT_WIDTH=16, INPUT_FRACTION_WIDTH=8, OUTPUT_WIDTH=16,
                OUTPUT_FRACTION_WIDTH=12, ASYNC_RESET=0)


def env(name, default):
    return int(os.getenv('SFT_SOFTMAX_UNIT_' + name, str(default)), 0)


@test(timeout_time=120, timeout_unit='sec')
class SftSoftmaxUnitTest(uvm_test):
    async def run_phase(self):
        self.raise_objection()
        p = {name: env(name, DEFAULTS[name]) for name in NAMES}
        seed, cycles = env('SEED', 1), env('RANDOM_CYCLES', 1000)
        coverage_file = Path(os.environ['SFT_SOFTMAX_UNIT_COVERAGE_FILE'])
        rng = random.Random(seed)
        dut = cocotb.top
        iw, ow = p['INPUT_WIDTH'], p['OUTPUT_WIDTH']
        reference = model.Softmax(iw, p['INPUT_FRACTION_WIDTH'], ow, p['OUTPUT_FRACTION_WIDTH'])
        cocotb.start_soon(Clock(dut.i_clk, 10, unit='ns').start())
        dut.i_rstb.value = 0
        dut.i_flush.value = 0
        dut.i_request_valid.value = 0
        dut.i_result_ready.value = 0
        for name in ('i_request_operand', 'i_request_operand_b', 'i_request_mode',
                     'i_request_context_id', 'i_request_tag'):
            getattr(dut, name).value = 0
        await ClockCycles(dut.i_clk, 3)
        dut.i_rstb.value = 1
        await ClockCycles(dut.i_clk, 2)
        goals = dict(reset=int(dut.o_result_valid.value) == 0 and int(dut.o_sum.value) == 0)
        flags_seen = dict(saturated=0, invalid=0, zero=0)
        modes_seen = set()
        checked = 0

        async def request(mode, a, b, hold, flush_after=False):
            nonlocal checked
            await FallingEdge(dut.i_clk)
            assert int(dut.o_request_ready.value) == 1, 'unit busy before request'
            dut.i_request_operand.value = a
            dut.i_request_operand_b.value = b
            dut.i_request_mode.value = mode
            tag, context = rng.getrandbits(16), rng.getrandbits(8)
            dut.i_request_tag.value = tag
            dut.i_request_context_id.value = context
            dut.i_request_valid.value = 1
            dut.i_result_ready.value = 0
            await RisingEdge(dut.i_clk)
            await FallingEdge(dut.i_clk)
            dut.i_request_valid.value = 0
            assert int(dut.o_result_valid.value) == 1 and int(dut.o_request_ready.value) == 0
            if flush_after:
                reference.request(mode, a, b)
                dut.i_flush.value = 1
                await RisingEdge(dut.i_clk)
                await FallingEdge(dut.i_clk)
                dut.i_flush.value = 0
                assert int(dut.o_result_valid.value) == 0
                # The sum survives the flush: the request was accepted before it.
                assert int(dut.o_sum.value) == reference.sum
                return
            # A second request while busy must be refused and leave the sum alone.
            dut.i_request_valid.value = 1
            dut.i_request_operand.value = a ^ 1
            dut.i_request_mode.value = 1
            expected, flags = reference.request(mode, a, b)
            for _ in range(hold):
                await FallingEdge(dut.i_clk)
                assert int(dut.o_result_valid.value) == 1
                assert int(dut.o_result_data.value) == expected
            dut.i_request_valid.value = 0
            assert int(dut.o_result_data.value) == expected, (
                p, mode, hex(a), hex(b), hex(expected), hex(int(dut.o_result_data.value)))
            assert int(dut.o_result_saturated.value) == flags['saturated'], (mode, hex(a), hex(b))
            assert int(dut.o_result_invalid.value) == flags['invalid'], (mode, hex(a), hex(b))
            assert int(dut.o_result_zero.value) == flags['zero'], (mode, hex(a), hex(b))
            assert int(dut.o_result_tag.value) == tag
            assert int(dut.o_result_context_id.value) == context
            assert int(dut.o_sum.value) == reference.sum, (mode, reference.sum,
                                                           int(dut.o_sum.value))
            for key in flags_seen:
                flags_seen[key] += flags[key]
            modes_seen.add(mode)
            dut.i_result_ready.value = 1
            await RisingEdge(dut.i_clk)
            await FallingEdge(dut.i_clk)
            dut.i_result_ready.value = 0
            assert int(dut.o_result_valid.value) == 0 and int(dut.o_request_ready.value) == 1
            checked += 1

        modulus = 1 << iw
        one = 1 << p['INPUT_FRACTION_WIDTH']
        specials = [0, 1, modulus - 1, modulus // 2, modulus // 2 - 1, (modulus - one) % modulus,
                    (modulus - 5 * one) % modulus, (modulus - 20 * one) % modulus,
                    (modulus - 40 * one) % modulus, one % modulus]
        await request(2, 0, 0, 0)                      # NORM before any sum: invalid
        await request(3, 5, 5, 1)                      # CLEAR
        for a in specials:
            for b in specials:
                await request(rng.randrange(3), a, b, (a + b) % 3)
        # A full softmax row: clear, accumulate, normalise.
        for _ in range(8):
            row = [rng.getrandbits(iw) for _ in range(rng.randrange(1, 9))]
            top = max(row, key=lambda w: w - modulus if w >> (iw - 1) else w)
            await request(3, 0, 0, 0)
            for w in row:
                await request(1, w, top, rng.randrange(3))
            for w in row:
                await request(2, w, top, rng.randrange(3))
        await request(1, specials[3], specials[0], 0, flush_after=True)
        goals['flush'] = True
        for _ in range(cycles):
            mode = rng.choices(range(4), weights=(3, 4, 4, 1))[0]
            a = rng.choice(specials) if rng.random() < 0.1 else rng.getrandbits(iw)
            b = rng.choice(specials) if rng.random() < 0.1 else rng.getrandbits(iw)
            if rng.random() < 0.4:
                b = (a + rng.randrange(-3 * one, 1)) % modulus
            await request(mode, a, b, rng.randrange(3))
        goals['random'] = True
        goals['modes'] = modes_seen == {0, 1, 2, 3}
        goals['checked'] = checked >= cycles
        for key in flags_seen:
            # exp underflows to zero only when the input range reaches about -17.
            if key != 'zero' or (1 << (iw - 1 - p['INPUT_FRACTION_WIDTH'])) > 18:
                goals[key] = flags_seen[key] > 0
        status = 'PASS' if all(goals.values()) else 'FAIL'
        coverage_file.write_text(json.dumps(dict(
            status=status, goals=goals, parameters=p, seed=seed, random_transactions=cycles,
            flags=flags_seen, checked=checked, latency_registered_cycles=1,
            ready_valid='one request in flight', architectural_state='running sum, 40 bits')) +
            '\n')
        assert status == 'PASS', goals
        self.drop_objection()
