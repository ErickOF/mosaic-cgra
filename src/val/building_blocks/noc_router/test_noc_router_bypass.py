"""Router bypass wrapper: straight-through cardinal links and an isolated core."""

import json
import os
import random

import cocotb
from cocotb.triggers import Timer
from pyuvm import test, uvm_test

FIELDS = (
    'data keep head tail fragment_index vc source_node source_endpoint destination_node '
    'destination_endpoint context_id message_type traffic_class packet_id stream_last '
    'user_metadata error epoch parity'
).split()
PAIRS = {
    'o_out_valid': 'i_in_valid',
    **{f'o_out_{name}': f'i_in_{name}' for name in FIELDS},
    'o_in_ready': 'i_out_ready',
    'o_in_credit_valid': 'i_out_credit_valid',
    'o_in_credit_vc': 'i_out_credit_vc',
    'o_in_credit_epoch': 'i_out_credit_epoch',
}
OPPOSITE = (0, 3, 4, 1, 2)


def slot(value, port, width):
    return (value >> (port * width)) & ((1 << width) - 1)


@test(timeout_time=1, timeout_unit='ms')
class BypassTest(uvm_test):
    async def run_phase(self):
        self.raise_objection()
        top = cocotb.top
        rng = random.Random(int(os.getenv('NOC_ROUTER_BYPASS_SEED', '1')))
        inputs = [name for name in PAIRS.values()]
        for name in (*inputs, 'i_clk', 'i_drain', 'i_flush', 'i_error_clear', 'i_config_valid',
                     'i_config_port_enable', 'i_config_fault_port_mask'):
            getattr(top, name).value = 0
        top.i_rstb.value = 0
        top.i_bypass.value = 0
        for _ in range(4):
            top.i_clk.value = 1
            await Timer(1, unit='ns')
            top.i_clk.value = 0
            await Timer(1, unit='ns')
        top.i_rstb.value = 1
        await Timer(1, unit='ns')
        # Bypass off: the core drives every link output (idle core: nothing valid).
        assert int(top.o_out_valid.value) == 0
        assert int(top.o_config_ready.value) == 1
        checks = 0
        for trial in range(200):
            top.i_bypass.value = 1 if trial % 4 else 0
            values = {}
            for name in inputs:
                width = len(getattr(top, name))
                values[name] = rng.getrandbits(width)
                getattr(top, name).value = values[name]
            await Timer(1, unit='ns')
            if trial % 4 == 0:
                # Core view: its outputs never mirror the opposite inputs combinationally.
                assert int(top.o_out_valid.value) == 0
                continue
            for output, source in PAIRS.items():
                width = len(getattr(top, output)) // 5
                actual = int(getattr(top, output).value)
                for port in range(5):
                    expected = 0 if port == 0 else slot(values[source], OPPOSITE[port], width)
                    assert slot(actual, port, width) == expected, (output, port)
                    checks += 1
            # The isolated core never accepts traffic while bypassed.
            top.i_clk.value = 1
            await Timer(1, unit='ns')
            top.i_clk.value = 0
            await Timer(1, unit='ns')
            assert int(top.o_event_input_accept.value) == 0
            assert int(top.o_error.value) == 0
        coverage = os.getenv('NOC_ROUTER_BYPASS_COVERAGE_FILE')
        if coverage:
            with open(coverage, 'w', encoding='utf-8') as handle:
                json.dump(dict(status='PASS', checks=checks), handle)
        self.drop_objection()
