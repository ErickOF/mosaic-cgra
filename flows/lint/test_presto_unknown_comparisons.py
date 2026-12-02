"""Check synthesis guards without losing four-state simulation diagnostics."""

from itertools import product
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import presto_unknown_comparisons as checker


class UnknownComparisonTests(unittest.TestCase):
    def audit(self, source):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "design.sv"
            path.write_text(source)
            return checker.find_unknown_comparisons([path])

    def test_runtime_and_parameter_comparisons_are_rejected(self):
        source = "wire known = ^input_data !== 1'bx;\nif (^WIDTH === 1'bx) bad u();\n"
        findings = self.audit(source)
        self.assertEqual([row["line"] for row in findings], [1, 2])
        self.assertEqual([row["operator"] for row in findings], ["!==", "==="])

    def test_partial_unknown_literals_and_operand_orders(self):
        literals = ("'X", "1'bz", "4'b1?01", "8'shXf", "'hzz", "12'dx")
        for literal in literals:
            for expression in (f"value === ( {literal} )", f"({literal}) != value"):
                with self.subTest(expression=expression):
                    self.assertEqual(len(self.audit(expression)), 1)

    def test_comments_and_strings_are_ignored_without_changing_locations(self):
        source = ('// if (a === 1\'bx)\n/* a != 1\'bz\n */\n'
                  'initial $display("a !== 1\'bx");\n'
                  "wire bad = a /* explanatory comment */ ===\n (1'bx);\n")
        findings = self.audit(source)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0]["line"], 6)

    def test_assignments_identifiers_binary_guards_and_casez_are_allowed(self):
        source = """
            assign result = 'x;
            wire known = (^data === 1'b0 || ^data === 1'b1);
            wire same = data == x;
            wire other = z !== data;
            wire masked = data ==? 4'b1x??;
            casez (data) 4'b1???: result = 1'b1; endcase
        """
        self.assertEqual(self.audit(source), [])

    def test_selected_sources_reject_an_old_export_without_scanning_other_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old-export.sv"
            path.write_text("wire known = ^input_data !== 1'bx;\n")
            good = Path(directory) / "good.sv"
            good.write_text("wire known = ^input_data === 1'b0 || ^input_data === 1'b1;\n")
            command = [sys.executable, checker.__file__, "--source"]
            result = subprocess.run(command + [str(path)], capture_output=True, text=True,
                                    timeout=10)
            self.assertEqual(result.returncode, 1)
            self.assertIn("ELAB-310", result.stdout)
            self.assertIn("Regenerate", result.stdout)
            result = subprocess.run(command + [str(good)], capture_output=True, text=True,
                                    timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus required")
    def test_binary_guards_preserve_all_four_state_combinations(self):
        # Check every 4-bit vector, including multiple X/Z bits. The oracle is
        # independent of XOR: only vectors containing binary digits are known.
        vectors = []
        for symbols in product("01xz", repeat=4):
            value = "".join(symbols)
            expected = int(all(symbol in "01" for symbol in symbols))
            vectors.append(f"check(4'b{value}, 1'b{expected});")
        bench = """
            module guard_test;
                task check(input logic [3:0] value, input logic expected);
                    logic known;
                    logic unknown_value;
                    known = (^value === 1'b0 || ^value === 1'b1);
                    unknown_value = !(^value === 1'b0 || ^value === 1'b1);
                    if (known !== expected || unknown_value !== !expected)
                        $fatal(1, "Guard changed for %b", value);
                    if (known !== (^value !== 1'bx) ||
                        unknown_value !== (^value === 1'bx))
                        $fatal(1, "Reduction check changed for %b", value);
                    if (!(value[0] === 1'b0 || value[0] === 1'b1) !==
                        (value[0] === 1'bx || value[0] === 1'bz))
                        $fatal(1, "Scalar check changed for %b", value[0]);
                endtask
                initial begin
                    VECTORS
                    $display("PASS: 256 four-state vectors");
                    $finish;
                end
            endmodule
        """.replace("VECTORS", "\n".join(vectors))
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "guard_test.sv"
            source.write_text(bench)
            binary = Path(directory) / "simv"
            result = subprocess.run(["iverilog", "-g2012", "-o", str(binary), str(source)],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run(["vvp", str(binary)], capture_output=True, text=True,
                                    timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS: 256", result.stdout)


if __name__ == "__main__":
    unittest.main()
