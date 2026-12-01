"""Self-contained checks for the MOSAIC synthesis campaign driver."""

import argparse
import errno
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import campaign
import prepare_build


class CampaignPlanTest(unittest.TestCase):
    def args(self, **overrides):
        values = dict(families="all", applications="all",
                      sizes="2,3,4,5,6,8,10,12,16", case_pattern=None)
        values.update(overrides)
        return argparse.Namespace(**values)

    def test_complete_matrix_has_expected_cases(self):
        plan = campaign.make_plan(self.args())
        self.assertEqual(plan["case_count"], 177)
        arrays = [case for case in plan["cases"] if case["scope"] == "array"]
        self.assertEqual(len(arrays), 45)
        self.assertEqual({case["application"] for case in arrays}, set(campaign.APPLICATIONS))
        self.assertEqual({case["rows"] for case in arrays}, set(campaign.DEFAULT_SIZES))

    def test_dependent_parameter_sweeps_remain_legal(self):
        plan = campaign.make_plan(
            self.args(families="bct,vct,sft,cpt", applications="ai", sizes="2")
        )
        cases = {case["id"]: case for case in plan["cases"]}
        self.assertEqual(cases["tile-bct-data-width-2"]["parameters"],
                         {"DATA_WIDTH": 2, "MULTIPLY_OPERAND_WIDTH": 1})
        self.assertEqual(cases["tile-bct-data-width-6"]["parameters"],
                         {"DATA_WIDTH": 6, "MULTIPLY_OPERAND_WIDTH": 3})
        self.assertEqual(cases["tile-bct-data-width-16"]["parameters"],
                         {"DATA_WIDTH": 16, "MULTIPLY_OPERAND_WIDTH": 8})
        self.assertEqual(cases["tile-vct-element-width-4"]["parameters"],
                         {"ELEMENT_WIDTH": 4, "WRITE_SLICE_WIDTH": 4})
        self.assertEqual(cases["tile-vct-vrf-depth-64"]["parameters"],
                         {"VRF_DEPTH": 64, "CONFIG_WORD_COUNT": 38})
        self.assertEqual(cases["tile-sft-reduction-lanes-8"]["parameters"],
                         {"REDUCTION_LANES": 8, "SHELL_DATA_WIDTH": 128})
        self.assertEqual(cases["tile-cpt-predicate-lanes-16"]["parameters"],
                         {"PREDICATE_LANES": 16, "PREDICATE_WIDTH": 16})
        document = campaign.flavor_document("balanced", 2)
        bct = next(tile for tile in document["cluster"]["tiles"] if tile["class"] == "BCT")
        bct["parameters"] = {"DATA_WIDTH": 2, "MULTIPLY_OPERAND_WIDTH": 1}
        campaign.resolve(document)

    def test_every_application_flavor_validates(self):
        for application in campaign.APPLICATIONS:
            for size in campaign.DEFAULT_SIZES:
                document = campaign.flavor_document(application, size)
                resolved, geometry = campaign.resolve(document)
                self.assertEqual(len(resolved["cluster"]["tiles"]), size * size)
                self.assertGreater(geometry["capacity"], 0)

    def test_synthesis_tracks_the_parameterized_design_name(self):
        script = (campaign.ROOT / "flows/synth/run.tcl").read_text()
        self.assertIn(
            "set ELABORATED_DESIGN [get_object_name [current_design]]", script)
        self.assertIn("current_design $ELABORATED_DESIGN", script)
        self.assertNotIn("current_design $TOP_MODULE", script)


class CampaignReportTest(unittest.TestCase):
    def write_reports(self, run_dir, top="bct"):
        reports = run_dir / "reports"
        reports.mkdir(parents=True)
        (reports / f"{top}_area.rpt").write_text(
            "Number of cells: 120\nCombinational area: 123.5\n"
            "Noncombinational area: 42.0\nTotal cell area: 165.5\n")
        (reports / f"{top}_qor.rpt").write_text(
            "Critical Path Length: 3.75\nCritical Path Slack: 0.25\n"
            "Total Negative Slack: 0.00\nNo. of Violating Paths: 0\n")
        (reports / f"{top}_timing.rpt").write_text("slack (MET) 0.25\n")
        (reports / f"{top}_power.rpt").write_text(
            "Total Dynamic Power = 12.0 mW\nCell Leakage Power = 340.0 uW\n")
        (reports / f"{top}_units.rpt").write_text("Time unit : 1ns\n")

    def test_report_parser_normalizes_power(self):
        with tempfile.TemporaryDirectory() as directory:
            run_dir = Path(directory)
            self.write_reports(run_dir)
            metrics, reports, parsed = campaign.parse_reports(run_dir, "bct")
        self.assertTrue(all(reports.values()))
        self.assertTrue(all(parsed.values()))
        self.assertEqual(metrics["area_total"], 165.5)
        self.assertEqual(metrics["timing_wns"], 0.25)
        self.assertAlmostEqual(metrics["power_dynamic_w"], 0.012)
        self.assertAlmostEqual(metrics["power_total_w"], 0.01234)
        self.assertTrue(metrics["timing_met"])

    def test_fake_make_run_produces_collectable_result(self):
        with tempfile.TemporaryDirectory() as directory:
            temporary = Path(directory)
            output = temporary / "campaign"
            technology = temporary / "technology.tcl"
            technology.write_text("# fake technology setup\n")
            fake_make = temporary / "fake_make.py"
            fake_make.write_text(
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                "values = dict(a.split('=', 1) for a in sys.argv[1:] if '=' in a)\n"
                "run = pathlib.Path(values['SYNTH_BUILD'])\n"
                "top = values['COCOTB_TOPLEVEL']\n"
                "r = run / 'reports'\n"
                "r.mkdir(parents=True, exist_ok=True)\n"
                "(r / f'{top}_area.rpt').write_text('Total cell area: 10.0\\n')\n"
                "(r / f'{top}_qor.rpt').write_text('Critical Path Slack: 0.1\\n')\n"
                "(r / f'{top}_timing.rpt').write_text('slack (MET) 0.1\\n')\n"
                "(r / f'{top}_power.rpt').write_text('Total Dynamic Power = 2 mW\\n')\n")
            fake_make.chmod(0o755)
            plan_args = argparse.Namespace(families="array", applications="ai", sizes="2",
                                           case_pattern=None)
            plan = campaign.make_plan(plan_args)
            campaign.materialize_plan(plan, output)
            run_args = argparse.Namespace(
                make=str(fake_make), tech_setup=technology, dc_shell="dc_shell",
                clock_period=4.0, synth_cpus=1, dc_setup=None, constraints=None, force=False)
            result = campaign.run_case(dict(plan["cases"][0]), run_args, output)
            self.assertEqual(result["status"], "success")
            self.assertEqual(result["area_total"], 10.0)
            self.assertTrue((output / "bundles").is_dir())
            state = json.loads((output / "runs" / result["id"] / "run.json").read_text())
            self.assertEqual(state["returncode"], 0)
            changed = dict(plan["cases"][0], execution_id="different-synthesis-context")
            self.assertEqual(campaign.case_result(changed, output)["status"], "stale")

    def test_log_excerpt_returns_only_nonempty_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "run.log"
            log.write_text("first\n\nsecond\nthird\n")
            self.assertEqual(campaign.log_excerpt(log, line_count=2), ["second", "third"])

    def test_log_excerpt_prioritizes_root_diagnostics(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "run.log"
            log.write_text(
                "header\nError: undefined symbol at design.sv:42\n" +
                "\n".join(f"ordinary output {index}" for index in range(20)) +
                "\nError: Cannot recover from previous errors.\nfinal line\n"
            )
            excerpt = campaign.log_excerpt(log, line_count=6)
        self.assertIn("Error: undefined symbol at design.sv:42", excerpt)
        self.assertIn("final line", excerpt)

    def test_build_cleanup_preserves_campaign_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            metadata = run / "case.json"
            metadata.write_text("{}\n")
            for name in prepare_build.OUTPUT_DIRECTORIES:
                output = run / name
                output.mkdir()
                (output / "stale").write_text("old output\n")

            prepare_build.prepare_build(run)

            self.assertTrue(metadata.is_file())
            for name in prepare_build.OUTPUT_DIRECTORIES:
                self.assertFalse((run / name).exists())

    @patch("prepare_build.time.sleep")
    @patch("prepare_build.shutil.rmtree")
    def test_build_cleanup_retries_transient_nfs_failure(self, remove, sleep):
        remove.side_effect = [
            OSError(39, "Directory not empty"),
            None,
        ]
        prepare_build.remove_output("stale", attempts=2, initial_delay=0.25)
        self.assertEqual(remove.call_count, 2)
        sleep.assert_called_once_with(0.25)

    @patch("prepare_build.time.sleep")
    @patch("prepare_build.shutil.rmtree")
    def test_build_cleanup_reports_persistent_nfs_failure(self, remove, sleep):
        remove.side_effect = OSError(39, "Directory not empty")
        with self.assertRaisesRegex(OSError, "Directory not empty"):
            prepare_build.remove_output("stale", attempts=3, initial_delay=0.1)
        self.assertEqual(remove.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_build_cleanup_quarantines_persistent_busy_output(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            output = run / "db"
            output.mkdir()
            (output / "open.nfs").write_text("busy\n")
            busy = OSError(errno.EBUSY, "Device or resource busy")
            with patch.object(prepare_build, "OUTPUT_DIRECTORIES", ("db",)), \
                    patch("prepare_build.remove_output", side_effect=busy):
                prepare_build.prepare_build(run)

            self.assertFalse(output.exists())
            quarantined = list((run / prepare_build.QUARANTINE_DIRECTORY).iterdir())
            self.assertEqual(len(quarantined), 1)
            self.assertTrue((quarantined[0] / "open.nfs").is_file())

    @patch("campaign.shutil.which", return_value=None)
    def test_run_validation_rejects_missing_dc_shell(self, _which):
        with tempfile.TemporaryDirectory() as directory:
            technology = Path(directory) / "technology.tcl"
            technology.write_text("# setup\n")
            args = argparse.Namespace(
                tech_setup=technology, dc_setup=None, constraints=None,
                jobs=1, synth_cpus=1, clock_period=4.0, dc_shell="dc_shell")
            with self.assertRaisesRegex(ValueError, "Design Compiler executable not found"):
                campaign.validate_run_arguments(args)

    def test_synthesis_mode_is_forwarded_and_invalidates_resume_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            technology = Path(directory) / "setup.tcl"
            technology.write_text("# fixture libraries\n")
            constraints = Path(directory) / "blocks.tcl"
            constraints.write_text("# fixture interface budget\n")
            args = argparse.Namespace(make="make", tech_setup=technology, dc_setup=None,
                constraints=None, dc_shell="dc_shell", dc_args="-64bit", clock_period=10,
                synth_cpus=1, synth_mode="top-down", synth_compile_args="-no_autoungroup",
                synth_block_constraints=constraints)
            case = dict(case_fingerprint="fixture", scope="tile", top="bct", parameters={})
            first = campaign.execution_identity(case, args, "fixture-revision")
            args.synth_mode = "bottom-up"
            second = campaign.execution_identity(case, args, "fixture-revision")
            self.assertNotEqual(first, second)
            command = campaign.synth_command(case, args, Path(directory), Path(directory) / "run")
            for item in ("SYNTH_MODE=bottom-up", "DC_ARGS=-64bit", "SYNTH_CPUS=1",
                         "SYNTH_COMPILE_ARGS=-no_autoungroup",
                         f"SYNTH_BLOCK_CONSTRAINTS={constraints}"):
                self.assertIn(item, command)
            constraints.write_text("# different interface budget\n")
            self.assertNotEqual(second, campaign.execution_identity(case, args, "fixture-revision"))


if __name__ == "__main__":
    unittest.main()
