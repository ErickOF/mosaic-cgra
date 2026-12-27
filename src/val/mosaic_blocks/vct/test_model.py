"""Independent context, full-product, reduction and mask oracle unit checks."""
import unittest
from vct.defaults import DEFAULTS
from vct.model import pack, unpack, layout, compute, payload

class ModelTests(unittest.TestCase):
    def test_context_roundtrip(self):
        for lanes in (2,4,8):
            p = DEFAULTS | dict(NUM_LANES=lanes)
            fields = {n: (1 << w) - 1 for n, (_,w) in layout(p).items()}
            self.assertEqual(unpack(p, pack(p, fields)), fields)

    def test_exact_products(self):
        p = DEFAULTS | dict(NUM_LANES=2, ELEMENT_WIDTH=4, ACC_WIDTH=16)
        c = dict(fu=0, opcode=20, signed_mode=0, saturate=0, result_format=1)
        for a in range(16):
            for b in range(16):
                result, *_ = compute(p, c, payload([a,a],4), payload([b,b],4), 0, 3)
                self.assertEqual(result, payload([a*b,a*b],8))

    def test_reductions_and_masks(self):
        p = DEFAULTS | dict(NUM_LANES=2, ELEMENT_WIDTH=4, ACC_WIDTH=16)
        for left in range(16):
            for right in range(16):
                for mask in range(4):
                    active = [n for lane,n in enumerate((left,right)) if mask >> lane & 1]
                    for op in (0,1,2,3,4):
                        if not active and op in (1,2): continue
                        c = dict(fu=1,opcode=op,signed_mode=0,saturate=0,
                                 result_format=4 if op==0 else 3,accumulate=0)
                        expected = sum(active) if op==0 else min(active) if op==1 else max(active) if op==2 else 15 if op==3 else 0
                        if op==3:
                            for value in active: expected &= value
                        if op==4:
                            for value in active: expected |= value
                        self.assertEqual(compute(p,c,payload([left,right],4),0,0,mask)[0], expected if mask else 0)

    def test_vector_extension_operations(self):
        """Spec 7.4.2/7.4.4 semantics pinned on hand-checked vectors."""
        p = DEFAULTS | dict(NUM_LANES=4, ELEMENT_WIDTH=8, ACC_WIDTH=32,
                            VECTOR_EXTENSION_PROFILE=3)
        a = payload([3, 0xfe, 7, 0x80], 8)  # signed: 3, -2, 7, -128
        def run(op, sign=0, sat=0, mask=15, b=0, fmt=0):
            c = dict(fu=6, opcode=op, signed_mode=sign, saturate=sat, result_format=fmt,
                     accumulate=0)
            return compute(p, c, a, b, 0, mask)
        self.assertEqual(run(0, 1, fmt=4)[0], 9 + 4 + 49 + 128 * 128)
        self.assertEqual(run(1, 0, fmt=3)[0], 1)  # unsigned max 0xfe in lane 1
        self.assertEqual(run(1, 1, fmt=3)[0], 2)  # signed max 7 in lane 2
        self.assertEqual(run(2, 1, fmt=3)[0], 3)  # signed min -128 in lane 3
        self.assertEqual(run(1, 0, fmt=3, mask=0b0101)[0], 2)
        self.assertEqual(run(3, fmt=4)[0], 2 + 7 + 3 + 1)
        self.assertEqual(run(4)[0], payload([3, 0x101 & 0xff, 0x108 & 0xff, 0x188 & 0xff], 8))
        value, _, overflow, saturated = run(4, sat=1)
        self.assertEqual(value, payload([3, 255, 255, 255], 8))
        self.assertEqual((overflow, saturated), (0b1110, 0b1110))
        self.assertEqual(run(5, b=payload([3, 2, 1, 0], 8))[0], payload([0x80, 7, 0xfe, 3], 8))
        self.assertEqual(run(6, mask=0b1010)[0], payload([0xfe, 0x80, 0, 0], 8))
        self.assertEqual(run(7, mask=0b1010)[0], payload([0, 0, 0, 0xfe], 8))
        self.assertEqual(run(7, mask=0b1111)[0], a)
        value, _, overflow, saturated = run(8, 1, 1)
        self.assertEqual(value, payload([3, 0xfe, 7, 0xf8], 8))
        self.assertEqual((overflow, saturated), (0b1000, 0b1000))
        self.assertEqual(run(8, 1, 0)[0], payload([3, 0xfe, 7, 0], 8))

    def test_signed_dot_accumulation(self):
        p = DEFAULTS | dict(NUM_LANES=2,ELEMENT_WIDTH=4,ACC_WIDTH=16)
        for a in range(16):
            for b in range(16):
                for mask in range(4):
                    c = dict(fu=2,opcode=0,signed_mode=1,saturate=0,result_format=4,accumulate=1)
                    left = a if a<8 else a-16
                    right = b if b<8 else b-16
                    expected = (left*right*mask.bit_count()+13)&65535 if mask else 0
                    self.assertEqual(compute(p,c,payload([a,a],4),payload([b,b],4),13,mask)[0],expected)

    def test_precision_modes_follow_k_bit_semantics(self):
        from vct.model import precision_legal
        p = DEFAULTS | dict(SUPPORTED_PRECISIONS=7)
        base = dict(schema=1, fu=0, format_c=2, lane_mask=15, source_b=1, precision=1)
        ctx = unpack(p, pack(p, base | dict(opcode=0, signed_mode=1)))
        # Half precision of 8-bit elements: 4-bit lanes; upper garbage is gated.
        a, b = payload([0xf7, 0x07, 0x18, 0x08], 8), payload([0x01, 0x01, 0x01, 0x08], 8)
        data, _, ov, sat = compute(p, ctx, a, b, 0, 15)
        self.assertEqual(data, payload([0xf8, 0xf8, 0xf9, 0x00], 8))
        self.assertEqual((ov, sat), (0b1011, 0))
        ctx = unpack(p, pack(p, base | dict(opcode=0, signed_mode=1, saturate=1)))
        data, _, ov, sat = compute(p, ctx, a, b, 0, 15)
        self.assertEqual(data, payload([0x07, 0x07, 0xf9, 0xf8], 8))
        self.assertEqual(sat, 0b1011)
        ctx = unpack(p, pack(p, base | dict(opcode=1, saturate=1, precision=2)))
        data, _, ov, sat = compute(p, ctx, payload([0, 3, 2, 1], 8), payload([1, 1, 1, 1], 8), 0, 15)
        self.assertEqual(data, payload([0, 2, 1, 0], 8))
        self.assertEqual((ov, sat), (0, 0b0001))
        ctx = unpack(p, pack(p, base | dict(opcode=20, signed_mode=1, result_format=1)))
        data, *_ = compute(p, ctx, payload([0x0f] * 4, 8), payload([0x07] * 4, 8), 0, 15)
        self.assertEqual(data, payload([(-7) & 0xffff] * 4, 16))
        for opcode in (6, 7, 8):
            self.assertFalse(precision_legal(p, base | dict(opcode=opcode)))
        self.assertFalse(precision_legal(DEFAULTS | dict(SUPPORTED_PRECISIONS=3),
                                         base | dict(precision=2)))
        self.assertFalse(precision_legal(p, base | dict(fu=5)))
        self.assertTrue(precision_legal(p, base | dict(fu=2)))

    def test_contract_for_every_regression_profile(self):
        import importlib.util
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from run_vct_regression import PROFILES
        spec = importlib.util.spec_from_file_location('vct_generate', Path(__file__).resolve().parents[3] / 'gen/vct/generate.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        items = ('tile_class', 'supported_operations', 'fu_inventory', 'datatypes', 'timing',
                 'storage', 'operand_sources', 'result_destinations', 'ports', 'synchronization',
                 'context_fields', 'low_power', 'counters', 'characterization', 'reference_model',
                 'legal_configuration', 'rtl_generation', 'verification')
        for name, p in PROFILES:
            result = module.contract(p)
            missing = [i for i in items if i not in result and i != 'supported_operations']
            self.assertFalse(missing, (name, missing))
            self.assertEqual(result['context_bits'], sum(w for _, w in layout(p).values()))
            self.assertEqual(len(result['datatypes']), bin(p['SUPPORTED_PRECISIONS']).count('1'))
            self.assertEqual(len(result['counters']), 32)
            self.assertLessEqual(result['context_bits'], result['context_image_bits'], name)
