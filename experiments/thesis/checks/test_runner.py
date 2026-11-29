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
        self.assertIn("SIM=icarus", result.stderr)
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
                       "assert sys.argv[1:] == ['-ID']\nprint('VCS version fixture')\n")
        vcs.chmod(0o755)
        args = self.arguments()
        args.sim_bin_dir = directory
        info = runner.simulator_info(args)
        self.assertEqual(info["executable"], str(vcs))
        self.assertEqual(info["command"], [str(vcs), "-ID"])
        self.assertEqual(info["returncode"], 0)
        self.assertIn("VCS version fixture", info["version"])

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

    def test_make_forwards_simulator_paths_and_flags(self):
        capture = self.path / "arguments.json"
        python = self.path / "capture-python"
        python.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
            "from pathlib import Path\n"
            "Path(os.environ['THESIS_TEST_ARGUMENTS']).write_text(json.dumps(sys.argv[1:]))\n")
        python.chmod(0o755)
        environment = os.environ | {"THESIS_TEST_ARGUMENTS": str(capture)}
        for sim, variable in (("vcs", "VCS_BIN_DIR"), ("icarus", "ICARUS_BIN_DIR")):
            with self.subTest(sim=sim):
                directory = self.path / f"{sim} bin"
                result = subprocess.run(["make", "--no-print-directory", "-C", str(ROOT),
                    "thesis-run", f"SIM={sim}", f"{variable}={directory}",
                    f"PYTHON_BIN={python}", f"THESIS_BUILD={self.path / 'output'}",
                    "COMPILE_ARGS=-debug_access+all -full64", "SIM_ARGS=+seed=7 -ucli"],
                    env=environment, text=True, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                arguments = json.loads(capture.read_text())
                self.assertEqual(arguments[arguments.index("--sim-bin-dir") + 1], str(directory))
                self.assertEqual(arguments[arguments.index("--sim") + 1], sim)
                self.assertIn("--compile-args=-debug_access+all -full64", arguments)
                self.assertIn("--sim-args=+seed=7 -ucli", arguments)
                self.assertIn("--make", arguments)


if __name__ == "__main__":
    unittest.main()
