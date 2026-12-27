"""One power request per domain stays opt-in and leaves the default export alone."""

from pathlib import Path
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bundle import generate
from cases import architecture, scenarios


class PowerGroupExportTests(unittest.TestCase):
    def test_group_port_is_opt_in_and_keeps_native_ports(self):
        with tempfile.TemporaryDirectory() as temporary:
            document = architecture("M", rows=2, cols=4)
            plain, _ = generate(document, Path(temporary), power=True)
            group, _ = generate(document, Path(temporary), power=True,
                                power_group=dict(STAGGER_CYCLES=0))
            self.assertNotEqual(plain, group)
            read = lambda path: (path / "rtl/cluster.sv").read_text()
            self.assertNotIn("power_group", read(plain))
            self.assertNotIn("power_group", (plain / "sources.f").read_text())
            self.assertEqual(read(group).count("power_group_controller #("), 1)
            ports = [json.loads((path / "ports.json").read_text()) for path in (plain, group)]
            self.assertLessEqual(ports[0].items(), ports[1].items())
            self.assertTrue(all("_power_group_" in name for name in ports[1].keys() - ports[0]))
            tiles = json.loads((group / "manifest.json").read_text())[
                "experiment"]["power_group"]["tiles"]
            compute = [t["id"] for t in document["cluster"]["tiles"] if t["class"] != "MST"]
            self.assertEqual(sorted(tiles), sorted(compute))

    def test_group_port_needs_the_power_model(self):
        with self.assertRaises(ValueError):
            generate(architecture("M", rows=2, cols=4), "unused", power_group={})

    def test_default_d0_matrix_has_no_new_keys(self):
        for job in scenarios("D0"):
            self.assertFalse({"power_request", "supply_delay", "power_stagger"} & job.keys())


if __name__ == "__main__":
    unittest.main()
