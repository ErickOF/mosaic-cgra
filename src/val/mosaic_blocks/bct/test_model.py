"""Unit checks for the independent arithmetic and context oracles."""
import unittest
from bct.defaults import DEFAULTS
from bct.model import arithmetic, pack, unpack, layout, signed


class ModelTests(unittest.TestCase):
    def test_context_roundtrip(self):
        for width in (2, 4, 6, 8, 16, 32, 64, 128):
            p = DEFAULTS | dict(DATA_WIDTH=width)
            c = {name: (1 << bits) - 1 for name, (_, bits) in layout(p).items()}
            self.assertEqual(unpack(p, pack(p, c)), c)

    def test_small_mixed_products(self):
        p = DEFAULTS | dict(DATA_WIDTH=8, MULTIPLY_OPERAND_WIDTH=4)
        for a in range(16):
            for b in range(16):
                for sa, sb in ((0, 0), (0, 1), (1, 0), (1, 1)):
                    actual, _ = arithmetic(p, dict(fu=1, signed_a=sa, signed_b=sb), a, b)
                    self.assertEqual(actual, ((signed(a, 4) if sa else a) *
                        (signed(b, 4) if sb else b)) % 256)

    def test_alu_saturation_boundaries(self):
        p = DEFAULTS | dict(DATA_WIDTH=8)
        for a, b, expected in ((127, 1, 127), (128, 255, 128), (255, 1, 0)):
            result, _ = arithmetic(p, dict(opcode=0, signed_a=1, saturate=1), a, b)
            self.assertEqual(result, expected)

    def test_extension_matches_unit_oracle(self):
        """The tile oracle agrees with the standalone scalar_extension oracle."""
        import random
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'building_blocks'))
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'lib'))
        from types import SimpleNamespace
        from scalar_extension.model import SIGNED, evaluate
        rng = random.Random(7)
        for width in (8, 16, 32):
            p = DEFAULTS | dict(DATA_WIDTH=width, EXTENSION_PROFILE=3)
            unit = SimpleNamespace(width=width, mask=(1 << width) - 1,
                position_bits=max(1, (width - 1).bit_length()), length_bits=width.bit_length())
            for _ in range(3000):
                op, sa, sat = rng.randrange(12), rng.randrange(2), rng.randrange(2)
                sat &= op in (0, 1, 9, 10)
                a, b, c = (rng.choice((rng.getrandbits(width), rng.randrange(width + 3),
                                       1 << (width - 1))) for _ in range(3))
                value, flags = arithmetic(p, dict(fu=3, opcode=op, signed_a=sa, saturate=sat),
                                          a, b, c)
                expected, f, _, _ = evaluate(unit, op, a, b, c, bool(sa and op in SIGNED), sat)
                expected &= unit.mask
                self.assertEqual(value, expected, (width, op, a, b, c, sa, sat))
                self.assertEqual(flags[0], f['o_predicate'])
                self.assertEqual(flags[3:], [f['o_carry'], f['o_borrow'], f['o_overflow'],
                                             f['o_saturated']], (width, op, a, b, c, sa, sat))

    def test_float_matches_unit_oracle(self):
        """The tile FP16/BF16 oracle agrees with the standalone fp_multiplier oracle."""
        import random
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'building_blocks'))
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'lib'))
        from fp_multiplier.model import multiply
        rng = random.Random(11)
        p = DEFAULTS | dict(SUPPORTED_FORMATS=0x61)
        for fmt, (e, f) in ((5, (5, 10)), (6, (8, 7))):
            for _ in range(20000):
                a, b = rng.getrandbits(32), rng.getrandbits(32)
                value, flags = arithmetic(p, dict(fu=1, format=fmt), a, b)
                word, unit = multiply(a % 65536, b % 65536, e, f)
                self.assertEqual(value, word, (fmt, hex(a), hex(b)))
                self.assertEqual(flags[3:], [unit['inexact'], unit['underflow'],
                                             unit['overflow'], unit['invalid']])

    def test_fp16_matches_numpy(self):
        """Products of two FP16 values are exact in float32, so one cast rounds once."""
        try:
            import numpy as np
        except ImportError:
            self.skipTest('numpy is not installed')
        import random
        rng = random.Random(13)
        p = DEFAULTS | dict(SUPPORTED_FORMATS=0x21)
        with np.errstate(all='ignore'):
            for _ in range(20000):
                a, b = rng.getrandbits(16), rng.getrandbits(16)
                value, flags = arithmetic(p, dict(fu=1, format=5), a, b)
                x, y = (np.array([v], dtype=np.uint16).view(np.float16)[0] for v in (a, b))
                z = np.float16(np.float32(x) * np.float32(y))
                if np.isnan(z):
                    self.assertTrue(flags[0])
                else:
                    self.assertEqual(value, int(np.array([z]).view(np.uint16)[0]))

    def test_subword_and_packed_formats(self):
        """INTk runs at k bits and canonicalizes; INT4X is a packed dot product."""
        p = DEFAULTS | dict(SUPPORTED_FORMATS=0x1f, FU_PROFILE=2)
        # INT8 ADD wraps at 8 bits and sign-extends when signed.
        value, flags = arithmetic(p, dict(fu=0, opcode=0, format=1, signed_a=1), 0x7f, 1)
        self.assertEqual(value, 0xffffff80)
        self.assertEqual(flags[5], 1)
        value, _ = arithmetic(p, dict(fu=0, opcode=0, format=1, signed_a=1, saturate=1), 0x7f, 1)
        self.assertEqual(value, 0x7f)
        value, _ = arithmetic(p, dict(fu=0, opcode=0, format=2), 0x1ffff, 1)
        self.assertEqual(value, 0)
        # INT8 multiply uses the low byte of each operand.
        value, _ = arithmetic(p, dict(fu=1, format=1, signed_a=1, signed_b=1), 0x1ff, 0x302)
        self.assertEqual(value, (-1 * 2) & 0xffffffff)
        # Packed INT4: eight signed nibbles of -1 times 7 sum to -56, plus 6.
        value, _ = arithmetic(p, dict(fu=2, format=4, signed_a=1, signed_b=1), 0xffffffff,
                              0x77777777, 6)
        self.assertEqual(value, (-56 + 6) & 0xffffffff)
        value, _ = arithmetic(p, dict(fu=1, format=4), 0xffffffff, 0xffffffff)
        self.assertEqual(value, 8 * 225)

    def test_contract_for_every_regression_profile(self):
        """The machine-readable contract builds for every simulated profile and fits."""
        import importlib.util
        from pathlib import Path
        root = Path(__file__).resolve().parents[4]
        spec = importlib.util.spec_from_file_location('bct_contract',
                                                      root / 'src/gen/bct/generate.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        runner = importlib.util.spec_from_file_location(
            'bct_runner', Path(__file__).with_name('run_bct_regression.py'))
        profiles = importlib.util.module_from_spec(runner)
        runner.loader.exec_module(profiles)
        for name, p in profiles.PROFILES:
            contract = module.contract(p)
            self.assertLessEqual(contract['context_bits'], contract['context_image_bits'], name)
            self.assertEqual({d['encoding'] for d in contract['datatypes']},
                             {f for f in range(7) if p['SUPPORTED_FORMATS'] >> f & 1}, name)
