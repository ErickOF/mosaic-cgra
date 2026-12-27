"""Unit tests for the open PPA flow helpers; they need no EDA tools."""

import json
import tempfile
import unittest
from pathlib import Path

import ppa

POWER_REPORT = """\
Group                    Internal    Switching      Leakage        Total
                            Power        Power        Power        Power (Watts)
------------------------------------------------------------------------
Sequential           2.176712e-03 1.082283e-04 1.688503e-06 2.286629e-03  67.2%
Combinational        5.875797e-04 5.249238e-04 3.853023e-06 1.116356e-03  32.8%
Clock                0.000000e+00 0.000000e+00 0.000000e+00 0.000000e+00   0.0%
------------------------------------------------------------------------
Total                2.764292e-03 6.331484e-04 5.540892e-06 3.402981e-03 100.0%
"""

SUMMARY = """\
reg2reg_ws -0.5000
in2reg_ws none
reg2out_ws 1.2500
in2out_ws 2.0000
setup_ws -0.5000
setup_tns -3.2500
hold_ws 0.0100
hold_tns 0.0000
max_slew_violations 0
max_cap_violations 2
design_area 123.4
utilization 50.0
activity vectorless 0.1
placed 0
"""

PATH_REPORT = """\
Startpoint: u_a/q_reg (rising edge-triggered flip-flop clocked by CLK)
Endpoint: u_b/d_reg (rising edge-triggered flip-flop clocked by CLK)
Path Group: CLK
                                        3.1000   data arrival time
                                       -0.2000   slack (VIOLATED)

Startpoint: i_rstb (input port clocked by CLK)
Endpoint: u_c/q_reg (recovery check against rising-edge clock CLK)
Path Group: asynchronous
                                        1.0000   data arrival time
                                        2.5000   slack (MET)
"""


class ParameterTests(unittest.TestCase):
    def test_comma_and_repeat(self):
        self.assertEqual(ppa.parse_parameters(["A=1,B=2", "C=3"]), {"A": "1", "B": "2", "C": "3"})

    def test_rejects_missing_value(self):
        with self.assertRaises(ppa.FlowError):
            ppa.parse_parameters(["A"])

    def test_rejects_bad_name(self):
        with self.assertRaises(ppa.FlowError):
            ppa.parse_parameters(["1A=2"])


class ElaborationRewriteTests(unittest.TestCase):
    def test_sites_from_slang_log(self):
        log = ("home/user/r/tile_shell.sv:2330: ERROR: " + ppa.GENERATE_FUNCTION_ERROR + "\n"
               "home/user/r/bct.sv:12: ERROR: something else\n")
        self.assertEqual(ppa.generate_function_sites(log), [("home/user/r/tile_shell.sv", 2330)])

    def test_neutralize_localparam(self):
        line = "        localparam logic [31:0] CAPABILITY = capability_fingerprint();\n"
        new, name = ppa.neutralize_line(line)
        self.assertEqual(name, "CAPABILITY")
        self.assertIn("= 32'h0;", new)
        self.assertTrue(new.startswith("        localparam"))

    def test_neutralize_refuses_other_code(self):
        with self.assertRaises(ppa.FlowError):
            ppa.neutralize_line("assign x = f();\n")


class ReportParsingTests(unittest.TestCase):
    def test_power(self):
        power = ppa.parse_power(POWER_REPORT)
        self.assertAlmostEqual(power["total"]["total_w"], 3.402981e-03)
        self.assertAlmostEqual(power["sequential"]["leakage_w"], 1.688503e-06)

    def test_characterization(self):
        with tempfile.TemporaryDirectory() as directory:
            reports = Path(directory)
            (reports / "summary.txt").write_text(SUMMARY)
            (reports / "power.rpt").write_text(POWER_REPORT)
            (reports / "setup_paths.rpt").write_text(PATH_REPORT)
            metrics = ppa.parse_characterization(reports, 4.0)
        self.assertEqual(metrics["setup_wns_ns"], -0.5)
        self.assertEqual(metrics["fmax_mhz"], round(1000 / 4.5, 1))
        self.assertIsNone(metrics["path_class_slack_ns"]["in2reg"])
        self.assertEqual(metrics["max_cap_violations"], 2)
        self.assertEqual(metrics["critical_path"]["endpoint"], "u_b/d_reg")
        self.assertEqual(metrics["critical_path"]["path_group"], "CLK")
        self.assertAlmostEqual(metrics["energy_per_cycle_pj"], 3.402981e-03 * 4.0e3, places=3)

    def test_positive_slack_has_no_wns(self):
        with tempfile.TemporaryDirectory() as directory:
            reports = Path(directory)
            (reports / "summary.txt").write_text(SUMMARY.replace("setup_ws -0.5000", "setup_ws 0.2500"))
            (reports / "power.rpt").write_text(POWER_REPORT)
            (reports / "setup_paths.rpt").write_text(PATH_REPORT)
            metrics = ppa.parse_characterization(reports, 4.0)
        self.assertEqual(metrics["setup_wns_ns"], 0.0)
        self.assertEqual(metrics["fmax_mhz"], round(1000 / 3.75, 1))


class SummaryTests(unittest.TestCase):
    def test_summary_files(self):
        metrics = {
            "top": "bct", "status": "ok", "parameters": {"DATA_WIDTH": "16"}, "clock_period_ns": 4.0,
            "synthesis": {"cells": 10, "flops": 2, "latches": 0, "area_um2": 1.5},
            "runtime": {"elaboration": {"seconds": 6, "peak_rss_mb": 100},
                        "synthesis": {"seconds": 54, "peak_rss_mb": 2048}},
            "characterization": {"netlist": {
                "setup_worst_slack_ns": 0.5, "fmax_mhz": 285.7, "hold_worst_slack_ns": 0.01,
                "path_class_slack_ns": {"reg2reg": 0.5},
                "power": {"total": {"internal_w": 1e-3, "switching_w": 1e-3, "leakage_w": 1e-6,
                                    "total_w": 2.001e-3}}}},
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bct").mkdir()
            (root / "bct" / "metrics.json").write_text(json.dumps(metrics))
            ppa.command_summary(type("Args", (), {"builds": [str(root)], "output": str(root)})())
            markdown = (root / "summary.md").read_text()
            csv_text = (root / "summary.csv").read_text()
        self.assertIn("| bct | bct | ok | 10 | 2 | 1.5 | 0.5 | 285.7 | 0.5 |", markdown)
        self.assertIn("DATA_WIDTH=16", csv_text)
        row = ppa.flatten(metrics)
        self.assertEqual(row["synth_minutes"], 1.0)
        self.assertEqual(row["synth_peak_gb"], 2.0)
        self.assertEqual(row["total_mw"], 2.001)


class CampaignTests(unittest.TestCase):
    def test_plan_keeps_tile_cases(self):
        plan = {"cases": [
            {"id": "tile-bct-data-width-16", "scope": "tile", "top": "bct",
             "parameters": {"DATA_WIDTH": 16, "MULTIPLY_OPERAND_WIDTH": 8}},
            {"id": "array-ai-2x2", "scope": "array", "top": "configurable", "parameters": {}},
        ]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "plan.json"
            path.write_text(json.dumps(plan))
            args = type("Args", (), {"plan": str(path), "tops": "", "pattern": "tile-*"})()
            jobs = ppa.campaign_jobs(args)
        self.assertEqual(jobs, [{"name": "tile-bct-data-width-16", "top": "bct",
                                 "parameters": "DATA_WIDTH=16,MULTIPLY_OPERAND_WIDTH=8"}])

    def test_top_list(self):
        args = type("Args", (), {"plan": None, "tops": "bct,mst", "pattern": "m*"})()
        self.assertEqual([job["name"] for job in ppa.campaign_jobs(args)], ["mst"])


if __name__ == "__main__":
    unittest.main()
