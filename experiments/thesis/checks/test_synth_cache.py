"""Persistent reuse with synthetic DC handoffs; never real silicon evidence."""

from copy import deepcopy
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import power
import synth_cache as cache
import test_power as power_fixtures


class CacheTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bundle = self.root / "bundle"
        (self.bundle / "rtl").mkdir(parents=True)
        (self.bundle / "rtl/top.sv").write_text("// SYNTHETIC RTL\n")
        (self.bundle / "sources.f").write_text("rtl/top.sv\n")
        self.lib = self.root / "cells.db"
        self.lib.write_text("SYNTHETIC LIBRARY\n")
        self.variables = dict(SYNTH_BUILD=self.root / "attempt1", VERILOG_SOURCES="unused",
            SYNTH_MODE="bottom-up", SYNTH_COMPILE_ARGS="-no_autoungroup")
        self.version = dict(version_id="SYNTHETIC", executable="/synthetic/dc_shell")

    def request(self):
        return cache.identity(self.variables, self.bundle, self.version, [self.lib])

    def outputs(self):
        result = {}
        for name in ("netlist", "sdc", "sdf"):
            path = self.root / f"mapped.{name}"
            path.write_text(f"SYNTHETIC {name}\n")
            result[name] = path
        return result

    def test_relocated_identical_rtl_reuses_but_rtl_order_and_contents_invalidate(self):
        request = self.request()
        other = self.root / "relocated-bundle"
        shutil.copytree(self.bundle, other)
        self.bundle = other
        self.variables["SYNTH_BUILD"] = self.root / "different-attempt"
        self.assertEqual(self.request(), request)
        (self.bundle / "rtl/top.sv").write_text("// changed hardware\n")
        self.assertNotEqual(self.request(), request)
        (self.bundle / "rtl/header.svh").write_text("// include\n")
        included = self.request()
        (self.bundle / "rtl/header.svh").write_text("// changed include\n")
        self.assertNotEqual(self.request(), included)
        (self.bundle / "rtl/second.sv").write_text("// second module\n")
        listing = self.bundle / "sources.f"
        listing.write_text("rtl/top.sv\nrtl/second.sv\n")
        ordered = self.request()
        listing.write_text("rtl/second.sv\nrtl/top.sv\n")
        self.assertNotEqual(self.request(), ordered)

    def test_library_constraint_tool_and_option_changes_invalidate(self):
        original = self.request()
        self.lib.write_text("REVISED LIBRARY\n")
        self.assertNotEqual(self.request(), original)
        original = self.request()
        self.variables["SYNTH_COMPILE_ARGS"] = "-area_high_effort_script"
        self.assertNotEqual(self.request(), original)
        original = self.request()
        self.version["version_id"] = "DIFFERENT_DC"
        self.assertNotEqual(self.request(), original)
        constraints = self.root / "constraints"
        constraints.mkdir()
        top = constraints / "top.sdc"
        top.write_text("# top\n")
        companion = constraints / "clocks.tcl"
        companion.write_text("# nested clocks\n")
        self.variables["SYNTH_CONSTRAINTS"] = top
        original = self.request()
        companion.write_text("# different nested clocks\n")
        self.assertNotEqual(self.request(), original)

    def test_workload_and_power_environment_changes_do_not_invalidate(self):
        original = self.request()
        with patch.dict(os.environ, THESIS_ARGS="--case another", THESIS_BUILD="/another/run",
                        CELL_MODELS="different.v", POWER_SHELL="another_pt", SIM_ARGS="+debug"):
            self.assertEqual(self.request(), original)
        with patch.dict(os.environ, SITE_LIBRARY_CORNER="DIFFERENT"):
            self.assertNotEqual(self.request(), original)
        with patch.dict(os.environ, SYNTH_BUILD="/different/attempt",
                        SYNTH_MODE="bottom-up"):
            # Resolved synthesis options already have their own identity;
            # command-line versus environment spelling must not cause a miss.
            self.assertEqual(self.request(), original)

    def test_only_complete_unchanged_handoffs_are_reused(self):
        request, outputs = self.request(), self.outputs()
        with cache.locked(self.root / "cache", cache.content_key(request)) as entry:
            self.assertIsNone(cache.lookup(entry, request))
            cache.publish(entry, request, outputs)
            self.assertEqual(cache.lookup(entry, request), outputs)
            outputs["netlist"].write_text("damaged\n")
            self.assertIsNone(cache.lookup(entry, request))
        self.lib.write_text("changed while compiling\n")
        with self.assertRaisesRegex(ValueError, "dependencies changed"):
            cache.publish(entry, request, outputs)

    def test_second_power_invocation_reuses_synthesis_and_force_rebuilds(self):
        fixture = power_fixtures.PowerTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.args.synth_cache = self.root / "cache"
        with patch.object(power, "tool_info", return_value=self.version), \
                patch.object(power, "synthesis_dependencies", return_value=[self.lib]), \
                patch.object(power, "make", side_effect=fixture.fake_make), \
                redirect_stdout(io.StringIO()):
            first = power.design_inputs(fixture.args, {}, fixture.row, self.root / "first")
            # Another interpreter/request has no in-memory tool/design cache.
            args = deepcopy(fixture.args)
            del args.dc_version_info
            second = power.design_inputs(args, {}, fixture.row | dict(case_id="other"),
                                         self.root / "second")
            self.assertEqual(first, second)
            self.assertEqual(len(fixture.calls), 1)
            args.force_synth = True
            forced = power.design_inputs(args, {}, fixture.row, self.root / "forced")
            self.assertNotEqual(first, forced)
            self.assertEqual(len(fixture.calls), 2)

    def test_failed_compile_never_publishes(self):
        fixture = power_fixtures.PowerTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.args.synth_cache = self.root / "cache"
        with patch.object(power, "tool_info", return_value=self.version), \
                patch.object(power, "synthesis_dependencies", return_value=[self.lib]), \
                patch.object(power, "make", side_effect=RuntimeError("synthetic compile failure")), \
                redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError, "compile failure"):
                power.design_inputs(fixture.args, {}, fixture.row, self.root / "failed")
        self.assertFalse(list(fixture.args.synth_cache.glob("*.json")))

    @unittest.skipUnless(shutil.which("tclsh"), "Requires plain Tcl, not Design Compiler")
    def test_dependency_probe_tracks_nested_sources_and_library_search(self):
        nested = self.root / "nested setup.tcl"
        nested.write_text("set target_library {cells.db}\nset link_library {* cells.db}\n")
        setup = self.root / "setup.tcl"
        setup.write_text(f"source {{{nested}}}\n")
        listing = self.root / "dependencies.json"
        harness = self.root / "harness.tcl"
        harness.write_text("proc which {name} { return [file join [pwd] $name] }\n"
            "set search_path {}\nsource {" + str(cache.HERE / "synth_dependencies.tcl") + "}\n")
        result = subprocess.run(["tclsh", str(harness)], cwd=self.root,
            env=os.environ | dict(MOSAIC_CACHE_PROJECT=str(cache.ROOT),
                MOSAIC_CACHE_BUILD=str(self.root), MOSAIC_CACHE_TECH=str(setup),
                MOSAIC_CACHE_DC="", MOSAIC_CACHE_DEPENDENCIES=str(listing),
                MOSAIC_SYNTH_TOP="cluster", MOSAIC_SYNTH_RTL=""),
            capture_output=True, text=True, check=True)
        self.assertEqual(result.stderr, "")
        self.assertEqual(set(json.loads(listing.read_text())), {str(nested), str(setup), str(self.lib)})


if __name__ == "__main__":
    unittest.main()
