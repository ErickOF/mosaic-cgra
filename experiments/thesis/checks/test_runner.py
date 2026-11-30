"""Exercise startup diagnostics and simulator configuration without VCS licenses."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run as runner
from cases import ROOT

VCS_COMPILER_MISSING = (
    "Error-[VCS_COM_UNE] Cannot find VCS compiler\n"
    "VCS compiler not found. Environment variable VCS_HOME "
    "(/site/vcs/U-2023.03-SP2/linux) is selecting a directory in which there isn't a compiler "
    "'/site/vcs/U-2023.03-SP2/linux/bin/vcs1' for a machine of this type 'linux'.\n"
)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)

    def arguments(self):
        return argparse.Namespace(experiment=["E0"], variant=["H"], case=["copy_8"],
            sim="vcs", sim_bin_dir=self.path / "missing-bin", make="make",
            compile_args="-debug_access+all", sim_args="+test_arg=1")

    def test_missing_vcs_prints_blocker_and_retains_reason(self):
        directory = self.path / "empty-bin"
        directory.mkdir()
        output = self.path / "results"
        command = [sys.executable, str(ROOT / "experiments/thesis/run.py"), "run",
            "--sim", "vcs", "--sim-bin-dir", str(directory), "--experiment", "E0",
            "--variant", "H", "--case", "copy_8", "--output", str(output)]
        result = subprocess.run(command, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("BLOCKED E0/H: Simulator executable(s) missing: vcs", result.stderr)
        self.assertIn("VCS_BIN_DIR", result.stderr)
        self.assertIn("VCS_HOME", result.stderr)
        self.assertNotIn("SIM=icarus", result.stderr)
        self.assertIn("Reports:", result.stdout)
        self.assertNotIn("Running E0/H", result.stdout)
        reports = list(output.glob("runs/E0/*/summary.json"))
        self.assertEqual(len(reports), 2)
        for path in reports:
            row = json.loads(path.read_text())
            self.assertEqual(row["status"]["rtl"], "BLOCKED")
            self.assertIn("missing: vcs", row["reason"])

    def test_version_query_uses_executable_outside_path(self):
        directory = self.path / "vendor bin"
        directory.mkdir()
        vcs = directory / "vcs"
        vcs.write_text(f"#!{sys.executable}\nimport sys\n"
                       "assert sys.argv[1:] == ['-full64', '-ID']\n"
                       "print('VCS version fixture\\nCompiler version = VCS-MX V-2023.12-SP1')\n")
        vcs.chmod(0o755)
        args = self.arguments()
        args.sim_bin_dir = directory
        args.tool_timeout = 180
        with patch.object(runner.subprocess, "run", wraps=subprocess.run) as query:
            info = runner.simulator_info(args)
        self.assertEqual(query.call_args.kwargs["timeout"], 180)
        self.assertEqual(query.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(info["executable"], str(vcs))
        self.assertEqual(info["command"], [str(vcs), "-full64", "-ID"])
        self.assertEqual(info["returncode"], 0)
        self.assertIn("VCS version fixture", info["version"])
        self.assertEqual(info["version_id"], "V-2023.12-SP1")

    def test_vcs_release_parser_accepts_product_banners_and_rejects_diagnostics(self):
        for text, expected in (
            ("Compiler version = VCS-MX U-2022.12-SP5\n", "U-2022.12-SP5"),
            ("VCS version = VCS-MX V-2023.12\n", "V-2023.12"),
            ("VCS compiler version: W-2024.09-1\n", "W-2024.09-1"),
            ("Chronologic VCS (TM)\nVersion V-2023.12-SP1_Full64\n", "V-2023.12-SP1_Full64"),
            ("VCS-MX I-2014.03-2\n", "I-2014.03-2"),
            ("", None), ("VCS license checkout failed", None),
            ("VCS_HOME=/site/vcs/U-2022.12-SP5", None),
            (VCS_COMPILER_MISSING, None),
            ("Version U-2022.12\nCompiler version = GCC 12.3", None),
        ):
            with self.subTest(text=text):
                self.assertEqual(runner.vcs_version(text), expected)

    def test_version_probe_selects_64_bit_compiler_when_32_bit_is_unavailable(self):
        directory = self.path / "64-bit-install/bin"
        directory.mkdir(parents=True)
        vcs = directory / "vcs"
        vcs.write_text(f"#!{sys.executable}\nimport sys\n"
            "if '-full64' not in sys.argv:\n"
            f"    print({VCS_COMPILER_MISSING!r})\n    sys.exit(1)\n"
            "print('Compiler version = VCS-MX U-2023.03-SP2')\n")
        vcs.chmod(0o755)
        failed = subprocess.run([str(vcs), "-ID"], capture_output=True, text=True, timeout=5)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("VCS_COM_UNE", failed.stdout)
        args = self.arguments()
        args.sim_bin_dir = directory
        info = runner.simulator_info(args)
        self.assertEqual(info["returncode"], 0)
        self.assertEqual(info["version_id"], "U-2023.03-SP2")

    def test_vcs_banner_and_diagnostic_survive_nonzero_query_exit(self):
        directory = self.path / "vendor-bin"
        directory.mkdir()
        vcs = directory / "vcs"
        vcs.write_text(f"#!{sys.executable}\nimport sys\n"
            "assert sys.argv[1:] == ['-full64', '-ID']\n"
            "print('Compiler version = VCS-MX U-2022.12-SP5')\n"
            "print('No input files: fixture', file=sys.stderr)\nsys.exit(1)\n")
        vcs.chmod(0o755)
        args = self.arguments()
        args.sim_bin_dir = directory
        info = runner.simulator_info(args)
        self.assertEqual(info["returncode"], 1)
        self.assertEqual(info["version_id"], "U-2022.12-SP5")
        self.assertIn("No input files: fixture", info["stderr"])

    def test_timeout_reports_blocker_and_preserves_simulation_options(self):
        args = self.arguments()
        stdout, stderr = io.StringIO(), io.StringIO()
        timeout = subprocess.TimeoutExpired(["/site/vcs/bin/vcs", "-ID"], 30)
        with patch.object(runner, "simulator_info", side_effect=timeout), \
                patch.object(runner, "run_simulation") as simulation, \
                redirect_stdout(stdout), redirect_stderr(stderr):
            result = runner.run(args, self.path / "timeout")
        self.assertEqual(result, 1)
        simulation.assert_not_called()
        self.assertIn("BLOCKED E0/H:", stderr.getvalue())
        self.assertIn("timed out after 30 seconds", stderr.getvalue())
        self.assertEqual(args.sim_bin_dir, self.path / "missing-bin")
        self.assertEqual(args.compile_args, "-debug_access+all")
        self.assertEqual(args.sim_args, "+test_arg=1")

    def test_cli_directory_defaults_and_explicit_precedence(self):
        for sim, variable in (("vcs", "VCS_BIN_DIR"), ("icarus", "ICARUS_BIN_DIR")):
            for explicit in (False, True):
                with self.subTest(sim=sim, explicit=explicit):
                    argv = ["run.py", "run", "--sim", sim]
                    if explicit:
                        argv += ["--sim-bin-dir", str(self.path / "override")]
                    with patch.dict(os.environ, {variable: str(self.path / "environment")}), \
                            patch.object(sys, "argv", argv), \
                            patch.object(runner, "run", return_value=0) as execute:
                        self.assertEqual(runner.main(), 0)
                    args = execute.call_args.args[0]
                    expected = self.path / ("override" if explicit else "environment")
                    self.assertEqual(args.sim_bin_dir, expected.resolve())

    def test_default_cli_uses_vcs_home_without_path_configuration(self):
        home = self.path / "vcs-install"
        with patch.dict(os.environ, {"VCS_HOME": str(home), "VCS_BIN_DIR": ""}), \
                patch.object(sys, "argv", ["run.py", "run"]), \
                patch.object(runner, "run", return_value=0) as execute:
            self.assertEqual(runner.main(), 0)
        args = execute.call_args.args[0]
        self.assertEqual(args.sim, "vcs")
        self.assertEqual(args.sim_bin_dir, home / "bin")

    def test_shared_regressions_resolve_home_and_preserve_overrides(self):
        from mosaic_uvm.regression import parse_args, simulator_bin_dir
        home, override = self.path / "vcs-install", self.path / "override"
        variables = {"VCS_HOME": str(home), "VCS_BIN_DIR": "", "ICARUS_BIN_DIR": ""}
        with patch.dict(os.environ, variables):
            self.assertEqual(simulator_bin_dir("vcs"), home / "bin")
            self.assertEqual(simulator_bin_dir("vcs", override), override)
            self.assertIsNone(simulator_bin_dir("icarus"))
            with patch.object(sys, "argv", ["counter", "--build-dir", str(self.path)]):
                args = parse_args("counter", "Regression configuration check")
            self.assertEqual(args.sim, "vcs")
            self.assertEqual(args.sim_bin_dir, home / "bin")
            with patch.dict(os.environ, {"VCS_BIN_DIR": str(override)}):
                self.assertEqual(simulator_bin_dir("vcs"), override)
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(simulator_bin_dir("vcs"))

    def test_default_vcs_home_reaches_version_query_and_compilation(self):
        home = self.path / "vcs-install"
        directory = home / "bin"
        directory.mkdir(parents=True)
        capture = self.path / "compiler-arguments.json"
        vcs = directory / "vcs"
        # Stop deliberately at compilation: this exercises the real Make/cocotb
        # invocation while keeping the check independent of a VCS license.
        vcs.write_text(f"#!{sys.executable}\nimport json, os, sys\nfrom pathlib import Path\n"
            "if sys.argv[1:] == ['-full64', '-ID']:\n"
            "    print('VCS version fixture\\nCompiler version = VCS-MX V-2023.12-SP1')\n"
            "else:\n    Path(os.environ['THESIS_TEST_COMPILER_ARGS']).write_text("
            "json.dumps(sys.argv[1:]))\n    sys.exit(1)\n")
        vcs.chmod(0o755)
        environment = os.environ | {"VCS_HOME": str(home),
                                   "THESIS_TEST_COMPILER_ARGS": str(capture)}
        environment.pop("VCS_BIN_DIR", None)
        environment.pop("SIM", None)
        output = self.path / "home-results"
        result = subprocess.run([sys.executable, str(ROOT / "experiments/thesis/run.py"),
            "run", "--experiment", "E0", "--variant", "H", "--case", "copy_8",
            "--output", str(output)], env=environment, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Running E0/H: 2 PyUVM cases", result.stdout)
        self.assertNotIn("Simulator executable(s) missing", result.stderr)
        self.assertTrue(capture.is_file(), result.stdout + result.stderr)
        arguments = json.loads(capture.read_text())
        self.assertEqual(arguments[arguments.index("-top") + 1], "cluster")
        tool = json.loads(next(output.glob("simulation/E0/H/*/tool.json")).read_text())
        self.assertEqual(tool["executable"], str(vcs))
        self.assertIn("VCS version fixture", tool["version"])

    def test_make_forwards_simulator_paths_and_flags(self):
        capture = self.path / "arguments.json"
        python = self.path / "capture-python"
        python.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
            "from pathlib import Path\n"
            "Path(os.environ['THESIS_TEST_ARGUMENTS']).write_text(json.dumps(sys.argv[1:]))\n")
        python.chmod(0o755)
        environment = os.environ | {"THESIS_TEST_ARGUMENTS": str(capture)}
        for variable in ("SIM", "VCS_HOME", "VCS_BIN_DIR", "ICARUS_BIN_DIR"):
            environment.pop(variable, None)
        home, explicit = self.path / "vendor install", self.path / "override bin"
        settings = (
            ("vcs", [f"VCS_HOME={home}"], home / "bin"),
            ("vcs", [f"VCS_HOME={home}", f"VCS_BIN_DIR={explicit}"], explicit),
            ("vcs", [f"VCS_HOME={home}/"], home / "bin"),
            ("vcs", ["SIM=vcs", f"VCS_BIN_DIR={explicit}"], explicit),
            ("icarus", ["SIM=icarus", f"VCS_HOME={home}", f"ICARUS_BIN_DIR={explicit}"], explicit))
        for sim, options, directory in settings:
            with self.subTest(sim=sim, options=options):
                result = subprocess.run(["make", "--no-print-directory", "-C", str(ROOT),
                    "thesis-run", *options,
                    f"PYTHON_BIN={python}", f"THESIS_BUILD={self.path / 'output'}",
                    "COMPILE_ARGS=-debug_access+all -full64", "SIM_ARGS=+seed=7 -ucli"],
                    env=environment, text=True, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                arguments = json.loads(capture.read_text())
                actual = Path(arguments[arguments.index("--sim-bin-dir") + 1]).resolve()
                self.assertEqual(actual, directory.resolve())
                self.assertEqual(arguments[arguments.index("--sim") + 1], sim)
                self.assertIn("--compile-args=-debug_access+all -full64", arguments)
                self.assertIn("--sim-args=+seed=7 -ucli", arguments)
                self.assertIn("--make", arguments)


if __name__ == "__main__":
    unittest.main()
