"""Direct checks of the binary32 vector oracle."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vector_fp32 import model  # noqa: E402


class ModelTests(unittest.TestCase):
    def test_arithmetic(self):
        self.assertEqual(model.mul(0x3fc00000, 0x40000000)[0], 0x40400000)
        self.assertEqual(model.fadd(0x3f800000, 0xbf800000)[0], 0)
        self.assertEqual(model.fmac(0x40000000, 0x40400000, 0x3f800000)[0], 0x40e00000)

    def test_minmax_nan_and_zero(self):
        self.assertEqual(model.minmax(0x7fc00000, 0x3f800000, 0)[0], 0x3f800000)
        self.assertEqual(model.minmax(0x80000000, 0x00000000, 0)[0], 0x80000000)
        self.assertEqual(model.minmax(0x80000000, 0x00000000, 1)[0], 0)

    def test_conversions(self):
        self.assertEqual(model.to_int(0x3fc00000, 1)[0], 2)
        self.assertEqual(model.to_int(0x4f000000, 1)[0], 0x7fffffff)
        self.assertEqual(model.to_int(0xbf800000, 0)[0], 0)
        self.assertEqual(model.from_int(0xffffffff, 1)[0], 0xbf800000)
        self.assertEqual(model.from_int(0xffffffff, 0)[0], 0x4f800000)

    def test_reductions(self):
        v = 0x3f800000 | 0x40000000 << 32
        self.assertEqual(model.evaluate(2, 26, 3, v, 0, 0, 0)[1], 0x40400000)
        self.assertEqual(model.evaluate(2, 26, 0, v, 0, 0, 0)[1], 0x80000000)


if __name__ == '__main__':
    unittest.main()
