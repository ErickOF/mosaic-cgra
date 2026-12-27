"""Small, hand-calculated checks keep the independent oracle honest."""
import unittest
from mst.defaults import DEFAULTS
from mst.model import atomic_combine, pack, unpack, positions, convert, stream_beats, index_table, fields


class ModelTests(unittest.TestCase):
    def test_affine_rectangle(self):
        self.assertEqual(positions(dict(base=40, inner_stride=-3, outer_stride=20), 2,
            dict(inner_count=3, outer_count=2), 0), [40, 37, 34, 60, 57, 54])
        self.assertEqual(positions(dict(base=4), 0,
            dict(inner_count=3, outer_count=1), 2), [4, 8, 12])

    def test_three_dimensional_box(self):
        box = dict(inner_count=2, outer_count=2, plane_count=2)
        self.assertEqual(positions(dict(base=100, inner_stride=1, outer_stride=8,
            plane_stride=-40), 3, box, 0), [100, 101, 108, 109, 60, 61, 68, 69])

    def test_indexed_table(self):
        memory = bytes([3, 0, 1, 0, 7, 0])
        table = index_table(dict(index_base=0), dict(inner_count=3), 1, memory)
        self.assertEqual(table, [3, 1, 7])
        self.assertEqual(positions(dict(base=64, inner_stride=4), 5,
            dict(inner_count=3, outer_count=1), 2, table), [76, 68, 92])

    def test_legacy_context_upgrades_with_zero_fields(self):
        d = dict(identity=dict(command=9), mode=dict(transfer=1, address_mode=2),
                 source=dict(base=5, outer_stride=-2), destination=dict(base=77),
                 control=dict(inner_count=3, outer_count=2))
        old = pack(DEFAULTS, 'context', dict(schema=1, loads=1, descriptor=d), True)
        new = pack(DEFAULTS, 'context', dict(schema=1, loads=1, descriptor=d))
        removed = 2 + 4 * 32 + 1 + 3 + 16 + 8
        self.assertEqual(sum(w for _, w in fields(DEFAULTS, 'context')) -
                         sum(w for _, w in fields(DEFAULTS, 'context', True)), removed)
        self.assertNotEqual(old, new)
        self.assertEqual(unpack(DEFAULTS, 'context', new)['descriptor'],
                         pack(DEFAULTS, 'descriptor', d))

    def test_atomic_combine(self):
        self.assertEqual(atomic_combine(0xfff0, 0x0020, 1, 1, 0), 0x0010)
        self.assertEqual(atomic_combine(0xff, 0x01, 2, 0, 0, signed_mode=1), 0xff)
        self.assertEqual(atomic_combine(0xff, 0x01, 2, 0, 0), 0x01)
        self.assertEqual(atomic_combine(0x7f80, 0x0101, 3, 0, 1, signed_mode=1), 0x7f01)
        self.assertEqual(atomic_combine(0xf0f0, 0x0ff0, 6, 1, 0), 0xff00)

    def test_circular_ring(self):
        ring = dict(inner_count=6, outer_count=1)
        self.assertEqual(positions(dict(base=268, inner_stride=2, outer_stride=16), 4, ring, 1),
                         [268, 270, 256, 258, 260, 262])
        self.assertEqual(positions(dict(base=1028, inner_stride=-2, outer_stride=16), 4, ring, 1),
                         [1028, 1026, 1024, 1038, 1036, 1034])

    def test_conversion(self):
        self.assertEqual(convert(0xff800123, 1, 0, 1, signed_mode=1, saturate=1), (0x807f, True))
        self.assertEqual(convert(0xfe80, 0, 1, 1, signed_mode=1), (0xfffeff80, False))
        self.assertEqual(convert(0x01020304, 0, 0, 2, reverse=1), (0x04030201, False))
        self.assertEqual(convert(0x11223344aabbccdd, 2, 2, 1, byte_swap=1), (0x44332211ddccbbaa, False))
        self.assertEqual(convert(0x80, 0, 1, 0, signed_mode=1, byte_swap=1), (0x80ff, False))

    def test_packed_layout(self):
        self.assertEqual(pack(DEFAULTS, 'mode', dict(transfer=5, address_mode=2)), 21)
        value = dict(command=7, generation=2, owner=5)
        self.assertEqual(unpack(DEFAULTS, 'identity', pack(DEFAULTS, 'identity', value))['owner'], 5)
        self.assertEqual(pack(DEFAULTS, 'identity', value), (5 << 32) | (2 << 16) | 7)

    def test_partial_position_packets(self):
        p = DEFAULTS | dict(SHELL_DATA_WIDTH=32)
        d = dict(identity=dict(context_id=1, version=2), source=dict(channel=0),
            destination=dict(channel=0), control=dict(inner_count=1, outer_count=1),
            format=dict(source_log2=3, destination_log2=3, lane_log2=0, eos=1))
        beats = stream_beats(p, d, [0x0807060504030201])
        self.assertEqual([v for v, _ in beats], [0x04030201, 0x08070605])
        self.assertEqual(unpack(p, 'stream', beats[0][1])['last'], 0)
        self.assertEqual(unpack(p, 'stream', beats[1][1])['eos'], 1)

    def test_contract_for_every_regression_profile(self):
        import importlib.util
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from run_mst_regression import PROFILES
        spec = importlib.util.spec_from_file_location('mst_generate', Path(__file__).resolve().parents[3] / 'gen/mst/generate.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        items = ('tile_class', 'supported_operations', 'fu_inventory', 'datatypes', 'timing',
                 'storage', 'operand_sources', 'result_destinations', 'ports', 'synchronization',
                 'configuration_fields', 'low_power', 'counters', 'characterization',
                 'reference_model', 'legal_configuration', 'rtl_generation', 'verification')
        for name, p in PROFILES:
            result = module.contract(p)
            missing = [i for i in items if i not in result]
            self.assertFalse(missing, (name, missing))
            h = p['NUM_LOAD_CHANNELS'] + p['NUM_STORE_CHANNELS']
            self.assertEqual(len(result['counters']), 21 + 8 * h + h + 3, name)
            self.assertEqual(result['counters']['0x93'], 'dma_ingress_beats')
            self.assertEqual(result['counters']['0x94'], 'dma_egress_beats')
            self.assertEqual(result['ports']['descriptor']['width'],
                             result['configuration_fields']['descriptor']['bits'])
