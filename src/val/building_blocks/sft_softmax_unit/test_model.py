import math
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sft_softmax_unit.model import Softmax, CLEAR, EXPSUB, EXPSUM, NORM, signed


class SoftmaxModelTest(unittest.TestCase):
    def test_exp_accuracy(self):
        unit = Softmax()
        worst = 0
        for raw in range(-(1 << 13), 1, 7):
            word, _ = unit.request(EXPSUB, raw & 0xffff, 0)
            worst = max(worst, abs(signed(word, 16) / 4096 - math.exp(raw / 256)))
        self.assertLess(worst, 3 / 4096)

    def test_softmax_row(self):
        unit = Softmax()
        logits = [3.0, 1.0, -2.0, 0.5, 3.0]
        raw = [round(x * 256) & 0xffff for x in logits]
        top = max(raw, key=lambda w: signed(w, 16))
        unit.request(CLEAR, 0, 0)
        for w in raw:
            unit.request(EXPSUM, w, top)
        total = sum(math.exp(x - 3.0) for x in logits)
        out = [signed(unit.request(NORM, w, top)[0], 16) / 4096 for w in raw]
        for x, y in zip(logits, out):
            self.assertAlmostEqual(y, math.exp(x - 3.0) / total, delta=4 / 4096)
        self.assertAlmostEqual(sum(out), 1.0, delta=0.01)

    def test_flags(self):
        unit = Softmax()
        word, flags = unit.request(NORM, 0, 0)
        self.assertEqual((word, flags['invalid']), (0, 1))
        _, flags = unit.request(EXPSUB, 256, 0)
        self.assertEqual(flags['saturated'], 1)
        word, flags = unit.request(EXPSUB, (-30 * 256) & 0xffff, 0)
        self.assertEqual((word, flags['zero']), (0, 1))


if __name__ == '__main__':
    unittest.main()
