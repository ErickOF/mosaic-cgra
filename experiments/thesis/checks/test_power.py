"""Power orchestration checks with synthetic tool outputs, never silicon evidence."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power
from attach_power import attach, evaluate
from bundle import generate
from cases import ROOT, architecture, digest, scenarios
from flavor.generate import digest as file_digest
from results import collect
from run import save, summary

DC_VERSION_OUTPUT = (
    "\ndc_shell version    -  U-2022.12-SP6\n"
    "dc_shell build date -  Aug 23, 2023\n"
    "Site Identification Number: fixture\n"
)


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        bundle, record = generate(architecture("H", rows=2, cols=2), self.path / "bundles")
        # Two synthetic copy repetitions allow checking disjoint capture sums
        # independently of the much larger real E7 AXPY schedule.
        job = deepcopy(next(j for j in scenarios("E0") if j["case"]["workload"] == "copy"))
        job["repetitions"] = 2
        def window(start, end):
            return dict(start_cycle=start, end_cycle=end, clock_period_ns=10,
                        start_time_ns=10 * start, end_time_ns=10 * end)
        self.gate = dict(status="PASS", job=job, phase="readback", descriptors=[],
            schedule=dict(mapping={}), expected=job["case"]["expected"],
            observed=job["case"]["expected"],
            verified_repetitions=[job["case"]["expected"]] * 2,
            memory_sha256=dict(expected="SYNTHETIC", actual="SYNTHETIC"),
            metrics=dict(verified_outputs=16, kernel_cycles=20, kernel_time_s=2e-7),
            windows=dict(configuration=window(10, 20), kernel=None,
                configuration_segments=[window(10, 20), window(120, 130)],
                kernel_segments=[window(100, 110), window(200, 210)]))
        self.row = summary("E7", "H", job, record, bundle, dict(git_revision="fixture"))
        self.row["status"]["rtl"] = "PASS"
        self.row["metrics"].update(self.gate["metrics"])
        self.row["windows"] = self.gate["windows"]
        self.output = self.path / "campaign"
        self.summary = self.output / "runs/E7/H_copy/summary.json"
        save(self.path / "rtl.json", self.gate)
        save(self.path / "rtl-trace.json", [])
        self.row["artifacts"].update(functional=str(self.path / "rtl.json"),
                                     trace=str(self.path / "rtl-trace.json"))
        save(self.summary, self.row)
        self.point = dict(technology="SYNTHETIC_TEST_FIXTURE", library_corner="fixture",
            voltage_v=1.0, clock_period_ns=10, memory_model="fixture",
            simulator_version="fixture", power_tool_version="fixture")
        self.config = self.path / "site.toml"
        self.config.write_text('[operating_point]\ntechnology="fixture"\n'
            'library_corner="fixture"\nvoltage_v=1.0\nclock_period_ns=10\nmemory_model="fixture"\n')
        self.model = self.path / "cells.v"
        self.model.write_text("// synthetic standard-cell models\n")
        self.tech = self.path / "setup.tcl"
        self.tech.write_text("# synthetic technology setup\n")
        self.inputs = {}
        for name in ("netlist", "sdc", "sdf"):
            self.inputs[name] = self.path / name
            self.inputs[name].write_text("synthetic handoff\n")
        self.args = argparse.Namespace(output=self.output, config=self.config, sim="vcs",
            sim_bin_dir=None, make="make", compile_args="-debug_access+all", sim_args="+site=1",
            cell_models=[self.model], tech_setup=self.tech, dc_setup="", power_tech_setup=self.tech,
            power_tool_setup="", dc_shell="dc_shell", power_shell="pt_shell", dc_args="",
            power_args="", synth_cpus=4, synth_constraints="", synth_compile_args="",
            tool_timeout=120,
            experiment=None, variant=None, case=None)
        self.calls = []

    def fake_gate(self, args, row, inputs, job, directory, *, script=None, intervals=None):
        directory.mkdir(parents=True)
        paths = dict(gate_functional=directory / "functional.json",
            gate_trace=directory / "trace.json", gate_xml=directory / "results.xml",
            gate_coverage=directory / "coverage.json")
        save(paths["gate_functional"], self.gate)
        save(paths["gate_trace"], [])
        save(paths["gate_coverage"], dict(status="PASS"))
        paths["gate_xml"].write_text('<testsuites><testsuite><testcase name="ThesisTest" '
                                     'classname="test_thesis"/></testsuite></testsuites>')
        if script:
            for item in intervals:
                w = item["window"]
                duration = w["end_time_ns"] - w["start_time_ns"]
                (directory / item["filename"]).write_text(
                    f"(SAIFILE (TIMESCALE 1 ns) (DURATION {duration}) (INSTANCE cluster))")
        return deepcopy(self.gate), paths

    def fake_make(self, args, target, variables, log, *, environment=None):
        self.calls.append((target, variables, environment))
        if target == "synth":
            for name in ("cluster_syn.v", "cluster.sdc", "cluster.sdf"):
                path = Path(variables["SYNTH_BUILD"]) / "netlist" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("synthetic DC output\n")
            if variables.get("SYNTH_MODE") == "bottom-up":
                save(Path(variables["SYNTH_BUILD"]) / "hierarchical/synthesis.json",
                     dict(schema="synthetic-partition-fixture", status="PASS"))
            return
        self.assertEqual(target, "power-report")
        build = Path(variables["POWER_BUILD"])
        reports = build / "reports"
        reports.mkdir()
        for name in ("timing_setup.rpt", "timing_hold.rpt", "check_timing.rpt",
                     "activity.rpt", "activity_unannotated.rpt", "power.rpt"):
            (reports / name).write_text("Synthetic tool report\n")
        (reports / "units.rpt").write_text("Time Unit : 1ns\n")
        save(reports / "timing_raw.json", dict(setup_slack=0.1, hold_slack=0.05, clock_period=10))
        save(build / "summary.json", dict(analysis="mapped_netlist_estimate", duration_s=1e-7,
            average_power_w=dict(total=0.002),
            saif_annotation=dict(file_annotated_nets=30, file_annotated_percent=95.5),
            inputs={name: str(variables.get(variable, "")) for name, variable in (
                ("netlist", "NETLIST_FILE"), ("sdc", "POWER_SDC_FILE"), ("saif", "POWER_SAIF_FILE"),
                ("sdf", "SDF_FILE"), ("spef", "SPEF_FILE"))}))

    def measure(self):
        directory = self.path / "measurement"
        directory.mkdir()
        with patch.object(power, "gate_run", side_effect=self.fake_gate), \
                patch.object(power, "make", side_effect=self.fake_make), redirect_stdout(io.StringIO()):
            return power.measure(self.args, self.row, self.gate["job"], self.inputs,
                                 self.point, directory)

    def test_complete_segment_energy_and_report_regeneration(self):
        proofs = self.measure()
        attach(self.summary, proofs["configuration"], phase="configuration")
        row = attach(self.summary, proofs["kernel"])
        self.assertEqual(row["status"]["energy"], "PASS")
        self.assertAlmostEqual(row["metrics"]["energy_kernel_j"], 4e-10)
        self.assertAlmostEqual(row["metrics"]["energy_config_j"], 4e-10)
        self.assertAlmostEqual(row["metrics"]["energy_per_output_j"], 4e-10 / 16)
        self.assertAlmostEqual(row["metrics"]["average_power_w"], 0.002)
        self.assertEqual(row["metrics"]["power_analysis"], "mapped_netlist_estimate")
        extracted = collect(self.output)[0]
        self.assertEqual(extracted["energy_status"], "PASS")
        self.assertAlmostEqual(extracted["energy_kernel_j"], 4e-10)
        # Changing a raw report invalidates energy during a later collection.
        proof = json.loads(proofs["kernel"].read_text())
        saif = Path(proof["segments"][0]["artifacts"]["saif"]["path"])
        saif.write_text("changed")
        extracted = collect(self.output)[0]
        self.assertEqual(extracted["energy_status"], "BLOCKED")
        self.assertIsNone(extracted["energy_kernel_j"])
        self.assertIsNone(extracted["average_power_w"])

    def test_missing_duplicate_and_wrong_phase_segments_are_rejected(self):
        proofs = self.measure()
        proof = json.loads(proofs["kernel"].read_text())
        for mutation in (lambda p: p["segments"].pop(),
                         lambda p: p["segments"][1].update(index=0),
                         lambda p: p.update(phase="configuration")):
            changed = deepcopy(proof)
            mutation(changed)
            save(proofs["kernel"], changed)
            with self.assertRaises(ValueError):
                evaluate(self.row, proofs["kernel"])

    def test_timing_units_clock_and_negative_slack_are_checked(self):
        directory = self.path / "timing"
        directory.mkdir()
        (directory / "units.rpt").write_text("Time Unit : 1ps\n")
        (directory / "check_timing.rpt").write_text("Synthetic clean timing checks\n")
        save(directory / "timing_raw.json", dict(setup_slack=100, hold_slack=20, clock_period=10000))
        self.assertAlmostEqual(power.timing_result(directory, 10)["worst_slack_ns"], 0.02)
        for raw in (dict(setup_slack=-1, hold_slack=20, clock_period=10000),
                    dict(setup_slack=100, hold_slack=-1, clock_period=10000),
                    dict(setup_slack=100, hold_slack=20, clock_period=4000)):
            save(directory / "timing_raw.json", raw)
            with self.assertRaises(ValueError):
                power.timing_result(directory, 10)
        save(directory / "timing_raw.json", dict(setup_slack=100, hold_slack=20, clock_period=10000))
        (directory / "check_timing.rpt").write_text("Warning: Unconstrained endpoints\n")
        with self.assertRaisesRegex(ValueError, "check_timing has warnings"):
            power.timing_result(directory, 10)

    def test_gate_replay_must_match_markers(self):
        def different(*args, **kwargs):
            gate, paths = self.fake_gate(*args, **kwargs)
            if kwargs.get("script"):
                gate["windows"]["kernel_segments"][0]["end_time_ns"] += 10
            return gate, paths
        directory = self.path / "replay"
        directory.mkdir()
        with patch.object(power, "gate_run", side_effect=different):
            with self.assertRaisesRegex(ValueError, "replay differs"):
                power.measure(self.args, self.row, self.gate["job"], self.inputs,
                              self.point, directory)

    def test_gate_run_forwards_sdf_and_capture_options_to_existing_recipes(self):
        directory = self.path / "gate"
        def simulator(args, root, test_dir, top, module, test_class, build, sources, **kwargs):
            self.assertEqual(kwargs["target"], "gate-saif")
            self.assertIn("-lca", args.compile_args)
            variables = kwargs["make_variables"]
            self.assertEqual(variables["SDF_FILE"], self.inputs["sdf"])
            self.assertEqual(variables["NETLIST_FILE"], self.inputs["netlist"])
            self.assertEqual(variables["CELL_MODELS"], str(self.model))
            self.assertEqual(variables["SAIF_SCOPE"], "cluster")
            self.assertEqual(kwargs["environment"]["THESIS_BUNDLE"], self.row["artifacts"]["bundle"])
            self.assertEqual(kwargs["environment"]["THESIS_PROGRESS"], "1")
            self.assertEqual(kwargs["environment"]["THESIS_PROGRESS_CONTEXT"], "VCS SAIF replay")
            self.assertTrue(callable(kwargs["process_runner"]))
            raw = directory / "case_00/functional.json"
            save(raw, self.gate)
            save(directory / "coverage.json", dict(status="PASS"))
            (directory / "results.xml").write_text('<testsuites><testsuite><testcase '
                'name="ThesisTest" classname="test_thesis"/></testsuite></testsuites>')
            return (argparse.Namespace(returncode=0), directory / "simulation.log",
                    directory / "results.xml", directory / "coverage.json")
        with patch.object(power, "run_simulation", side_effect=simulator):
            gate, _ = power.gate_run(self.args, self.row, self.inputs, self.gate["job"],
                directory, script=self.path / "capture.tcl", intervals=power.captures(self.gate))
        self.assertEqual(gate, self.gate)
        self.assertEqual(self.args.compile_args, "-debug_access+all")

    def test_orchestration_synthesizes_and_preserves_rtl_on_missing_settings(self):
        self.args.dc_args = "-64bit -topographical_mode"
        with patch.object(power, "settings", return_value=({}, self.point, {})), \
                patch.object(power, "gate_run", side_effect=self.fake_gate), \
                patch.object(power, "make", side_effect=self.fake_make), \
                patch.object(power, "tool_info", return_value={}) as query, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(power.run(self.args), 0)
        query.assert_called_once()
        self.assertTrue(query.call_args.kwargs["no_init"])
        self.assertEqual(query.call_args.kwargs["arguments"], self.args.dc_args)
        self.assertEqual(query.call_args.kwargs["product"], "dc")
        self.assertEqual([c[0] for c in self.calls].count("synth"), 1)
        self.assertEqual([c[0] for c in self.calls].count("power-report"), 4)
        synth = self.calls[0][1]
        self.assertEqual(synth["SYNTH_CLOCK_PERIOD"], 10)
        self.assertEqual(synth["DC_ARGS"], self.args.dc_args)
        self.assertIn("/rtl/cluster.sv", synth["VERILOG_SOURCES"])
        for _, variables, environment in self.calls[1:]:
            self.assertEqual(environment["MOSAIC_POWER_TIMING_EVIDENCE"], "1")
            self.assertEqual(variables["POWER_SAIF_STRIP_PATH"], "cluster")
        with patch.object(power, "settings", side_effect=FileNotFoundError("Set TECH_SETUP_TCL")), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as stderr:
            self.assertEqual(power.run(self.args), 1)
        row = json.loads(self.summary.read_text())
        self.assertEqual(row["status"]["rtl"], "PASS")
        self.assertEqual(row["status"]["energy"], "BLOCKED")
        self.assertIsNone(row["metrics"]["energy_kernel_j"])
        self.assertNotIn("power_evidence", row)
        self.assertIn("Set TECH_SETUP_TCL", stderr.getvalue())

    def test_bottom_up_options_and_manifest_reach_the_existing_power_flow(self):
        self.args.synth_mode = "bottom-up"
        self.args.synth_block_constraints = self.tech
        with patch.object(power, "settings", return_value=({}, self.point, {})), \
                patch.object(power, "gate_run", side_effect=self.fake_gate), \
                patch.object(power, "make", side_effect=self.fake_make), \
                patch.object(power, "tool_info", return_value={}), redirect_stdout(io.StringIO()):
            self.assertEqual(power.run(self.args), 0)
        synth = self.calls[0][1]
        self.assertEqual(synth["SYNTH_MODE"], "bottom-up")
        self.assertEqual(synth["SYNTH_BLOCK_CONSTRAINTS"], self.tech)
        evidence = next(self.output.glob("power/E7/*/H/*/kernel-evidence.json"))
        proof = json.loads(evidence.read_text())
        for key in ("synthesis_manifest", "hierarchical.py", "hierarchical.tcl", "block_constraints.tcl"):
            self.assertIn(key, proof["artifacts"])
        self.assertEqual(json.loads(self.summary.read_text())["status"]["energy"], "PASS")
        row = json.loads(self.summary.read_text())
        self.assertEqual(row["operating_point"]["synthesis_profile"]["mode"], "bottom-up")
        from results import relative
        other = deepcopy(row)
        other["operating_point"]["synthesis_profile"]["mode"] = "top-down"
        with self.assertRaisesRegex(ValueError, "operating_point"):
            relative(row, other)

    def test_dc_identity_exit_one_does_not_accept_failed_synthesis(self):
        compiler = self.path / "dc_shell"
        compiler.write_text(f"#!{sys.executable}\nimport sys\n"
                            f"print({DC_VERSION_OUTPUT!r})\nsys.exit(1)\n")
        compiler.chmod(0o755)
        self.args.dc_shell = str(compiler)
        with patch.object(power, "settings", return_value=({}, self.point, {})), \
                patch.object(power, "make", side_effect=RuntimeError("synth failed (exit 1)")) as make, \
                patch.object(power, "gate_run") as simulation, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(power.run(self.args), 1)
        make.assert_called_once()
        self.assertEqual(make.call_args.args[1], "synth")
        simulation.assert_not_called()
        row = json.loads(self.summary.read_text())
        self.assertEqual(row["status"]["rtl"], "PASS")
        self.assertEqual(row["status"]["energy"], "BLOCKED")
        self.assertEqual(row["reason"], "synth failed (exit 1)")
        self.assertIsNone(row["metrics"]["energy_kernel_j"])
        record = next(self.output.glob("power/E7/*/H/*/synth/tool.json"))
        info = json.loads(record.read_text())
        self.assertEqual(info["returncode"], 1)
        self.assertEqual(info["version_id"], "U-2022.12-SP6")

    def test_settings_require_real_site_labels_and_vcs_identity(self):
        self.args.cell_models = str(self.model)
        self.args.power_tech_setup = ""
        self.args.power_args = "-64bit"
        with patch.object(power, "simulator_info", return_value=dict(returncode=0,
                version="Compiler version = VCS-MX V-2023.12-SP1")), \
                patch.object(power, "tool_info", return_value=dict(version="PT fixture")) as query:
            _, point, _ = power.settings(self.args)
        self.assertEqual(query.call_args.kwargs["timeout"], 120)
        self.assertTrue(query.call_args.kwargs["no_init"])
        self.assertEqual(query.call_args.kwargs["arguments"], "-64bit")
        self.assertEqual(query.call_args.kwargs["log"].name, "primetime-version.log")
        self.assertEqual(point["simulator_version"], "V-2023.12-SP1")
        self.assertEqual(self.args.cell_models, [self.model])
        self.assertEqual(self.args.power_tech_setup, self.tech)
        self.config.write_text(self.config.read_text().replace('technology="fixture"',
                                                               'technology="SET_TO_YOUR_TECHNOLOGY"'))
        with self.assertRaisesRegex(ValueError, "operating_point.technology"):
            power.settings(self.args)

    def test_nonzero_vcs_identity_query_does_not_block_real_version(self):
        self.args.cell_models = str(self.model)
        diagnostic = dict(returncode=1,
            version="Compiler version = VCS-MX U-2022.12-SP5\nNo input files: fixture",
            executable="/site/vcs/bin/vcs", command=["/site/vcs/bin/vcs", "-full64", "-ID"])
        with patch.object(power, "simulator_info", return_value=diagnostic), \
                patch.object(power, "tool_info", return_value=dict(version="PT fixture")) as query, \
                redirect_stdout(io.StringIO()) as stdout:
            _, point, versions = power.settings(self.args)
        self.assertEqual(point["simulator_version"], "U-2022.12-SP5")
        self.assertEqual(versions["simulator"]["returncode"], 1)
        self.assertIn("version query exited 1", stdout.getvalue())
        query.assert_called_once()
        record = next(self.output.glob("power/tool-checks/*/vcs-version.json"))
        self.assertEqual(json.loads(record.read_text()), diagnostic)

    def test_unidentified_vcs_fails_before_primetime_and_exposes_diagnostic(self):
        self.args.cell_models = str(self.model)
        diagnostic = dict(returncode=1, version="Error-[VCS_COM_UNE] Cannot find VCS compiler\n"
            "VCS_HOME (/site/vcs/U-2023.03-SP2/linux) is selecting a directory in which "
            "there isn't a compiler '/site/vcs/U-2023.03-SP2/linux/bin/vcs1'.",
            executable="/site/vcs/bin/vcs")
        with patch.object(power, "simulator_info", return_value=diagnostic), \
                patch.object(power, "tool_info") as query, redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, "exit 1") as error:
                power.settings(self.args)
        query.assert_not_called()
        self.assertIn("VCS_COM_UNE", str(error.exception))
        self.assertIn("vcs-version.json", str(error.exception))
        record = next(self.output.glob("power/tool-checks/*/vcs-version.json"))
        self.assertEqual(json.loads(record.read_text()), diagnostic)

    def test_physical_handoff_needs_exact_build_and_matching_sdf(self):
        entry = {name: str(path) for name, path in self.inputs.items()}
        spef = self.path / "cluster.spef"
        spef.write_text("synthetic extracted parasitics\n")
        entry["spef"] = str(spef)
        config = dict(netlists={self.row["build_id"]: entry})
        with patch.object(power, "make") as make:
            inputs = power.design_inputs(self.args, config, self.row, self.path / "unused")
            make.assert_not_called()
        self.assertEqual(inputs["spef"], spef)
        del entry["sdf"]
        with self.assertRaisesRegex(ValueError, "SDF and SPEF"):
            power.design_inputs(self.args, config, self.row, self.path / "unused")

    @unittest.skipUnless(shutil.which("tclsh"), "Tcl interpreter unavailable")
    def test_ucli_script_resets_each_capture_and_excludes_gaps(self):
        script = self.path / "capture.tcl"
        power.capture_script(power.captures(self.gate), script)
        wrapper = self.path / "ucli-stub.tcl"
        # This is a Tcl interpreter with synthetic UCLI commands. It validates
        # scheduling/quoting only, not native VCS monitoring behavior.
        wrapper.write_text('set now 0\nset origin 0\n'
            'proc config {args} {}\nproc quit {} {}\n'
            'proc run {args} { global now; if {[llength $args]} { '
            'incr now [string trimright [lindex $args 0] ns] } }\n'
            'proc power {args} { global now origin; switch -- [lindex $args 0] { '
            '-reset {set origin $now} -report {puts "[file tail [lindex $args 1]] '
            '$origin $now"} } }\nsource [lindex $argv 0]\n')
        result = subprocess.run(["tclsh", str(wrapper), str(script)], text=True, capture_output=True,
            env=os.environ | dict(MOSAIC_SAIF_SCOPE="cluster", MOSAIC_SAIF_TIME_UNIT="1e-9",
                                   MOSAIC_THESIS_CAPTURE_DIR=str(self.path / "capture dir")))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["configuration-000.saif 100 200",
            "kernel-000.saif 1000 1100", "configuration-001.saif 1200 1300",
            "kernel-001.saif 2000 2100"])

    def test_make_forwards_existing_server_settings(self):
        python = self.path / "capture-python"
        captured = self.path / "arguments.json"
        python.write_text(f"#!{sys.executable}\nimport json, sys\nfrom pathlib import Path\n"
                          f"Path({str(captured)!r}).write_text(json.dumps(sys.argv[1:]))\n")
        python.chmod(0o755)
        result = subprocess.run(["make", "thesis-power", "VCS_HOME=/site/vcs",
            f"PYTHON_BIN={python}", f"THESIS_BUILD={self.output}",
            "THESIS_POWER_CONFIG=/site/point.toml", "CELL_MODELS=/site/cells.v",
            "TECH_SETUP_TCL=/site/dc.tcl", "POWER_TECH_SETUP_TCL=/site/pt.tcl",
            "THESIS_TOOL_TIMEOUT=300", "THESIS_PROGRESS_INTERVAL=10", "SYNTH_MODE=bottom-up",
            "SYNTH_BLOCK_CONSTRAINTS=/site/blocks.sdc",
            "THESIS_ARGS=--experiment E3 --variant M"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        arguments = json.loads(captured.read_text())
        for argument in ('/site/vcs/bin', '/site/point.toml', '--cell-models=/site/cells.v',
                         '--tech-setup=/site/dc.tcl', '--power-tech-setup=/site/pt.tcl', 'E3', 'M'):
            self.assertIn(argument, arguments)
        self.assertIn("--tool-timeout=300", arguments)
        self.assertIn("--progress-interval=10", arguments)
        self.assertIn("--synth-mode=bottom-up", arguments)
        self.assertIn("--synth-block-constraints=/site/blocks.sdc", arguments)


class ToolProbeTests(unittest.TestCase):
    """Exercise real launcher processes without installing licensed tools."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)

    def executable(self, source):
        executable = self.path / "pt_shell"
        executable.write_text(f"#!{sys.executable}\n" + source)
        executable.chmod(0o755)
        return str(executable)

    def test_probe_skips_initialization_closes_stdin_and_records_command(self):
        executable = self.executable("import sys\n"
            "assert sys.argv[1:] == ['-no_init', '-version']\n"
            "assert sys.stdin.read() == ''\nprint('PrimeTime version fixture')\n")
        log = self.path / "probe.log"
        result = power.tool_info(executable, no_init=True, log=log)
        self.assertEqual(result["timeout_s"], 120)
        self.assertEqual(result["command"], [executable, "-no_init", "-version"])
        self.assertEqual(result["version"], "PrimeTime version fixture")
        self.assertIn("PrimeTime version fixture", log.read_text())
        self.assertIn("Timeout: 120 s", log.read_text())

    def test_configured_timeout_allows_slow_startup(self):
        executable = self.executable("import time\ntime.sleep(0.2)\nprint('DC version fixture')\n")
        result = power.tool_info(executable, timeout=2)
        self.assertEqual(result["command"], [executable, "-version"])
        self.assertEqual(result["timeout_s"], 2)

    def test_dc_release_parser_uses_product_identity(self):
        for output, expected in ((DC_VERSION_OUTPUT, "U-2022.12-SP6"),
                (" dc_shell version : V-2023.12-SP1\n", "V-2023.12-SP1"),
                ("SYNOPSYS=/site/syn/U-2022.12-SP6", None),
                ("dc_shell build date - Aug 23, 2023", None),
                ("dc_shell: license checkout failed", None)):
            with self.subTest(output=output):
                self.assertEqual(power.dc_version(output), expected)

    def test_dc_version_exit_one_retains_identity_status_and_full_output(self):
        executable = self.executable(f"import sys\nprint({DC_VERSION_OUTPUT!r})\nsys.exit(1)\n")
        log = self.path / "dc-version.log"
        with redirect_stdout(io.StringIO()) as stdout:
            info = power.tool_info(executable, product="dc", no_init=True, log=log)
        self.assertEqual(info["version"], "U-2022.12-SP6")
        self.assertEqual(info["returncode"], 1)
        self.assertIn("dc_shell build date", info["output"])
        self.assertIn("Exit: 1", log.read_text())
        self.assertIn("version query exited 1", stdout.getvalue())
        # This exception is restricted to the DC query and the observed status.
        with self.assertRaisesRegex(ValueError, "exit 1"):
            power.tool_info(executable)
        executable = self.executable(f"import sys\nprint({DC_VERSION_OUTPUT!r})\nsys.exit(2)\n")
        with self.assertRaisesRegex(ValueError, "exit 2"):
            power.tool_info(executable, product="dc")

    def test_dc_unknown_output_fails_even_if_query_returns_zero(self):
        executable = self.executable("print('Unrecognized DC output: fixture')\n")
        with self.assertRaisesRegex(ValueError, "Cannot identify tool version"):
            power.tool_info(executable, product="dc")

    def test_probe_preserves_site_mode_and_bypasses_startup_script(self):
        executable = self.executable("import sys\n"
            "if '-no_init' not in sys.argv:\n"
            "    print('Error: site startup failed: fixture')\n    sys.exit(1)\n"
            "assert sys.argv[1:] == ['-64bit', '-topographical_mode', '-no_init', '-version']\n"
            "print('Design Compiler version fixture')\n")
        result = power.tool_info(executable, no_init=True, arguments="-64bit -topographical_mode")
        self.assertEqual(result["returncode"], 0)
        self.assertEqual(result["command"], [executable, "-64bit", "-topographical_mode",
                                             "-no_init", "-version"])

    def test_timeout_preserves_output_and_terminates_launcher_children(self):
        pidfile = self.path / "child.pid"
        child_source = ("import os, time\nfrom pathlib import Path\n"
                        f"Path({str(pidfile)!r}).write_text(str(os.getpid()))\n"
                        "time.sleep(300)\n")
        # The launcher exits but its child keeps the output pipe open. Killing
        # only the launcher would leave communicate() blocked and leak a child.
        executable = self.executable("import subprocess, sys\n"
            f"subprocess.Popen([sys.executable, '-c', {child_source!r}])\n"
            f"print({DC_VERSION_OUTPUT!r}, flush=True)\n"
            "print('Waiting for a license: fixture', flush=True)\n")
        log = self.path / "timeout.log"
        try:
            with self.assertRaisesRegex(ValueError, "THESIS_TOOL_TIMEOUT") as error:
                power.tool_info(executable, timeout=1, no_init=True, product="dc", log=log)
            self.assertIn(str(log), str(error.exception))
            self.assertIn("Waiting for a license: fixture", log.read_text())
            self.assertTrue(pidfile.exists())
            pid = int(pidfile.read_text())
            stat = Path(f"/proc/{pid}/stat")
            if stat.exists():
                self.assertEqual(stat.read_text().split()[2], "Z", "Probe child is still running")
        finally:
            if pidfile.exists():
                try:
                    os.kill(int(pidfile.read_text()), signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_failed_probe_keeps_diagnostic_and_never_invents_version(self):
        executable = self.executable("import sys\n"
            "print('License checkout failed: fixture', file=sys.stderr)\nsys.exit(2)\n")
        log = self.path / "failed.log"
        with self.assertRaisesRegex(ValueError, "exit 2") as error:
            power.tool_info(executable, log=log)
        self.assertIn("License checkout failed: fixture", log.read_text())
        self.assertIn("License checkout failed: fixture", str(error.exception))
        executable = self.executable("# Deliberately empty output\n")
        with self.assertRaisesRegex(ValueError, "Cannot identify tool version"):
            power.tool_info(executable)

    def test_invalid_timeout_never_starts_a_tool(self):
        with patch.object(power.subprocess, "Popen") as process:
            for timeout in (0, -1, float("nan"), float("inf")):
                with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                    power.tool_info("pt_shell", timeout=timeout)
            process.assert_not_called()


@unittest.skipUnless(shutil.which("tclsh"), "Tcl interpreter unavailable")
class PrimeTimeScriptTests(unittest.TestCase):
    def test_optional_timing_evidence_is_valid_json_and_requires_paths(self):
        # Execute the real flow with Tcl aliases standing in for licensed
        # PrimeTime commands. This checks the flow's control and JSON output.
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            tech = directory / "tech.tcl"
            tech.write_text("set link_library {fixture.db}\n")
            stub = directory / "pt-stub.tcl"
            stub.write_text('proc set_app_var {args} {}\n'
                'foreach cmd {read_verilog current_design link_design read_sdc update_timing '
                'read_saif update_power} {proc $cmd {args} {return 1}}\n'
                'proc get_ports {args} {return i_clk}\n'
                'proc get_clocks {args} {return CLK}\n'
                'proc sizeof_collection {collection} {return [llength $collection]}\n'
                'proc get_timing_paths {args} { '
                'if {[info exists ::env(EMPTY_PATHS)]} {return {}}; return path }\n'
                'proc get_attribute {obj attr} { '
                'if {$attr eq "period"} {return 10}; return 0.1 }\n'
                'proc report {args} {set file [open [lindex $args end] w]; '
                'puts $file "Time Unit : 1ns"; close $file}\n'
                'foreach cmd {report_units report_timing report_power report_switching_activity '
                'check_timing} {interp alias {} $cmd {} report}\n'
                'source [lindex $argv 0]\n')
            environment = os.environ | dict(MOSAIC_POWER_TOP="cluster",
                MOSAIC_POWER_BUILD=str(directory), MOSAIC_POWER_TECH_SETUP=str(tech),
                MOSAIC_POWER_TOOL_SETUP="", MOSAIC_POWER_NETLIST="fixture.v",
                MOSAIC_POWER_SDC="fixture.sdc", MOSAIC_POWER_SPEF="",
                MOSAIC_POWER_SAIF="fixture.saif", MOSAIC_POWER_STRIP_PATH="cluster",
                MOSAIC_POWER_TIMING_EVIDENCE="1")
            result = subprocess.run(["tclsh", str(stub), str(ROOT / "flows/power/run.tcl")],
                                    env=environment, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            timing = power.timing_result(directory / "reports", 10)
            self.assertEqual(timing["status"], "PASS")
            self.assertEqual(timing["worst_slack_ns"], 0.1)
            result = subprocess.run(["tclsh", str(stub), str(ROOT / "flows/power/run.tcl")],
                env=environment | dict(EMPTY_PATHS="1"), capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("constrained setup and hold paths", result.stderr)


if __name__ == "__main__":
    unittest.main()
