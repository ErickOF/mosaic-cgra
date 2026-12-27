"""Cross-check the rational oracle against the host's IEEE half precision."""
import math
import struct
import unittest
from float_convert.model import to_fixed, to_float


def half(value):
    try:
        return struct.unpack('<H', struct.pack('<e', value))[0]
    except OverflowError:
        return 0xfc00 if value < 0 else 0x7c00


class ModelTests(unittest.TestCase):
    def test_fixed_to_fp16_matches_host(self):
        for width, fraction in ((16, 8), (32, 12), (16, 0), (24, 20), (32, 31)):
            step = max(1, (1 << width) // 20000)
            for value in range(-(1 << (width - 1)), 1 << (width - 1), step):
                bits, _, _ = to_float(value, exp_width=5, mantissa_width=10, fixed_width=width,
                                      fraction_width=fraction)
                self.assertEqual(bits, half(value / 2 ** fraction), (width, fraction, value))

    def test_every_fp16_to_q8_8_matches_host(self):
        for bits in range(1 << 16):
            value = struct.unpack('<e', struct.pack('<H', bits))[0]
            fixed, _, saturated, nan = to_fixed(bits, exp_width=5, mantissa_width=10,
                                                fixed_width=16, fraction_width=8)
            if math.isnan(value):
                self.assertTrue(nan)
                continue
            scaled = value * 256
            expected = (32767 if scaled == math.inf else -32768 if scaled == -math.inf
                        else max(-32768, min(32767, round(scaled))))
            self.assertEqual(fixed, expected & 0xffff, hex(bits))
            self.assertEqual(saturated, not -32768 <= scaled <= 32767)

    def test_saturating_overflow_and_truncation(self):
        geometry = dict(exp_width=5, mantissa_width=10, fixed_width=32, fraction_width=0)
        self.assertEqual(to_float(70000, **geometry), (0x7c00, True, True))
        self.assertEqual(to_float(70000, saturate=True, **geometry), (0x7bff, True, True))
        self.assertEqual(to_float(2049, nearest=False, **geometry)[0], 0x6800)


if __name__ == '__main__':
    unittest.main()
