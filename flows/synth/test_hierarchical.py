"""Run the real Make/Python/Tcl flow against a process-based DC model.

These checks establish orchestration and handoff contracts. The model does
not perform licensed synthesis or establish memory use, timing or equivalence.
"""

from copy import deepcopy
from contextlib import redirect_stdout
from datetime import datetime
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import hierarchical

ROOT = Path(__file__).resolve().parents[2]
MODEL = Path(__file__).with_name("fixtures") / "dc_model.tcl"
sys.path.insert(0, str(ROOT / "src/val/lib"))
from mosaic_uvm.process import run_logged


@unittest.skipUnless(shutil.which("make") and shutil.which("tclsh"), "make and Tcl required")
class HierarchicalTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.build = self.directory / "build"
        self.events = self.directory / "events.txt"
        self.rtl = self.directory / "cluster.sv"
        self.rtl.write_text("module cluster(input i_clk, output o_result); endmodule\n")
        self.library = self.directory / "test.db"
        self.library.write_text("Synthetic library for orchestration tests only\n")
        self.tech = self.directory / "libraries.tcl"
        self.tech.write_text("set target_library {test.db}\nset link_library {}\n"
                             f"set search_path [list {hierarchical.tcl_value(str(self.directory))}]\n")
        self.executable = self.directory / "dc_shell"
        self.executable.write_text(f"#!{sys.executable}\nimport os, sys\n"
            f"os.execvp('tclsh', ['tclsh', {str(MODEL)!r}, *sys.argv[1:]])\n")
        self.executable.chmod(0o755)

    def command(self, *arguments):
        return ["make", "--no-print-directory", "synth", "SYNTH_MODE=bottom-up",
            f"PYTHON_BIN={sys.executable}", f"DC_SHELL={self.executable}",
            f"TECH_SETUP_TCL={self.tech}", f"SYNTH_BUILD={self.build}",
            "COCOTB_TOPLEVEL=cluster", f"VERILOG_SOURCES={self.rtl}",
            "SYNTH_CLOCK_PERIOD=10", "SYNTH_CPUS=1", *arguments]

    def synth(self, *arguments, environment=None):
        return subprocess.run(self.command(*arguments), cwd=ROOT,
            env=os.environ | dict(TEST_DC_EVENTS=str(self.events)) | (environment or {}),
            text=True, capture_output=True, timeout=30)

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads((self.build / "hierarchical/synthesis.json").read_text())

    def retry(self, *arguments, check_only=False, environment=None):
        target = "synth-check-integration" if check_only else "synth-retry-integration"
        return subprocess.run(["make", "--no-print-directory", target,
            f"PYTHON_BIN={sys.executable}", f"SYNTH_BUILD={self.build}", *arguments], cwd=ROOT,
            env=os.environ | dict(TEST_DC_EVENTS=str(self.events)) | (environment or {}),
            text=True, capture_output=True, timeout=30)

    def failed_integration(self, *arguments):
        result = self.synth(*arguments, environment=dict(TEST_FAIL="assemble:compile"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("top integration failed", result.stderr)
        self.assertEqual(len(list((self.build / "hierarchical").glob("p*/db/mapped.ddc"))), 5)

    def test_retry_maps_only_top_and_preserves_the_original_attempt(self):
        self.failed_integration("DC_ARGS=-no_init -64bit")
        originals = {path: path.read_bytes() for path in self.build.rglob("*") if path.is_file()}
        before = self.events.read_text()
        result = self.retry("DC_SHELL=/missing/launcher", "SYNTH_CLOCK_PERIOD=999",
            "SYNTH_COMPILE_ARGS=-retime", environment=dict(MOSAIC_SYNTH_TOP="wrong"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for path, contents in originals.items():
            self.assertEqual(path.read_bytes(), contents, str(path))
        events = self.events.read_text()[len(before):].splitlines()
        self.assertTrue(events)
        self.assertTrue(all(line.split()[1] == "assemble" for line in events))
        self.assertEqual(sum(" compile_ultra " in line for line in events), 1)
        self.assertFalse(any(" analyze " in line or " elaborate " in line for line in events))
        self.assertFalse(any("-retime" in line for line in events))
        root = self.build / "hierarchical/integration-retries"
        record_path = next(root.glob("*/recovery.json"))
        record = json.loads(record_path.read_text())
        self.assertEqual(record["status"], "PASS")
        self.assertFalse(record["original_completion_hashes"])
        manifest = json.loads(Path(record["synthesis_manifest"]).read_text())
        self.assertEqual(manifest["status"], "PASS")
        self.assertEqual(len(manifest["mapped_sha256"]), 5)
        self.assertEqual(len(manifest["output_sha256"]), 4)
        status = json.loads((record_path.parent / "assemble/status.json").read_text())
        self.assertEqual(status["command"][1:3], ["-no_init", "-64bit"])
        self.assertEqual(self.retry().returncode, 0)
        self.assertEqual(len(list(root.glob("*/recovery.json"))), 2)

    def test_checkpoint_check_starts_no_process_and_changes_no_files(self):
        self.failed_integration()
        before = {path: path.read_bytes() for path in self.directory.rglob("*") if path.is_file()}
        result = self.retry(check_only=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Validated 5 mapped partitions", result.stdout)
        after = {path: path.read_bytes() for path in self.directory.rglob("*") if path.is_file()}
        self.assertEqual(before, after)

    def test_retry_keeps_the_original_common_directory_for_relative_site_setup(self):
        (self.build / "site libraries").mkdir(parents=True)
        (self.build / "site libraries/test.db").write_text(self.library.read_text())
        self.library.unlink()
        self.tech.write_text("set target_library {test.db}\nset link_library {* test.db}\n"
                             "set search_path {{site libraries}}\n")
        dc_setup = self.directory / "dc_setup.tcl"
        dc_setup.write_text("source ./site_extension.tcl\n")
        (self.build / "site_extension.tcl").write_text("puts {RECOVERED COMMON SETUP}\n")
        self.failed_integration(f"DC_SETUP_TCL={dc_setup}")
        result = self.retry()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("RECOVERED COMMON SETUP", result.stdout)
        self.assertIn(f"PROJECT_HOME_SYN={self.build}", result.stdout)

    def test_retry_rejects_changed_inputs_and_jobs_before_starting_dc(self):
        self.failed_integration()
        work = self.build / "hierarchical"
        candidates = [self.rtl, self.tech, work / "p0000/job.tcl"]
        events = self.events.read_bytes()
        for path in candidates:
            with self.subTest(path=path):
                contents = path.read_bytes()
                path.write_bytes(contents + b"\n# modified input\n")
                result = self.retry()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("changed", result.stderr)
                self.assertEqual(self.events.read_bytes(), events)
                self.assertFalse((work / "integration-retries").exists())
                path.write_bytes(contents)

    def test_retry_rejects_missing_checkpoints_and_unsuccessful_or_running_stages(self):
        self.failed_integration()
        work = self.build / "hierarchical"
        missing = [work / "plan/top.ddc", work / "p0000/db/mapped.ddc",
                   work / "p0000/status.json", work / "request.json"]
        events = self.events.read_bytes()
        for path in missing:
            with self.subTest(path=path):
                contents = path.read_bytes()
                path.unlink()
                self.assertNotEqual(self.retry().returncode, 0)
                path.write_bytes(contents)
        for relative in ("p0000/status.json", "plan/status.json", "assemble/status.json"):
            path = work / relative
            contents = path.read_bytes()
            for state, code in (("RUNNING", None), ("EXITED", 1)):
                if relative == "assemble/status.json" and state == "EXITED":
                    continue  # A finished failed assembly is precisely what recovery accepts.
                with self.subTest(stage=relative, state=state):
                    record = json.loads(contents)
                    record.update(state=state, returncode=code)
                    path.write_text(json.dumps(record))
                    self.assertNotEqual(self.retry().returncode, 0)
            path.write_bytes(contents)
        self.assertEqual(self.events.read_bytes(), events)
        self.assertFalse((work / "integration-retries").exists())

    def test_retry_native_failure_never_publishes_a_partial_handoff(self):
        self.failed_integration()
        for environment in (dict(TEST_FAIL="assemble:compile"), dict(TEST_UNMAPPED="assemble"),
                            dict(TEST_DROP="*/netlist/*.sdf"), dict(TEST_CHANGE_INSTANCE="1"),
                            dict(TEST_MUTATE_SOURCE="1"), dict(TEST_MUTATE_MAPPED="1")):
            with self.subTest(environment=environment):
                # The mutation checks must not poison the next independent retry.
                paths = [self.rtl, *self.build.glob("hierarchical/p*/db/mapped.ddc")]
                original = {path: path.read_bytes() for path in paths}
                result = self.retry(environment=environment)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                root = self.build / "hierarchical/integration-retries"
                records = [json.loads(p.read_text()) for p in root.glob("*/recovery.json")]
                self.assertTrue(records)
                self.assertTrue(all(record["status"] == "FAIL" for record in records))
                self.assertFalse(list(root.glob("*/hierarchical/synthesis.json")))
                self.assertFalse(list(root.glob("*/netlist/cluster_syn.v")))
                self.assertFalse(list(root.glob("*/db/cluster.ddc")))
                for path, contents in original.items():
                    path.write_bytes(contents)

    def test_retry_checks_completion_time_hashes_when_available(self):
        self.assert_success(self.synth())
        result = self.retry()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        root = self.build / "hierarchical/integration-retries"
        record = json.loads(next(root.glob("*/recovery.json")).read_text())
        self.assertTrue(record["original_completion_hashes"])
        mapped = self.build / "hierarchical/p0000/db/mapped.ddc"
        mapped.write_text(mapped.read_text() + "\nmodified checkpoint\n")
        before = self.events.read_bytes()
        result = self.retry()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(mapped), result.stderr)
        self.assertEqual(self.events.read_bytes(), before)

    def test_retry_rejects_inconsistent_saved_plan_and_request(self):
        self.failed_integration()
        work = self.build / "hierarchical"
        request_path = work / "request.json"
        plan_path = work / "plan/plan.json"
        request = request_path.read_bytes()
        plan = plan_path.read_bytes()
        events = self.events.read_bytes()
        mutations = (
            (request_path, lambda r: r["environment"].update(MOSAIC_SYNTH_BUILD="/another/build")),
            (request_path, lambda r: r["command"].__setitem__(0, "/missing/dc_shell")),
            (request_path, lambda r: r["input_sha256"].update({
                str(hierarchical.HERE / "hierarchical.tcl"): "0" * 64})),
            (plan_path, lambda p: p.update(top="another_top")),
            (plan_path, lambda p: p["partitions"].append(p["partitions"][0])),
            (plan_path, lambda p: p["partitions"][0].update(instances=["changed_instance"])),
        )
        for path, mutate in mutations:
            with self.subTest(path=path, mutate=mutate):
                value = json.loads(path.read_text())
                mutate(value)
                path.write_text(json.dumps(value))
                result = self.retry()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.events.read_bytes(), events)
                self.assertFalse((work / "integration-retries").exists())
            request_path.write_bytes(request)
            plan_path.write_bytes(plan)

    def test_unknown_comparison_fails_before_dc_and_preserves_prior_handoff(self):
        self.rtl.write_text("module cluster(input i_clk, output o_result);\n"
                            "assign o_result = ^i_clk !== 1'bx;\nendmodule\n")
        handoff = self.build / "netlist/cluster_syn.v"
        handoff.parent.mkdir(parents=True)
        handoff.write_text("previous mapped handoff\n")
        for mode in ("bottom-up", "top-down"):
            with self.subTest(mode=mode):
                result = self.synth(f"SYNTH_MODE={mode}")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ELAB-310", result.stdout)
                self.assertFalse(self.events.exists())
                self.assertEqual(handoff.read_text(), "previous mapped handoff\n")

    def test_parameterized_references_are_mapped_once_in_separate_processes(self):
        record = self.assert_success(self.synth("SYNTH_COMPILE_ARGS=-no_autoungroup"))
        parts = record["plan"]["partitions"]
        self.assertEqual(len(parts), 5)
        self.assertEqual(sum(len(p["instances"]) for p in parts), 6)
        refs = {part["reference"]: part for part in parts}
        self.assertEqual(refs["local_switch_WIDTH128"]["instances"], ["router_0", "router_1"])
        self.assertIn("bct_WIDTH128_ID0", refs)
        self.assertIn("bct_WIDTH128_ID1", refs)
        jobs = list((self.build / "hierarchical").glob("*/status.json"))
        statuses = [json.loads(path.read_text()) for path in jobs]
        self.assertEqual(len(statuses), 7)  # plan + five references + integration
        self.assertEqual(len({r["pid"] for r in statuses}), 7)
        self.assertTrue(all(r["state"] == "EXITED" and r["returncode"] == 0 for r in statuses))
        ordered = sorted(statuses, key=lambda item: item["started_at"])
        for before, after in zip(ordered, ordered[1:]):
            self.assertLessEqual(datetime.fromisoformat(before["finished_at"]),
                                 datetime.fromisoformat(after["started_at"]))
        self.assertEqual(len(record["output_sha256"]), 4)
        self.assertTrue(all(Path(path).is_file() for path in record["mapped_sha256"]))
        events = self.events.read_text().splitlines()
        compiles = [line for line in events if " compile_ultra " in line]
        self.assertEqual(len(compiles), 6)
        for line in compiles:
            self.assertIn("-no_boundary_optimization", line)
            self.assertEqual(line.count("-no_autoungroup"), 1)
            self.assertNotIn("-retime", line)
        self.assertEqual(sum(" analyze " in line for line in events), 1)
        self.assertFalse(any(" plan uniquify" in line for line in events))
        # The native Tcl fixture rejects colliding internal design names and
        # recompilation of a partition that was not protected before mapping.
        for part in parts:
            mapped = (self.build / "hierarchical" / part["id"] / "db/mapped.ddc").read_text()
            self.assertIn(part["id"] + "_", mapped)

    def test_symlinked_dc_launcher_keeps_its_invocation_name_in_every_stage(self):
        # Vendor launchers can dispatch by argv[0]. Invoking the symlink target
        # directly must fail even though the original dc_shell entry point works.
        dispatcher = self.directory / "vendor_launcher"
        dispatcher.write_text(f"#!{sys.executable}\nimport os, sys\n"
            "if os.path.basename(sys.argv[0]) != 'dc_shell':\n"
            "    sys.stderr.write('Error: The script is not supported.\\n')\n"
            "    sys.exit(1)\n"
            f"os.execvp('tclsh', ['tclsh', {str(MODEL)!r}, *sys.argv[1:]])\n")
        dispatcher.chmod(0o755)
        self.executable.unlink()
        self.executable.symlink_to(dispatcher.name)
        relative = os.path.relpath(self.directory, ROOT)
        for executable, search in (
                (str(self.executable), os.environ["PATH"]),
                (f"{relative}/dc_shell", os.environ["PATH"]),
                ("dc_shell", f"{self.directory}{os.pathsep}{os.environ['PATH']}"),
                ("dc_shell", f"{relative}{os.pathsep}{os.environ['PATH']}")):
            with self.subTest(executable=executable, search=search):
                record = self.assert_success(self.synth(f"DC_SHELL={executable}",
                    "DC_ARGS=-no_init -64bit", environment=dict(PATH=search)))
                statuses = list((self.build / "hierarchical").glob("*/status.json"))
                self.assertEqual(len(statuses), 7)
                commands = [record["request"]["command"]]
                commands.extend(json.loads(path.read_text())["command"] for path in statuses)
                for command in commands:
                    launcher = Path(command[0])
                    self.assertTrue(launcher.is_absolute())
                    self.assertEqual(launcher.name, "dc_shell")
                    self.assertTrue(launcher.is_symlink())
                    self.assertEqual(command[1:3], ["-no_init", "-64bit"])

    def test_worker_constraints_and_top_constraints_are_distinct(self):
        top = self.directory / "top.sdc"
        top.write_text("puts {TOP CONSTRAINTS ONLY}\n")
        block = self.directory / "block.sdc"
        block.write_text('puts "BLOCK CONSTRAINTS $BLOCK_REFERENCE $CLOCK_PERIOD"\n')
        result = self.synth(f"SYNTH_CONSTRAINTS={top}", f"SYNTH_BLOCK_CONSTRAINTS={block}")
        record = self.assert_success(result)
        self.assertEqual(result.stdout.count("TOP CONSTRAINTS ONLY"), 1)
        self.assertEqual(result.stdout.count("BLOCK CONSTRAINTS "), 5)
        self.assertIn("10", result.stdout)
        self.assertIn(str(block), record["request"]["input_sha256"])
        events = self.events.read_text().splitlines()
        self.assertEqual(sum(" block reset_design" in line for line in events), 5)
        self.assertEqual(sum(" assemble reset_design" in line for line in events), 0)

    def test_missing_target_libraries_stop_before_rtl_analysis(self):
        self.library.unlink()
        result = self.synth()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Target library not readable: test.db", result.stderr)
        self.assertIn("search_path", result.stdout)
        self.assertIn(str(self.tech), result.stdout)
        events = self.events.read_text() if self.events.exists() else ""
        self.assertNotIn(" analyze ", events)
        self.assertNotIn(" compile_ultra ", events)
        self.assertFalse((self.build / "hierarchical/plan/plan.json").exists())
        self.assertFalse((self.build / "hierarchical/synthesis.json").exists())

    def test_unloadable_target_libraries_stop_before_rtl_analysis(self):
        result = self.synth(environment=dict(TEST_FAIL="plan:read_db"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DC could not load target library", result.stderr)
        self.assertIn(str(self.library), result.stderr)
        events = self.events.read_text()
        self.assertIn(" read_db ", events)
        self.assertNotIn(" analyze ", events)
        self.assertNotIn(" compile_ultra ", events)

    def test_library_only_db_is_valid_with_zero_designs_and_an_empty_return(self):
        result = self.synth()
        self.assert_success(result)
        self.assertEqual(result.stdout.count("Loaded 0 designs."), 7)
        self.assertEqual(result.stdout.count("TARGET LIBRARY LOADED:"), 7)
        self.assertIn("internal_corner", result.stdout)
        self.assertIn(" get_libs ", self.events.read_text())

    def test_already_loaded_library_does_not_require_new_objects_or_designs(self):
        result = self.synth(environment=dict(TEST_PRELOAD_LIBRARY=str(self.library)))
        self.assert_success(result)
        self.assertEqual(result.stdout.count("Warning: Overwriting design file"), 7)
        self.assertEqual(result.stdout.count("Loaded 0 designs."), 7)

    def test_another_loaded_library_cannot_hide_a_failed_target_db(self):
        invalid = self.directory / "invalid.db"
        invalid.write_text("Invalid synthetic DB\n")
        with self.tech.open("a") as stream:
            stream.write("lappend target_library invalid.db\n")
        result = self.synth(environment=dict(TEST_FAIL_DB=str(invalid)))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DC could not load target library", result.stderr)
        self.assertIn(str(invalid), result.stderr)
        self.assertIn("TARGET LIBRARY LOADED:", result.stdout)
        self.assertNotIn(" analyze ", self.events.read_text())

    def test_native_db_errors_cannot_be_hidden_by_a_loaded_library(self):
        result = self.synth(environment=dict(TEST_NATIVE_DB_ERROR="1"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DC could not load target library", result.stderr)
        self.assertNotIn(" analyze ", self.events.read_text())

    def test_relative_setup_paths_use_the_common_build_directory_in_every_stage(self):
        libraries = self.build / "site libraries"
        libraries.mkdir(parents=True)
        library = libraries / "test.db"
        library.write_text(self.library.read_text())
        self.library.unlink()
        self.tech.write_text("set target_library {test.db}\nset link_library {* test.db}\n"
                             "set search_path {{site libraries}}\n")
        dc = self.directory / "dc_setup.tcl"
        dc.write_text("source ./site_extension.tcl\n")
        (self.build / "site_extension.tcl").write_text("puts {COMMON SITE SETUP}\n")
        result = self.synth(f"DC_SETUP_TCL={dc}")
        self.assert_success(result)
        self.assertEqual(result.stdout.count("COMMON SITE SETUP"), 7)
        events = self.events.read_text().splitlines()
        reads = [line for line in events if " read_db " in line]
        self.assertEqual(len(reads), 7)
        self.assertTrue(all(str(library) in line for line in reads))
        self.assertIn("plan", reads[0])
        self.assertIn("assemble", reads[-1])
        self.assertEqual(result.stdout.count(f"target_library = {{{library}}}"), 7)
        self.assertEqual(result.stdout.count(f"link_library = * {{{library}}}"), 7)

    def test_site_template_can_use_the_legacy_project_variables(self):
        self.tech.write_text(
            'puts "SITE PROJECT $PROJECT_HOME $PROJECT_HOME_SYN $DESIGN_NAME $TOP_MODULE"\n'
            'set TARGET_LIBRARY_FILES {test.db}\n'
            f'set ADDITIONAL_SEARCH_PATH [list {hierarchical.tcl_value(str(self.directory))}]\n')
        dc = self.directory / "dc_setup.tcl"
        dc.write_text('set search_path "$PROJECT_HOME_SYN"\n'
            'set search_path [concat $search_path $ADDITIONAL_SEARCH_PATH]\n'
            'set target_library $TARGET_LIBRARY_FILES\n'
            'set link_library [concat [list *] $target_library]\n'
            'puts "SITE RTL $RTL_FILES"\n')
        result = self.synth(f"DC_SETUP_TCL={dc}")
        self.assert_success(result)
        self.assertEqual(result.stdout.count(f"SITE PROJECT {ROOT} {self.build} cluster cluster"), 7)
        self.assertEqual(result.stdout.count(f"SITE RTL {{{self.rtl}}}"), 7)

    def test_default_synchronous_and_virtual_clock_budgets(self):
        result = self.synth(environment=dict(TEST_CLOCKLESS="1"))
        record = self.assert_success(result)
        plan = {p["reference"]: p for p in record["plan"]["partitions"]}
        self.assertEqual(plan["bct_WIDTH128_ID0"]["clock_ports"], ["i_cfg_clk", "i_clk"])
        self.assertEqual(plan["clock_gate"]["clock_ports"], [])
        events = self.events.read_text()
        self.assertIn("create_clock -name BLOCK_CLK -period 10 {i_cfg_clk i_clk}", events)
        self.assertIn("create_clock -name BLOCK_CLK -period 10\n", events)

    def test_failure_in_a_partition_stops_before_integration_and_handoff(self):
        result = self.synth(environment=dict(TEST_FAIL="block:compile"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("block 1/5", result.stderr)
        self.assertIn("Bottom-up compile_ultra failed", result.stderr)
        self.assertNotIn(" assemble compile_ultra", self.events.read_text())
        self.assertFalse((self.build / "netlist/cluster_syn.v").exists())
        self.assertFalse((self.build / "hierarchical/synthesis.json").exists())
        statuses = list((self.build / "hierarchical").glob("*/status.json"))
        self.assertEqual(len(statuses), 2)

    def test_failed_checks_unmapped_logic_and_missing_outputs_cannot_pass(self):
        for environment in (dict(TEST_FAIL="plan:link"), dict(TEST_FAIL="block:check"),
                            dict(TEST_UNMAPPED="block"), dict(TEST_FAIL="assemble:compile"),
                            dict(TEST_UNMAPPED="assemble"), dict(TEST_DROP="*/netlist/*.sdf"),
                            dict(TEST_DROP="*/db/mapped.ddc")):
            with self.subTest(environment=environment):
                result = self.synth(environment=environment)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertFalse((self.build / "hierarchical/synthesis.json").exists())
                self.assertFalse((self.build / "netlist/cluster_syn.v").exists())

    def test_changed_partition_interfaces_and_instances_are_rejected(self):
        for variable, diagnostic in (("TEST_CHANGE_INTERFACE", "interface changed"),
                                     ("TEST_CHANGE_INSTANCE", "instance changed or missing")):
            with self.subTest(variable=variable):
                result = self.synth(environment={variable: "1"})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(diagnostic, result.stderr)
                self.assertFalse((self.build / "hierarchical/synthesis.json").exists())

    def test_new_invocation_rebuilds_without_accepting_stale_partitions(self):
        self.assert_success(self.synth())
        result = self.synth(environment=dict(TEST_FAIL="block:compile"))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.build / "netlist/cluster_syn.v").exists())
        self.assertFalse((self.build / "hierarchical/synthesis.json").exists())

    def test_top_down_mode_keeps_the_original_two_pass_flow(self):
        result = self.synth("SYNTH_MODE=top-down")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        events = self.events.read_text().splitlines()
        compiles = [line for line in events if " compile_ultra " in line]
        self.assertEqual(len(compiles), 2)
        self.assertTrue(all("-retime" in line for line in compiles))
        self.assertFalse((self.build / "hierarchical").exists())
        self.assertTrue((self.build / "netlist/cluster_syn.v").is_file())

    def test_changed_inputs_invalidate_an_otherwise_successful_handoff(self):
        for variable in ("TEST_MUTATE_SOURCE", "TEST_MUTATE_MAPPED"):
            with self.subTest(variable=variable):
                result = self.synth(environment={variable: "1"})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("input changed during compilation", result.stderr)
                self.assertFalse((self.build / "hierarchical/synthesis.json").exists())
                self.assertFalse((self.build / "netlist/cluster_syn.v").exists())

    @unittest.skipUnless(Path("/proc/self/stat").is_file(), "Linux process groups required")
    def test_outer_runner_timeout_terminates_the_active_dc_partition(self):
        pidfile = self.directory / "active.pid"
        with redirect_stdout(io.StringIO()), self.assertRaises(subprocess.TimeoutExpired):
            run_logged(self.command(), self.directory / "outer.log", stage="bottom-up test",
                cwd=ROOT, timeout=2, stream=False, interval=0.2,
                env=os.environ | dict(TEST_DC_EVENTS=str(self.events), TEST_SLEEP_PID=str(pidfile)))
        self.assertTrue(pidfile.exists(), "The timeout must cover an active DC worker")
        stat = Path(f"/proc/{int(pidfile.read_text())}/stat")
        if stat.exists():
            self.assertEqual(stat.read_text().split()[2], "Z", "A DC worker escaped cleanup")
        self.assertFalse((self.build / "hierarchical/synthesis.json").exists())

    def test_flat_top_still_maps_and_exports(self):
        record = self.assert_success(self.synth(environment=dict(TEST_FLAT="1")))
        self.assertEqual(record["plan"]["partitions"], [])
        self.assertEqual(record["mapped_sha256"], {})

    def test_unsupported_compile_options_fail_before_mapping(self):
        result = self.synth("SYNTH_COMPILE_ARGS=-retime")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unsupported bottom-up compile option: -retime", result.stderr)
        self.assertNotIn(" compile_ultra ", self.events.read_text())

    def test_invalid_mode_does_not_delete_existing_outputs(self):
        path = self.build / "netlist/cluster_syn.v"
        path.parent.mkdir(parents=True)
        path.write_text("Previous valid netlist")
        result = self.synth("SYNTH_MODE=typo")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SYNTH_MODE must be", result.stderr)
        self.assertEqual(path.read_text(), "Previous valid netlist")

    def test_tcl_values_are_data_even_with_metacharacters(self):
        value = 'spaces $env(HOME) [error boom] {braces} "quotes" \\ path\nnext'
        script = (f"set value {hierarchical.tcl_value(value)}\n"
                  "puts -nonewline $value\n")
        result = subprocess.run(["tclsh"], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, value)

    def test_planner_json_round_trips_special_names(self):
        value = 'a "quoted" name\\with\nnewline\t$[brackets]'
        functions = Path(hierarchical.HERE / "hierarchical.tcl").read_text().split(
            "\nif {[catch {", 1)[0]
        result = subprocess.run(["tclsh"], input=functions +
            f"\nputs [mosaic_json_string {hierarchical.tcl_value(value)}]\n",
            text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), value)

    def test_corrupted_partition_plan_cannot_select_other_files(self):
        record = self.assert_success(self.synth())
        plan = record["plan"]
        directory = self.build / "hierarchical/plan"
        for mutation in (lambda p: p["partitions"].append(p["partitions"][0]),
                         lambda p: p["partitions"][0].update(id="../escape"),
                         lambda p: p["partitions"][0].update(input_ddc="/elsewhere/input.ddc"),
                         lambda p: p["partitions"][1].update(instances=p["partitions"][0]["instances"]),
                         lambda p: p.update(sources=["/elsewhere/source.sv"])):
            changed = deepcopy(plan)
            mutation(changed)
            with self.assertRaises(ValueError):
                hierarchical.validate_plan(changed, directory, [self.rtl])


if __name__ == "__main__":
    unittest.main()
