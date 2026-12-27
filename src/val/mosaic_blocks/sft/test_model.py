"""Focused standalone Python checks for packaging, exactness and profile guards."""
import unittest
from sft.model import Architecture, context, pack, rounded, FIELDS, required
from contract import DEFAULTS, profile, validate, connectivity


class ModelTests(unittest.TestCase):
    def setUp(self):self.p=profile(LUT_ADDRESS_WIDTH=2,LUT_BANKS=2,POLY_BANKS=2)

    def test_header_fields_do_not_overlap(self):
        used=set()
        for offset,width in FIELDS.values():
            bits=set(range(offset,offset+width))
            self.assertFalse(used & bits)
            self.assertLessEqual(offset+width,512)
            used |= bits

    def test_pack_round_trip(self):
        c=context(self.p,operation=2,bank=1)
        value=pack(self.p,c)
        for name,(offset,width) in FIELDS.items():
            self.assertEqual(value >> offset & ((1 << width)-1),c[name] & ((1 << width)-1))

    def test_all_profiles_have_exact_sumsq(self):
        for fu in range(4):
            p=profile(FU_PROFILE=fu)
            self.assertEqual(validate(p),p)
            self.assertGreaterEqual(p['REDUCTION_ACC_WIDTH'],2*p['REDUCTION_ELEMENT_WIDTH']+p['MAX_REDUCTION_ELEMENTS'].bit_length())

    def test_queue_credits(self):
        with self.assertRaises(ValueError):validate(self.p | {'RESULT_QUEUE_DEPTH':1})

    def test_truncating_reduction_rejected(self):
        with self.assertRaises(ValueError):validate(self.p | {'REDUCTION_ACC_WIDTH':32})

    def test_missing_image_rejected(self):
        with self.assertRaises(ValueError):validate(self.p | {'CONFIG_WORD_COUNT':1})

    def test_unavailable_profiles_rejected(self):
        for key,value in [('SUPPORT_FP16',2),('SUPPORT_BF16',2),('SUPPORT_TRIG',2),
                          ('SYNC_PROFILE',3),('RDU_ALLOCATION',0x0404)]:
            with self.assertRaises(ValueError):validate(self.p | {key:value})

    def test_trig_quadrants_and_float_conversion(self):
        """Spec 7.5.7 phase reduction and 7.8.1 conversion around the polynomial."""
        from math import cos, pi, sin
        from sft.model import sine_coefficients
        p=self.p | {'SUPPORT_TRIG':1,'SUPPORT_FP16':1,'SUPPORT_BF16':1}
        degree,fit=sine_coefficients(p)
        f=p['INPUT_FRAC_BITS']
        for trig,function in ((1,sin),(2,cos)):
            c=context(p,operation=3,trig=trig,degree=degree,signed_data=1,rounding=1,
                      x_min=0,x_max=1 << f)
            c['coefficients']=[fit]*p['POLY_BANKS']
            for phase in range(-(1 << f),2 << f,7):
                data=Architecture(p).evaluate(c,{0:(phase % (1 << 64),0)},True,0)['data']
                value=(data-(1 << 64) if data >> 63 else data)/(1 << f)
                self.assertLess(abs(value-function(2*pi*phase/(1 << f))),0.01,(trig,phase))
        # FP16 1.5 in, identity polynomial (x), FP16 out with OUTPUT_FRAC_BITS scaling.
        identity=[[0,1 << f]+[0]*(p['POLY_MAX_DEGREE']-1)]*p['POLY_BANKS']
        c=context(p,operation=3,degree=1,signed_data=1,rounding=1,input_float=1,output_float=1)
        c['coefficients']=identity
        result=Architecture(p).evaluate(c,{0:(0x3e00,0)},True,0)
        expected=round(1.5*(1 << f))/(1 << p['OUTPUT_FRAC_BITS'])
        import struct
        self.assertEqual(result['data'],struct.unpack('<H',struct.pack('<e',expected))[0])
        nan=Architecture(p).evaluate(c,{0:(0x7e00,0)},True,0)
        self.assertEqual((nan['data'],nan['flags']),(0,0x1001))

    def test_connectivity_feature_removal(self):
        self.assertNotIn('rf_a',connectivity(self.p | {'BYPASS_PROFILE':0})['operand_a'])
        self.assertNotIn('previous',connectivity(self.p)['operand_a'])
        self.assertIn('previous',connectivity(self.p | {'BYPASS_PROFILE':2})['operand_a'])

    def test_rounding_negative_ties(self):
        for value,expected in [(5,2),(7,4),(-5,-2),(-7,-4)]:
            self.assertEqual(rounded(value,1,True)[0],expected)

    def test_unsigned_sumsq_full_range(self):
        m=Architecture(self.p)
        c=context(self.p,operation=7,reduction=1)
        payload=(1 << 64)-1
        result=m.evaluate(c,{0:(payload,0)},True,0)
        self.assertEqual(result['data'],4*65535**2)

    def test_persistent_sumsq(self):
        m=Architecture(self.p)
        c=context(self.p,operation=7,reduction=1,dynamic_phase=1)
        payload=sum((i+1) << (16*i) for i in range(4))
        m.evaluate(c,{0:(payload,0)},True,2 << 32)
        result=m.evaluate(c,{0:(payload,0)},True,4 << 32)
        self.assertEqual((result['data'],result['count']),(60,8))

    def test_false_has_no_local_effects(self):
        m=Architecture(self.p)
        result=m.evaluate(context(self.p,write_rf=1,write_acc=1),{},False,0)
        self.assertTrue(result['suppress'])
        self.assertEqual(m.rf,{})
        self.assertIsNone(m.accumulator)

    def test_unused_scalar_operand_is_not_consumed(self):
        self.assertEqual(required(context(self.p,opcode=17,source_a=0,source_b=1)),[1])
        self.assertEqual(required(context(self.p,opcode=16,source_a=0,source_b=1)),[0])

    def test_rtl_parameter_defaults(self):
        from pathlib import Path
        import re
        source=(Path(__file__).resolve().parents[3]/'rtl/mosaic_blocks/sft.sv').read_text()
        declarations={key:int(value) for key,value in re.findall(
            r'^    parameter (\w+) = (\d+),',source,re.M)}
        for key,value in declarations.items():self.assertEqual(DEFAULTS[key],value,key)

    def test_public_ports_match_shell_contract(self):
        from pathlib import Path
        import re
        from contract import PORTS
        source=(Path(__file__).resolve().parents[3]/'rtl/mosaic_blocks/sft.sv').read_text()
        header=source.split(') (',1)[1].split(');',1)[0]
        names=re.findall(r'(?:input|output)\s+(?:logic|wire)\s+(?:\[[^\]]+\]\s+)?(\w+)',header)
        self.assertEqual(set(names),set(PORTS))

    def test_minimal_has_no_coefficient_image(self):
        from contract import package_words
        p=profile(FU_PROFILE=0,LUT_ADDRESS_WIDTH=1,OUTPUT_WIDTH=8)
        self.assertEqual(p['CONFIG_WORD_COUNT'],package_words(p))
        self.assertEqual(p['CONFIG_WORD_COUNT'],9)

    def test_generated_profile_is_reproducible(self):
        import tempfile
        from pathlib import Path
        import importlib.util
        path=Path(__file__).resolve().parents[3]/'gen/sft/generate.py'
        spec=importlib.util.spec_from_file_location('sft_generate',path)
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temporary:
            out=Path(temporary)/'profile.json'
            a=module.generate(self.p,out)
            b=module.generate(self.p,out)
            self.assertEqual(a,b)
            self.assertNotIn('reciprocal',a['fu_inventory'])

    def test_contract_covers_spec_6_12(self):
        import tempfile
        from pathlib import Path
        import importlib.util
        path=Path(__file__).resolve().parents[3]/'gen/sft/generate.py'
        spec=importlib.util.spec_from_file_location('sft_generate',path)
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        items=('tile_class','supported_operations','fu_inventory','formats','timing','storage',
               'connectivity','result_destinations','ports','synchronization','context_fields',
               'low_power','counters','characterization','reference_model',
               'legal_configuration','parameters','verification')
        for fu_profile in range(4):
            with tempfile.TemporaryDirectory() as temporary:
                result=module.generate(profile(FU_PROFILE=fu_profile),Path(temporary)/'p.json')
            for item in items:self.assertIn(item,result)
            self.assertEqual(result['tile_class'],'SFT')
            self.assertEqual(len(result['counters']),32)
            self.assertEqual(result['counters']['0x99'],'table_lookups')
            self.assertEqual(result['counters']['0x9a'],'polynomial_steps')
            self.assertEqual(len(result['supported_operations']),(5,7,9,10)[fu_profile])
