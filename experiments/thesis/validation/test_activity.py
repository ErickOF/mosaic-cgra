"""PyUVM scoreboard for common-cell E1/E2 functional and activity experiments."""

import json
import os
from pathlib import Path
import sys

import cocotb
from cocotb.triggers import Timer
from pyuvm import test, uvm_test

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from activity import expected, stimulus, validate
from cases import digest


@test(timeout_time=1, timeout_unit="ms")
class ActivityTest(uvm_test):
    async def run_phase(self):
        self.raise_objection()
        dut = cocotb.top
        output = Path(os.environ["THESIS_OUTPUT"])
        records = json.loads(Path(os.environ["THESIS_JOBS"]).read_text())
        dut.i_clk.value = 0
        dut.i_active.value = 0
        dut.i_data.value = 0
        dut.i_clock_gating.value = 0
        dut.i_operand_isolation.value = 0
        dut.i_write_suppression.value = 0
        await Timer(1, unit="ns")
        for index, job in enumerate(records):
            dut.i_clock_gating.value = int(job["clock_gating"])
            dut.i_operand_isolation.value = int(job["operand_isolation"])
            dut.i_write_suppression.value = int(job["write_suppression"])
            # Establish a known combinational baseline between independent scenarios.
            dut.i_data.value = 0
            await Timer(1, unit="ns")
            clocks = int(dut.o_clock_pulses.value)
            writes = int(dut.o_write_events.value)
            register_writes = int(dut.o_register_writes.value)
            transitions = 0
            previous = 0
            observed = []
            for active, data in stimulus(job):
                dut.i_active.value = int(active)
                dut.i_data.value = sum(value << (8 * lane) for lane, value in enumerate(data))
                await Timer(5, unit="ns")
                operand = int(dut.o_operand.value)
                transitions += (previous ^ operand).bit_count()
                previous = operand
                dut.i_clk.value = 1
                await Timer(5, unit="ns")
                if active:
                    value = int(dut.o_result.value)
                    observed.append([(value >> (8 * lane)) & 255 for lane in range(job["lanes"])])
                dut.i_clk.value = 0
            await Timer(1, unit="ns")
            metrics = dict(kernel_cycles=job["cycles"], kernel_time_s=job["cycles"] * 1e-8,
                verified_outputs=len(observed) * job["lanes"],
                clock_pulses=int(dut.o_clock_pulses.value) - clocks,
                write_events=int(dut.o_write_events.value) - writes,
                register_writes=int(dut.o_register_writes.value) - register_writes,
                operand_bit_transitions=transitions)
            raw = dict(job=job, scenario_id=digest(job), expected=expected(job),
                       windows=dict(kernel=dict(start_cycle=0, end_cycle=job["cycles"],
                                                clock_period_ns=10)),
                       observed=observed, metrics=metrics, status="PASS")
            validate(raw)
            destination = output / f"case_{index:02d}" / "functional.json"
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(json.dumps(raw, indent=2) + "\n")
        Path(os.environ["THESIS_COVERAGE_FILE"]).write_text(json.dumps(
            dict(status="PASS", scenarios=len(records))))
        self.drop_objection()
