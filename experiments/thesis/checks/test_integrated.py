"""Independent checks of integrated controls and phase/evidence boundaries."""

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import unittest
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cases import ROOT, scenarios
from integrated import instrument, validate_evidence
from publication import profile_effects
from bundle import generate
from cases import architecture
from flavor.generate import verify_bundle


class IntegratedTests(unittest.TestCase):
    def test_parallel_native_exports_publish_only_complete_verified_bundles(self):
        with tempfile.TemporaryDirectory() as temporary:
            def export(mask):
                return generate(architecture("M"), Path(temporary), activity_mask=mask)
            with ThreadPoolExecutor(max_workers=4) as pool:
                builds = list(pool.map(export, (0, 7, 0, 7)))
            for path, record in builds:
                self.assertEqual(verify_bundle(path)["build_id"], record["build_id"])
            self.assertEqual(builds[0][0], builds[2][0])
            self.assertEqual(builds[1][0], builds[3][0])
            self.assertNotEqual(builds[0][0], builds[1][0])

    def test_native_body_transforms_fail_closed_and_preserve_monitor_clock(self):
        for module in ("bct", "vct"):
            source = (ROOT / f"src/rtl/mosaic_blocks/{module}_body.sv").read_text()
            for mask in range(8):
                changed = instrument(source, module, mask)
                self.assertIn(f"THESIS_ACTIVITY_MASK = {mask}", changed)
                self.assertIn(".i_enable(thesis_previous_write)", changed)
                self.assertIn(".i_data(commit_local ?", changed)
                self.assertIn(".i_clk(i_clk)", changed[changed.index("performance_counters #"):])
            with self.assertRaises(ValueError):
                instrument(source.replace("u_previous", "renamed"), module, 7)

    def test_integrated_jobs_compare_identical_work_and_independent_controls(self):
        e1, e2 = scenarios("E1"), scenarios("E2")
        self.assertEqual(len(e1), 2)
        self.assertEqual({j["case"]["input_sha256"] for j in e1}, {e1[0]["case"]["input_sha256"]})
        self.assertEqual({(j["activity_mask"], j["activity_pattern"]) for j in e2},
            {(mask, pattern) for mask in range(8) for pattern in ("continuous", "bursty", "waiting")})
        self.assertEqual(len({j["case"]["input_sha256"] for j in e2}), 1)

    def test_effects_pair_by_input_and_report_interaction(self):
        rows = [dict(experiment="E1", scope="full_cgra", case_id="same", input_sha256="frozen",
            variant=variant, rtl_status="PASS", controls=dict(activity_mask=mask), verified_outputs=9,
            kernel_cycles=100, clock_pulses=clock, register_writes=clock, operand_bit_transitions=clock,
            report_path=f"{variant}/{mask}") for variant, mask, clock in
            (("H", 0, 100), ("H", 7, 20), ("M", 0, 100), ("M", 7, 10))]
        effects = profile_effects(rows)
        self.assertEqual(effects[-1]["clock_pulses_change"], -10)
        altered = deepcopy(rows)
        altered[-1]["input_sha256"] = "different"
        self.assertEqual(len(profile_effects(altered)), 1)

    def test_configuration_cannot_overlap_execution(self):
        manifest = dict(experiment=dict(activity_mask=None))
        raw = dict(schema="native-functional-v2", job={}, windows=dict(
            kernel_segments=[dict(start_cycle=20, end_cycle=30)],
            configuration_segments=[dict(start_cycle=10, end_cycle=21)]))
        with self.assertRaisesRegex(ValueError, "overlaps"):
            validate_evidence(manifest, raw, [])


if __name__ == "__main__":
    unittest.main()
