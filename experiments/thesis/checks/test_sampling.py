"""Exercise reset and protocol sampling with real cocotb four-state values."""

import importlib
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

from cocotb.types import Logic, LogicArray
from cocotb.types._resolve import get_str_resolver

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validation.driver import ExperimentDriver, driver_module
from validation.executor import ThesisExecutor


class Signal:
    """A public port retaining the same four-state value type as VPI handles."""

    def __init__(self, bits):
        self.width = len(bits)
        self.value = Logic(bits) if self.width == 1 else LogicArray(bits)

    def set(self, bits):
        self.value = Logic(bits) if self.width == 1 else LogicArray(bits)

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, value):
        if isinstance(value, int):
            value = Logic(value) if self.width == 1 else LogicArray(value, self.width)
        self._value = value


def driver(signals, tiles=()):
    # No simulator or UVM phase scheduler is needed for the public-port sampler.
    item = object.__new__(ExperimentDriver)
    with patch.object(driver_module.cocotb, "top", SimpleNamespace(**signals), create=True):
        item.build_phase()
    item.tiles = list(tiles)
    item.phase = "kernel"
    return item


TILE = dict(id=0, module="bct", inputs=2, outputs=2,
            native_data_width=4, native_metadata_width=2)
PREFIX = "o_thesis_tile_0_data_out_"


class SamplingTests(unittest.TestCase):
    def stream(self, valid, payload, metadata="XXXX", ready="00"):
        return driver({PREFIX + "valid": Signal(valid),
            PREFIX + "ready": Signal(ready), PREFIX + "payload": Signal(payload),
            PREFIX + "metadata": Signal(metadata)}, [TILE])

    def test_inactive_stream_slices_can_be_unknown_without_changing_dut_values(self):
        item = self.stream("10", "1010XXXX", "01ZZ")
        names = [PREFIX + field for field in ("payload", "metadata", "valid", "ready")]
        actual = item.sample_outputs(names)
        self.assertEqual(actual, dict(zip(names, (0xA0, 0b0100, 2, 0))))
        self.assertEqual(str(getattr(item.dut, PREFIX + "payload").value), "1010XXXX")

    def test_inactive_payload_is_not_read_as_a_transaction(self):
        item = self.stream("00", "XXXXXXXX", "ZZZZ")
        actual = item.sample_outputs([PREFIX + "payload", PREFIX + "metadata"])
        self.assertEqual(list(actual.values()), [0, 0])

    def test_unknown_payload_or_metadata_on_a_stalled_valid_port_fails(self):
        for payload, metadata in (("ZZZZ10X1", "XX01"), ("ZZZZ1001", "XXX1")):
            with self.subTest(payload=payload, metadata=metadata):
                item = self.stream("01", payload, metadata)
                with self.assertRaisesRegex(AssertionError, "Unresolved signal.*cycle 0.*kernel"):
                    item.sample_outputs([PREFIX + "payload", PREFIX + "metadata"])

    def test_unknown_valid_and_ready_are_not_resolved_to_zero(self):
        for valid, ready in (("X0", "00"), ("00", "0Z")):
            with self.subTest(valid=valid, ready=ready):
                item = self.stream(valid, "XXXXXXXX", ready=ready)
                with self.assertRaisesRegex(AssertionError, "Unresolved signal"):
                    item.sample_outputs([PREFIX + "payload", PREFIX + "ready"])

    def test_weak_known_values_are_supported_in_an_active_slice(self):
        item = self.stream("10", "HLLHXXXX", "LHZZ")
        actual = item.sample_outputs([PREFIX + "payload", PREFIX + "metadata"])
        self.assertEqual(actual[PREFIX + "payload"], 0x90)
        self.assertEqual(actual[PREFIX + "metadata"], 0b0100)

    def test_global_x_resolution_cannot_hide_unknown_valid_data(self):
        module = importlib.import_module("cocotb.types._logic_array")
        with patch.object(module, "RESOLVE_X", get_str_resolver("zeros")):
            self.assertEqual(int(LogicArray("X")), 0)
            item = self.stream("01", "0000000X", "0000")
            with self.assertRaisesRegex(AssertionError, "payload\\[0\\]=X"):
                item.sample_outputs([PREFIX + "payload"])

    def test_response_fields_are_checked_only_when_valid(self):
        for prefix in ("o_tile_0_cfg_response_", "o_memory_host_rsp_"):
            with self.subTest(prefix=prefix):
                item = driver({prefix + "valid": Signal("0"),
                               prefix + "error": Signal("X"), prefix + "tag": Signal("XXXX")})
                names = [prefix + field for field in ("tag", "error", "valid")]
                self.assertEqual(list(item.sample_outputs(names).values()), [0, 0, 0])
                getattr(item.dut, prefix + "valid").set("1")
                with self.assertRaisesRegex(AssertionError, "Unresolved signal"):
                    item.sample_outputs(names)

    def test_inactive_mst_addresses_are_ignored_but_valid_addresses_are_strict(self):
        prefix = "o_thesis_tile_0_scratchpad_read_"
        item = driver({prefix + "valid": Signal("0"), prefix + "ready": Signal("1"),
            prefix + "address": Signal("XXXX"), prefix + "size_log2": Signal("XXX")},
            [TILE | dict(module="mst")])
        names = [prefix + field for field in ("address", "size_log2", "valid", "ready")]
        self.assertEqual(list(item.sample_outputs(names).values()), [0, 0, 0, 1])
        getattr(item.dut, prefix + "valid").set("1")
        with self.assertRaisesRegex(AssertionError, "Unresolved signal.*address"):
            item.sample_outputs(names)

    def test_inactive_status_code_is_ignored_but_error_flags_remain_strict(self):
        prefix = "o_tile_0_status_"
        item = driver({prefix + "error": Signal("0"), prefix + "fatal_error": Signal("0"),
            prefix + "error_code": Signal("XXXX")}, [TILE])
        self.assertEqual(item.sample_outputs([prefix + "error_code"])[prefix + "error_code"], 0)
        getattr(item.dut, prefix + "error").set("1")
        with self.assertRaisesRegex(AssertionError, "Unresolved signal.*error_code"):
            item.sample_outputs([prefix + "error_code"])

class ResetSamplingTests(unittest.IsolatedAsyncioTestCase):
    async def test_reset_retains_five_low_and_forty_warmup_cycles_without_sampling_x(self):
        signals = {name: Signal("X") for name in (
            "i_clk", "i_rstb", "i_enable", "i_thesis_memory_stall", "o_thesis_probe")}
        item = driver(signals)
        executor = object.__new__(ThesisExecutor)
        executor.driver = item
        executor.tiles = {}
        executor.ports = {name: ("output" if name.startswith("o_") else "input", 1)
                          for name in signals}
        edges = []

        async def timer(delay, *, unit):
            self.assertEqual((delay, unit), (5, "ns"))
            edges.append((int(item.dut.i_clk.value), int(item.dut.i_rstb.value)))

        with patch.object(driver_module, "Timer", timer), \
                patch("validation.executor.get_sim_time", return_value=0), \
                patch("validation.executor.cocotb.top", item.dut, create=True):
            await executor.reset()
            self.assertEqual(item.cycles, 45)
            self.assertFalse(item.reset_active)
            self.assertEqual(item.last, {})
            self.assertEqual(edges, [(clock, int(cycle >= 5))
                                    for cycle in range(45) for clock in (0, 1)])
            item.dut.o_thesis_probe.set("1")
            self.assertEqual(await item.cycle(), dict(o_thesis_probe=1))
            self.assertEqual(item.cycles, 46)

    async def test_stalled_token_changes_and_withdrawals_still_fail_the_monitor(self):
        for changed in ("payload", "valid"):
            with self.subTest(changed=changed):
                signals = {name: Signal("0") for name in (
                    "i_clk", "i_thesis_memory_stall", "o_tile_0_status_error",
                    "o_tile_0_status_fatal_error", "o_tile_0_body_power_enable",
                    "o_tile_0_body_isolate", "o_tile_0_body_save", "o_tile_0_body_restore",
                    "i_tile_0_body_power_good", "i_tile_0_body_isolation_ack",
                    "i_tile_0_body_save_done", "i_tile_0_body_restore_done")}
                signals["i_rstb"] = Signal("1")
                signals["o_tile_0_status_power_state"] = Signal("000")
                for direction, valid in (("in", "00"), ("out", "01")):
                    prefix = f"o_thesis_tile_0_data_{direction}_"
                    signals.update({prefix + "valid": Signal(valid),
                        prefix + "ready": Signal("00"), prefix + "payload": Signal("XXXX1001"),
                        prefix + "metadata": Signal("XX01")})
                item = driver(signals, [TILE])
                item.sample_ports = [name for name in signals if name.startswith("o_")]

                async def timer(delay, *, unit):
                    pass

                with patch.object(driver_module, "Timer", timer):
                    await item.cycle()
                    self.assertEqual(item.pending_outputs[(0, "output", 0)], (9, 1))
                    self.assertFalse(any(e["kind"] == "transfer" for e in item.trace))
                    getattr(item.dut, PREFIX + changed).set(
                        "XXXX1010" if changed == "payload" else "00")
                    with self.assertRaisesRegex(AssertionError, "Pending packet changed"):
                        await item.cycle()


if __name__ == "__main__":
    unittest.main()
