"""Publication snapshots must preserve raw evidence and exclude unsupported claims.

All simulation records below are synthetic fixtures. No simulator or licensed
tool is used, and fixture measurements must never be published as hardware data.
"""

from copy import deepcopy
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bundle import generate
from cases import architecture, digest, scenarios
import publication
from run import summary


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "campaign"
        self.bundles = {}
        self.origin = dict(git_revision="SYNTHETIC_TEST_FIXTURE", dirty=True,
                           verification_sha256={"test.py": "fixture"})

    def add(self, variant="H", *, experiment="E0", cycles=100, backpressure=False):
        if variant not in self.bundles:
            self.bundles[variant] = generate(architecture(variant, rows=2, cols=4),
                                             self.root / "bundles")
        bundle, generated = self.bundles[variant]
        job = deepcopy(next(j for j in scenarios("E0") if j["case"]["workload"] == "copy"))
        job["backpressure"] = backpressure
        row = summary(experiment, variant, job, generated, bundle, self.origin)
        path = self.root / "runs" / experiment / f"{variant}_{digest(job)[:12]}" / "summary.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        suite = self.root / "simulation" / experiment / variant / digest(job)[:12]
        suite.mkdir(parents=True)
        metrics = dict(kernel_cycles=cycles, kernel_time_s=cycles * 1e-8, verified_outputs=8,
            configuration_cycles=20, committed_bytes=32, transfers=16, active_lanes=8,
            masked_lanes=4, bank_accesses={"0": 0, "1": 4},
            body_counters={"3": dict(counter_retirements=2, observed_body_retirements=2)})
        windows = {name: dict(start_cycle=start, end_cycle=start + count, clock_period_ns=10)
                   for name, start, count in (("kernel", 40, cycles), ("configuration", 10, 20))}
        functional = dict(status="PASS", phase="done", job=job, metrics=metrics, windows=windows,
            expected=job["case"]["expected"], observed=job["case"]["expected"],
            memory_sha256=dict(actual="synthetic-fixture", expected="synthetic-fixture"),
            descriptors=[], schedule=dict(mapping={}))
        publication.save(suite / "functional.json", functional)
        publication.save(suite / "trace.json", [])
        publication.save(suite.parent / "tool.json", dict(version="SYNTHETIC_FIXTURE_RELEASE"))
        row["artifacts"].update(functional=str(suite / "functional.json"),
                                trace=str(suite / "trace.json"))
        row["artifact_sha256"] = {name: publication.sha256(file)
            for name, file in row["artifacts"].items() if Path(file).is_file()}
        row["status"]["rtl"] = "PASS"
        row["metrics"].update(metrics)
        row["windows"] = windows
        row["simulator"] = "SYNTHETIC_TEST_FIXTURE"
        publication.save(path, row)
        return path

    @staticmethod
    def csv(path):
        with Path(path).open(newline="") as stream:
            return list(csv.DictReader(stream))

    def change_functional(self, path, transform):
        row = publication.read(path)
        functional = Path(row["artifacts"]["functional"])
        raw = publication.read(functional)
        transform(raw)
        publication.save(functional, raw)
        row["artifact_sha256"]["functional"] = publication.sha256(functional)
        publication.save(path, row)

    def test_export_preserves_all_metrics_and_immutable_evidence_without_tools(self):
        path = self.add()
        original = path.read_bytes()
        with patch("subprocess.run", side_effect=AssertionError("Export must not launch tools")):
            output = publication.export(self.root)
        row = self.csv(output / "results-all.csv")[0]
        self.assertEqual(row["rtl_status"], "PASS")
        self.assertEqual(row["bank_accesses.0"], "0")
        self.assertEqual(row["body_counters.3.observed_body_retirements"], "2")
        self.assertEqual(float(row["outputs_per_cycle"]), 0.08)
        self.assertAlmostEqual(float(row["lane_occupancy_pct"]), 100 * 8 / 12)
        self.assertAlmostEqual(float(row["rtl_kernel_time_s"]), 1e-6)
        self.assertEqual(row["average_power_w"], "")
        self.assertEqual(path.read_bytes(), original)
        manifest = publication.read(output / "manifest.json")
        for file, expected in manifest["files"].items():
            self.assertEqual(publication.sha256(output / file), expected)
        inventory = self.csv(output / "artifacts.csv")
        source = next(item for item in inventory if item["kind"] == "source_summary")
        self.assertEqual((output / source["snapshot"]).read_bytes(), original)
        second = publication.export(self.root)
        self.assertNotEqual(output, second)
        self.assertEqual((output / "results-all.csv").read_bytes(),
                         (second / "results-all.csv").read_bytes())

    def test_comparison_requires_equal_work_and_records_exact_ratios(self):
        self.add("H", cycles=100)
        self.add("M", cycles=40)
        output = publication.export(self.root)
        pair = self.csv(output / "tables/e0-comparison.csv")[0]
        self.assertEqual(pair["status"], "PASS")
        self.assertEqual(float(pair["cycle_speedup"]), 2.5)
        self.assertEqual(float(pair["cycle_reduction_pct"]), 60)

    def test_missing_and_mixed_simulator_pairs_remain_excluded(self):
        self.add("H")
        pair = self.csv(publication.export(self.root) / "tables/e0-comparison.csv")[0]
        self.assertEqual(pair["status"], "EXCLUDED")
        path = self.add("M")
        row = publication.read(path)
        row["simulator"] = "ANOTHER_FIXTURE"
        publication.save(path, row)
        pair = self.csv(publication.export(self.root) / "tables/e0-comparison.csv")[0]
        self.assertIn("simulator", pair["reason"])
        self.assertEqual(pair["cycle_speedup"], "")

    def test_mixed_verification_sources_and_inputs_are_excluded(self):
        self.add("H")
        path = self.add("M")
        original = publication.read(path)
        row = deepcopy(original)
        row["provenance"]["verification_sha256"] = {"test.py": "different-fixture"}
        publication.save(path, row)
        pair = self.csv(publication.export(self.root) / "tables/e0-comparison.csv")[0]
        self.assertIn("verification_sha256", pair["reason"])
        publication.save(path, original)
        row = deepcopy(original)
        row["input_sha256"] = "wrong-input"
        publication.save(path, row)
        pair = self.csv(publication.export(self.root) / "tables/e0-comparison.csv")[0]
        self.assertEqual(pair["status"], "EXCLUDED")

    def test_mixed_or_missing_simulator_releases_are_excluded(self):
        self.add("H")
        path = self.add("M")
        source = publication.read(path)
        tool = Path(source["artifacts"]["functional"]).parent.parent / "tool.json"
        publication.save(tool, dict(version="ANOTHER_SYNTHETIC_FIXTURE_RELEASE"))
        pair = self.csv(publication.export(self.root) / "tables/e0-comparison.csv")[0]
        self.assertEqual(pair["status"], "EXCLUDED")
        self.assertIn("simulator_version", pair["reason"])
        tool.unlink()
        pair = self.csv(publication.export(self.root) / "tables/e0-comparison.csv")[0]
        self.assertIn("simulator_version", pair["reason"])

    def test_failed_functional_evidence_never_publishes_stale_numbers(self):
        path = self.add()
        raw = Path(publication.read(path)["artifacts"]["functional"])
        raw.write_text(raw.read_text() + " ")  # Deliberately break the recorded hash.
        output = publication.export(self.root)
        row = self.csv(output / "results-all.csv")[0]
        self.assertEqual(row["rtl_status"], "FAIL")
        for name in ("kernel_cycles", "committed_bytes", "energy_kernel_j"):
            self.assertEqual(row[name], "")
        self.assertNotIn("outputs_per_cycle", row)
        self.assertIn("Artifact changed", row["reason"])
        self.assertTrue(any(r["status"] == "CHANGED" for r in self.csv(output / "artifacts.csv")))

    def test_bare_energy_pass_label_does_not_publish_joules(self):
        path = self.add()
        row = publication.read(path)
        row["status"]["energy"] = "PASS"
        row["metrics"].update(energy_kernel_j=1, average_power_w=1000)
        publication.save(path, row)
        output = publication.export(self.root)
        row = self.csv(output / "tables/power.csv")[0]
        self.assertEqual(row["energy_status"], "BLOCKED")
        self.assertEqual(row["energy_kernel_j"], "")
        self.assertEqual(row["average_power_w"], "")

    def test_disjoint_segments_sum_execution_and_exclude_gaps(self):
        path = self.add()
        def segments(raw):
            raw["windows"]["kernel_segments"] = [
                dict(start_cycle=40, end_cycle=70, clock_period_ns=10),
                dict(start_cycle=200, end_cycle=270, clock_period_ns=10)]
        self.change_functional(path, segments)
        row = self.csv(publication.export(self.root) / "results-all.csv")[0]
        self.assertAlmostEqual(float(row["rtl_kernel_time_s"]), 1e-6)
        self.change_functional(path, lambda raw: raw["windows"]["kernel_segments"][1].update(
            start_cycle=60, end_cycle=130))
        row = self.csv(publication.export(self.root) / "results-all.csv")[0]
        self.assertEqual(row["rtl_status"], "FAIL")
        self.assertIn("overlap", row["reason"])

    def test_missing_optional_counts_are_empty_and_pending_experiments_remain_visible(self):
        self.add()
        output = publication.export(self.root)
        row = self.csv(output / "tables/memory.csv")[0]
        self.assertEqual(row["memory_wait_cycles"], "")
        coverage = self.csv(output / "tables/coverage.csv")
        self.assertEqual({r["experiment"] for r in coverage}, {"D0", "D0W", "Y1", *(f"E{i}" for i in range(11))})
        self.assertEqual(next(r["recorded"] for r in coverage if r["experiment"] == "E0"), "1")
        self.assertIn("Calibrated", next(r["requirements"] for r in coverage
                                         if r["experiment"] == "E8"))

    def test_source_replacement_during_export_is_rejected(self):
        path = self.add()
        real_evidence = publication.evidence
        def change(*args):
            path.write_text(path.read_text() + " ")
            return real_evidence(*args)
        with patch.object(publication, "evidence", side_effect=change):
            with self.assertRaisesRegex(ValueError, "Source changed during export"):
                publication.export(self.root)
        self.assertEqual(list((self.root / "publication").iterdir()), [])

    def test_metrics_replacement_after_validation_is_rejected(self):
        path = self.add()
        functional = Path(publication.read(path)["artifacts"]["functional"])
        real_collect = publication.collect
        def change(root):
            rows = real_collect(root)
            raw = publication.read(functional)
            raw["metrics"]["kernel_cycles"] = 999
            publication.save(functional, raw)
            return rows
        with patch.object(publication, "collect", side_effect=change):
            with self.assertRaisesRegex(ValueError, "Source changed during export"):
                publication.export(self.root)
        self.assertEqual(list((self.root / "publication").iterdir()), [])

    def test_empty_input_and_overlapping_destination_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "No recorded"):
            publication.export(self.root)
        self.add()
        with self.assertRaisesRegex(ValueError, "separate"):
            publication.export(self.root, self.root / "runs/export")
        with self.assertRaisesRegex(ValueError, "separate"):
            publication.export(self.root, self.root.parent)

    def test_latex_escapes_identifiers_and_preserves_raw_precision_in_csv(self):
        self.assertEqual(publication.latex("axpy_8 & 50%"), r"axpy\_8 \& 50\%")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            publication.write_table(path, "fixture", [dict(ratio=1 / 3)], ("ratio",))
            self.assertEqual(float(self.csv(path / "fixture.csv")[0]["ratio"]), 1 / 3)
            self.assertIn("0.333333", (path / "fixture.tex").read_text())

    @unittest.skipUnless(shutil.which("make"), "Requires GNU Make")
    def test_rtl_target_exports_partial_evidence_and_preserves_failure(self):
        calls = self.root.parent / "calls.jsonl"
        python = self.root.parent / "synthetic-python"
        python.write_text(f"#!{sys.executable}\n"
            "import json, pathlib, sys\n"
            f"with pathlib.Path({str(calls)!r}).open('a') as output:\n"
            "    output.write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "sys.exit(7 if 'run' in sys.argv[1:] else 0)\n")
        python.chmod(0o755)
        result = subprocess.run(["make", "--no-print-directory", "thesis-rtl",
            f"PYTHON_BIN={python}", f"THESIS_BUILD={self.root}",
            "SIM=vcs", "THESIS_RTL_ARGS=--experiment E0"],
            cwd=publication.ROOT, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        commands = [json.loads(line) for line in calls.read_text().splitlines()]
        run = next(command for command in commands if "run" in command)
        self.assertEqual(run[run.index("--sim") + 1], "vcs")
        self.assertTrue(any(command[0].endswith("publication.py") for command in commands))


if __name__ == "__main__":
    unittest.main()
