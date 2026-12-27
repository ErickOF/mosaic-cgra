"""Accuracy of the integer model against double-precision references (worst ulp bounds)."""
from math import atan2, erf, exp, log, log2, log10, tanh
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sft_function_unit import model  # noqa: E402

W, F, OW, OF = 16, 8, 16, 12


def ulps(kind, reference, inputs, **kwargs):
    worst = 0.0
    for x in inputs:
        raw, flags = model.evaluate(kind, x & 0xffff, 0, W, F, OW, OF, **kwargs)
        if flags['saturated']:
            continue
        worst = max(worst, abs(model.signed(raw, OW) / 2 ** OF - reference(x)) * 2 ** OF)
    return worst


class ModelTests(unittest.TestCase):
    def test_odd_and_logistic_functions(self):
        grid = range(-(1 << 15), 1 << 15, 7)
        s = lambda x: model.signed(x, 16) / 2 ** F  # noqa: E731
        self.assertLess(ulps(model.ERF, lambda x: erf(s(x)), grid), 0.7)
        self.assertLess(ulps(model.TANH, lambda x: tanh(s(x)), grid), 0.7)
        self.assertLess(ulps(model.SIGMOID, lambda x: 1 / (1 + exp(-s(x))), grid), 0.7)

    def test_logarithms(self):
        grid = range(1, 1 << 15, 5)
        for base, reference in ((0, log), (1, log2), (2, log10)):
            self.assertLess(ulps(model.LOG, lambda x: reference(x / 2 ** F), grid, base=base),
                            0.8)

    def test_log_edges(self):
        raw, flags = model.evaluate(model.LOG, 0, 0, W, F, OW, OF)
        self.assertEqual((model.signed(raw, OW), flags['zero'], flags['saturated']),
                         (-(1 << 15), 1, 1))
        raw, flags = model.evaluate(model.LOG, 0xff00, 0, W, F, OW, OF)
        self.assertEqual((raw, flags['invalid']), (0, 1))
        raw, _ = model.evaluate(model.LOG, 1 << F, 0, W, F, OW, OF)
        self.assertEqual(raw, 0)

    def test_atan2_quadrants(self):
        for y, x in ((1, 1), (1, -1), (-1, -1), (-1, 1), (0, -5), (3, 0), (-3, 0), (200, 1)):
            raw, _ = model.evaluate(model.ATAN2, y & 0xffff, x & 0xffff, W, F, OW, OF)
            self.assertLess(abs(model.signed(raw, OW) / 2 ** OF - atan2(y, x)) * 2 ** OF, 0.6)


if __name__ == '__main__':
    unittest.main()
