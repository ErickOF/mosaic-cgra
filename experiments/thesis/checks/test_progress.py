"""Observe real subprocess progress before exit without any licensed tools."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power
from mosaic_uvm.process import run_logged


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.log = self.path / "stage.log"
        self.status = self.path / "stage.log.status.json"

    def test_live_output_and_heartbeat_are_visible_before_child_exits(self):
        release = self.path / "release"
        child = self.path / "child.py"
        # Split a UTF-8 character across writes, leave a partial line, and wait
        # for the observer. A buffered communicate() implementation cannot pass.
        child.write_text("import os, sys, time\nfrom pathlib import Path\n"
            "assert sys.argv[1] == 'argument with spaces $HOME'\n"
            "assert os.environ['PROGRESS_FIXTURE'] == 'literal $HOME'\n"
            "assert sys.stdin.read() == ''\n"
            "os.write(1, b'\\xce')\ntime.sleep(0.03)\n"
            "os.write(1, b'\\xbb ready\\n')\nos.write(2, b'partial stderr')\n"
            f"while not Path({str(release)!r}).exists(): time.sleep(0.01)\n"
            "sys.exit(7)\n")
        command = [sys.executable, str(child), "argument with spaces $HOME"]
        stdout = io.StringIO()
        with redirect_stdout(stdout), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(run_logged, command, self.log, stage="case 1/2 | synthesis",
                interval=0.05, cwd=self.path,
                env=os.environ | dict(PROGRESS_FIXTURE="literal $HOME"), capture_output=True)
            try:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if (self.status.exists() and
                            json.loads(self.status.read_text())["elapsed_s"] >= 0.1 and
                            "partial stderr" in stdout.getvalue()):
                        break
                    time.sleep(0.01)
                self.assertFalse(future.done(), "The observer must run before child completion")
                self.assertIn("λ ready\npartial stderr", self.log.read_text())
                self.assertIn("[RUNNING] case 1/2 | synthesis", stdout.getvalue())
                running = json.loads(self.status.read_text())
                self.assertEqual(running["state"], "RUNNING")
                self.assertGreater(running["pid"], 0)
                self.assertIsNone(running["returncode"])
            finally:
                release.touch()
            result = future.result(timeout=5)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout, "λ ready\npartial stderr")
        self.assertEqual(self.log.read_bytes(), "λ ready\npartial stderr".encode())
        record = json.loads(self.status.read_text())
        self.assertEqual((record["state"], record["returncode"]), ("EXITED", 7))
        self.assertEqual(record["last_output"], "partial stderr")
        self.assertIn("started_at", record)
        self.assertIn("updated_at", record)
        self.assertIn("exit=7", stdout.getvalue())
        command_record = json.loads(self.log.with_name("stage.log.command.json").read_text())
        self.assertEqual(command_record, dict(command=command, cwd=str(self.path)))

    def test_quiet_tools_keeps_output_on_disk_and_prints_heartbeats(self):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            result = run_logged([sys.executable, "-c",
                "import time; print('native diagnostic', flush=True); time.sleep(0.25)"],
                self.log, stage="PrimeTime", interval=0.05, stream=False)
        self.assertEqual(result.returncode, 0)
        self.assertIsNone(result.stdout)
        self.assertNotIn("native diagnostic", stdout.getvalue())
        self.assertIn("[RUNNING] PrimeTime", stdout.getvalue())
        self.assertIn(f"log={self.log}", stdout.getvalue())
        self.assertEqual(self.log.read_text(), "native diagnostic\n")

    def test_timeout_retains_output_and_records_failure_state(self):
        with redirect_stdout(io.StringIO()), self.assertRaises(subprocess.TimeoutExpired) as error:
            run_logged([sys.executable, "-c",
                "import time; print('before timeout', flush=True); time.sleep(300)"],
                self.log, stage="VCS version", timeout=0.4, interval=0.1, capture_output=True)
        self.assertIn("before timeout", error.exception.output)
        self.assertIn("before timeout", self.log.read_text())
        record = json.loads(self.status.read_text())
        self.assertEqual(record["state"], "TIMED_OUT")
        self.assertIsNotNone(record["returncode"])

    def test_failed_launch_records_status(self):
        with redirect_stdout(io.StringIO()), self.assertRaises(FileNotFoundError):
            run_logged([str(self.path / "missing")], self.log, stage="synthesis")
        record = json.loads(self.status.read_text())
        self.assertEqual(record["state"], "FAILED")
        self.assertIsNone(record["pid"])

    def test_invalid_intervals_fail_before_launch(self):
        for value in (0, -1, float("inf"), float("nan")):
            with self.subTest(value=value), patch("subprocess.Popen") as launch:
                with self.assertRaisesRegex(ValueError, "Progress interval"):
                    run_logged(["unused"], self.log, stage="unused", interval=value)
                launch.assert_not_called()

    def test_power_make_reports_real_exit_with_case_context(self):
        launcher = self.path / "make-fixture"
        launcher.write_text(f"#!{sys.executable}\nimport os, sys\n"
            "assert 'SITE=value with spaces' in sys.argv\n"
            "assert os.environ['PROGRESS_FIXTURE'] == 'value'\n"
            "print('fixture tool failed', flush=True)\nsys.exit(3)\n")
        launcher.chmod(0o755)
        args = argparse.Namespace(make=str(launcher), progress_interval=0.1,
                                  progress_context="case 2/3 E3/M/axpy_8/fixture", quiet_tools=False)
        with redirect_stdout(io.StringIO()) as stdout:
            with self.assertRaisesRegex(RuntimeError, "synth failed.*exit 3"):
                power.make(args, "synth", dict(SITE="value with spaces"), self.log,
                           environment=dict(PROGRESS_FIXTURE="value"))
        self.assertIn("case 2/3 E3/M/axpy_8/fixture | Design Compiler synthesis", stdout.getvalue())
        self.assertIn("fixture tool failed", stdout.getvalue())
        self.assertEqual(json.loads(self.status.read_text())["returncode"], 3)

    def test_vcs_probe_uses_live_runner_and_retains_version_identity(self):
        vcs = self.path / "vcs"
        vcs.write_text(f"#!{sys.executable}\nimport sys\n"
            "assert sys.argv[1:] == ['-full64', '-ID']\n"
            "print('Compiler version = VCS U-2023.03-SP2', flush=True)\n")
        vcs.chmod(0o755)
        args = argparse.Namespace(sim="vcs", sim_bin_dir=self.path, tool_timeout=2)
        with redirect_stdout(io.StringIO()):
            info = power.simulator_info(args,
                process_runner=power.progress(args, "VCS version", log=self.log))
        self.assertEqual(info["version_id"], "U-2023.03-SP2")
        self.assertEqual(info["returncode"], 0)
        self.assertIn("VCS U-2023.03-SP2", info["stdout"])
        self.assertEqual(json.loads(self.status.read_text())["state"], "EXITED")

    def test_cli_rejects_invalid_interval_before_campaign_or_tools(self):
        output = self.path / "uncreated"
        result = subprocess.run([sys.executable, str(power.ROOT / "experiments/thesis/power.py"),
            "--progress-interval=0", "--quiet-tools", "--output", str(output)],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("progress interval must be finite and positive", result.stderr)
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
