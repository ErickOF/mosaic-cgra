import struct
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vector_mx.model import decode, dot


def f32(x):
    return struct.unpack('<f', struct.pack('<I', x))[0]


class MxModelTest(unittest.TestCase):
    def test_extreme_values(self):
        self.assertEqual(decode(0x7e, 0)[1], 448)           # E4M3 maximum
        self.assertEqual(decode(0x7f, 0)[0], 'nan')
        self.assertEqual(decode(0x7b, 1)[1], 57344)         # E5M2 maximum
        self.assertEqual(decode(0x7c, 1)[0], 'inf')
        self.assertEqual(decode(0x1f, 2)[1], 28)            # E3M2 maximum
        self.assertEqual(decode(0x1f, 3)[1], 7.5)           # E2M3 maximum
        self.assertEqual(decode(0x07, 4)[1], 6)             # E2M1 maximum
        self.assertEqual(decode(0x80, 5)[1], -2)            # MXINT8 -128 / 64

    def test_scaled_dot_product(self):
        # E2M1: 1.5 * 2 + 3 * 0.5 = 4.5, scales 2^1 and 2^-2 give 4.5 / 2
        a = [0x03, 0x05]
        b = [0x04, 0x01]
        word, flags = dot(list(zip(a, b)), 4, 128, 125, 3, 0, 0)
        self.assertEqual(f32(word), (1.5 * 2 + 3 * 0.5) * 2 * 0.25)
        self.assertEqual(flags['inexact'], 0)

    def test_nan_scale_and_mask(self):
        word, _ = dot([(0x03, 0x04)], 4, 255, 127, 1, 0, 0)
        self.assertEqual(word, 0x7fc00000)
        word, _ = dot([(0x03, 0x04), (0x05, 0x06)], 4, 127, 127, 2, 0, 0)
        self.assertEqual(f32(word), 12)


if __name__ == '__main__':
    unittest.main()
