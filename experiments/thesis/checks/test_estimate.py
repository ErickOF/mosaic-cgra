"""Analytical identities and evidence boundaries; no EDA tool is invoked."""

from copy import deepcopy
import csv
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import estimate
import publication
import test_publication as publication_fixtures


class EstimateTests(unittest.TestCase):
    def setUp(self):
        self.model, self.identity = estimate.load_model(estimate.DEFAULT_MODEL)
        self.tile = dict(id=0, module="bct", inputs=2, outputs=2,
            native_data_width=32, native_metadata_width=8,
            parameters=dict(CONTEXT_DEPTH=4, CONFIG_WORD_COUNT=8, CONFIG_DATA_WIDTH=64,
                INPUT_BUFFER_DEPTH=1, OUTPUT_BUFFER_DEPTH=1, RF_DEPTH=8, RF_READ_PORTS=2,
                ENABLE_ALU=1, ENABLE_MULTIPLIER=1, ENABLE_MAC=0, MULTIPLY_OPERAND_WIDTH=16,
                ALU_LATENCY=1, MULTIPLY_LATENCY=1))
        self.manifest = dict(tile_parameter_table=[self.tile], geometry=dict(capacity=2048))
        self.row = dict(rtl_status="PASS", rtl_kernel_time_s=1e-6, clock_period_ns=10,
            verified_outputs=8, rtl_configuration_time_s=2e-7)

    def evaluate(self, row=None, model=None):
        return estimate.evaluate(row or self.row, self.manifest, model or self.model)[0]

    def test_units_and_energy_are_explicit_model_outputs(self):
        result = self.evaluate()
        resources = estimate.inventory(self.manifest, self.model)
        self.assertEqual(result["estimate_status"], "UNVALIDATED_MODEL_ESTIMATE")
        self.assertEqual(result["estimated_area_ge"], resources["area_ge"])
        self.assertAlmostEqual(result["estimated_dynamic_power_w"],
                               resources["area_ge"] * 1e-15 * 0.1 * 1e8)
        self.assertAlmostEqual(result["estimated_kernel_energy_j"],
                               result["estimated_total_power_w"] * 1e-6)
        self.assertAlmostEqual(result["estimated_energy_per_output_j"],
                               result["estimated_kernel_energy_j"] / 8)
        self.assertAlmostEqual(result["estimated_configuration_energy_j"],
                               result["estimated_total_power_w"] * 2e-7)

    def test_voltage_squared_and_frequency_scaling_preserve_leakage(self):
        base = self.evaluate()
        model = deepcopy(self.model)
        model["operating_point"]["voltage_v"] *= 2
        doubled = self.evaluate(model=model)
        self.assertAlmostEqual(doubled["estimated_dynamic_power_w"],
                               4 * base["estimated_dynamic_power_w"])
        self.assertAlmostEqual(doubled["estimated_clock_power_w"],
                               4 * base["estimated_clock_power_w"])
        fast = self.evaluate(row=self.row | dict(clock_period_ns=5))
        self.assertAlmostEqual(fast["estimated_dynamic_power_w"],
                               2 * base["estimated_dynamic_power_w"])
        self.assertEqual(fast["estimated_leakage_power_w"], base["estimated_leakage_power_w"])

    def test_idle_tiles_and_enabled_fu_change_area_independently_of_workload(self):
        original = self.evaluate()
        self.manifest["tile_parameter_table"].append(deepcopy(self.tile) | dict(id=1))
        self.assertGreater(self.evaluate()["estimated_area_ge"], original["estimated_area_ge"])
        self.manifest["tile_parameter_table"].pop()
        self.tile["parameters"]["ENABLE_MULTIPLIER"] = 0
        self.assertLess(self.evaluate()["estimated_area_ge"], original["estimated_area_ge"])
        self.assertEqual(self.evaluate(row=self.row | dict(verified_outputs=1))["estimated_area_ge"],
                         self.evaluate()["estimated_area_ge"])

    def test_scratchpad_and_context_storage_use_independent_widths(self):
        resources = estimate.inventory(self.manifest, self.model)["parts"]
        self.assertEqual(resources[1]["resources"]["memory_ge_per_bit"], 2048 * 8)
        self.assertGreaterEqual(resources[0]["resources"]["flop_ge_per_bit"], 4 * 8 * 64)
        self.assertLessEqual(self.evaluate()["estimated_power_low_w"],
                             self.evaluate()["estimated_total_power_w"])
        self.assertGreaterEqual(self.evaluate()["estimated_power_high_w"],
                                self.evaluate()["estimated_total_power_w"])

    def test_bad_evidence_and_unsupported_classes_do_not_emit_numbers(self):
        failed = self.evaluate(row=self.row | dict(rtl_status="FAIL"))
        self.assertEqual(failed["estimate_status"], "UNAVAILABLE")
        self.assertNotIn("estimated_kernel_energy_j", failed)
        self.tile["module"] = "sft"
        self.assertEqual(self.evaluate()["estimate_status"], "UNAVAILABLE")
        self.assertNotIn("estimated_area_um2", self.evaluate())

    def test_export_is_separate_from_measured_power_and_captures_model(self):
        fixture = publication_fixtures.PublicationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        source = fixture.add()
        original = source.read_bytes()
        with patch("subprocess.run", side_effect=AssertionError("No tools for estimates")):
            output = publication.export(fixture.root, model_path=estimate.DEFAULT_MODEL)
        with (output / "tables/estimates.csv").open() as stream:
            row = next(csv.DictReader(stream))
        self.assertGreater(float(row["estimated_total_power_w"]), 0)
        with (output / "tables/power.csv").open() as stream:
            physical = next(csv.DictReader(stream))
        self.assertEqual(physical["energy_status"], "BLOCKED")
        self.assertEqual(physical["energy_kernel_j"], "")
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(publication.sha256(output / "estimates/model.toml"),
                         self.identity["sha256"])


if __name__ == "__main__":
    unittest.main()
