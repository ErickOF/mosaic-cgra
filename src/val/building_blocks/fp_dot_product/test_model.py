"""Direct checks of the exact-rational FP16/BF16 dot-product oracle."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fp_dot_product.model import dot, product  # noqa: E402


class ModelTests(unittest.TestCase):
    def test_exact_sum(self):
        self.assertEqual(dot([(0x3c00, 0x3c00)] * 2, 0, 3, 0, 0)[0], 0x40000000)
        self.assertEqual(dot([(0x3f80, 0x4000)], 1, 1, 1, 0x3f800000)[0], 0x40400000)

    def test_empty_and_cancellation(self):
        self.assertEqual(dot([(0x3c00, 0x3c00)], 0, 0, 0, 0)[0], 0x80000000)
        self.assertEqual(dot([(0x3c00, 0x3c00), (0xbc00, 0x3c00)], 0, 3, 0, 0)[0], 0)

    def test_specials(self):
        word, flags = product(0x7c00, 0x0000, 0)
        self.assertEqual((word, flags['invalid']), (0x7fc00000, 1))
        word, flags = dot([(0x7f7f, 0x7f7f)], 1, 1, 0, 0)
        self.assertEqual((word, flags['overflow']), (0x7f800000, 1))
        word, flags = dot([(0x0081, 0x0081)], 1, 1, 0, 0)
        self.assertEqual(flags['underflow'], 1)


if __name__ == '__main__':
    unittest.main()
