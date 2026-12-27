import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vector_complex.model import lane, split


def pack(re, im, width=16):
    half = width // 2
    return (im & ((1 << half) - 1)) << half | (re & ((1 << half) - 1))


class ComplexModelTest(unittest.TestCase):
    def test_multiply_matches_complex_arithmetic(self):
        # Q3.4 components: (1.5 + 2i)(2 - 0.5i) = 4 + 3.25i
        a, b = pack(24, 32), pack(32, -8)
        word, overflow, _ = lane(11, a, b, 0, 4, 0, 16)
        self.assertEqual(split(word, 16), (64, 52))
        self.assertFalse(overflow)

    def test_conjugate_product_and_magnitude(self):
        a = pack(3, 4)
        self.assertEqual(split(lane(12, a, a, 0, 0, 0, 16)[0], 16), (25, 0))
        self.assertEqual(split(lane(14, a, 0, 0, 0, 0, 16)[0], 16), (25, 0))

    def test_saturation_and_wrap(self):
        a = pack(100, 100)
        word, overflow, saturated = lane(11, a, a, 0, 0, 1, 16)
        self.assertTrue(overflow and saturated)
        self.assertEqual(split(word, 16), (0, 127))
        word, overflow, saturated = lane(9, a, a, 0, 0, 0, 16)
        self.assertTrue(overflow and not saturated)
        self.assertEqual(split(word, 16), (-56, -56))

    def test_mac_and_conj(self):
        word, _, _ = lane(13, pack(2, 0), pack(3, 0), pack(1, 5), 0, 0, 16)
        self.assertEqual(split(word, 16), (7, 5))
        self.assertEqual(split(lane(15, pack(2, -7), 0, 0, 0, 0, 16)[0], 16), (2, 7))


if __name__ == '__main__':
    unittest.main()
