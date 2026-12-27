"""Publish the machine-readable VCT tile contract (spec 6.12) for one profile.

The contract is derived from the Python definitions the VCT validation uses
(parameter defaults, context layout, source indexes, precision legality and the
reference model), so the mapper, simulator and testbench read one description.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'src/val/mosaic_blocks'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timing_classes import annotate, summary  # noqa: E402
from buffer_attributes import basic_fifo, rdu_allocation, reliability, shell_buffers, tile_queue  # noqa: E402,F401
from vct.defaults import DEFAULTS  # noqa: E402
from vct.dependencies import DEPENDENCIES  # noqa: E402
from vct.model import PRECISION_NAMES, layout, precision_bits, sources  # noqa: E402

LANE_OPS = ('ADD', 'SUB', 'AND', 'OR', 'XOR', 'NOT', 'SLL', 'SRL', 'SRA', 'EQ', 'NE', 'LT',
            'LE', 'GT', 'GE', 'SELECT', 'PASS_A', 'PASS_B', 'MIN', 'MAX', 'MUL', 'MAC')
REDUCTION_OPS = ('SUM', 'MIN', 'MAX', 'AND', 'OR')
FP32_OPS = ('FADD', 'FSUB', 'FMUL', 'FMAC', 'FMIN', 'FMAX', 'FNEG', 'FABS', 'I2F', 'F2I', 'FSUM',
            'FDOT')
MX_FORMATS = ('MXFP8_E4M3', 'MXFP8_E5M2', 'MXFP6_E3M2', 'MXFP6_E2M3', 'MXFP4_E2M1', 'MXINT8')
COMPLEX_OPS = ('CADD', 'CSUB', 'CMUL', 'CMULC', 'CMAC', 'CABSQ', 'CCONJ')
EXTENSION_OPS = ('SUMSQ', 'ARGMAX', 'ARGMIN', 'POPCOUNT', 'PREFIX', 'PERMUTE', 'COMPRESS',
                 'EXPAND', 'NARROW')
FORMATS = ('element_vector', 'product_vector', 'accumulator_vector', 'scalar_element',
           'scalar_accumulator')
COUNTERS = ('issue', 'commit', 'active_lanes', 'masked_lanes', 'vector_lane_ops', 'multiply',
            'mac', 'reductions', 'dot_products', 'vrf_slice_reads', 'vrf_slice_writes',
            'missing_source', 'predicated_issue', 'predicate_writes', 'empty_mask_issue',
            'vector_accumulator_writes', 'scalar_accumulator_writes', 'bypass_writes',
            'broadcast', 'extract', 'rdu_advance', 'input_stall', 'output_stall',
            'context_change', 'advance', 'overflow', 'saturation', 'format_error',
            'corrected_state', 'error_cycles', 'idle_cycles', 'completed_cycles')


def params(overrides):
    p = DEFAULTS | overrides
    p.setdefault('INPUT_ELASTIC_MASK', (1 << p['DATA_INPUT_PORTS']) - 1)
    p.setdefault('OUTPUT_ELASTIC_MASK', (1 << p['DATA_OUTPUT_PORTS']) - 1)
    return p


def source_names(p):
    s = sources(p)
    names = [f'input_{n}' for n in range(p['DATA_INPUT_PORTS'])]
    names += ['vrf_read_a', 'vrf_read_b', 'immediate', 'zero', 'vector_accumulator',
              'scalar_accumulator', 'bypass', 'previous_result']
    assert len(names) == s['previous'] + 1
    return names


def edge_legal(p, source, operand):
    """Mirror of vct_body edge_legal: the generated sparse operand graph."""
    s, ni = sources(p), p['DATA_INPUT_PORTS']
    if source == s['sacc'] and p['FU_PROFILE'] == 0 and not p['VECTOR_EXTENSION_PROFILE'] & 1:
        return False
    if p['BYPASS_PROFILE'] == 0 and (source in (s['rf'], s['rf'] + 1) or
                                     source == s['sacc'] and operand != 2):
        return False
    if operand == 2:
        return source in (s['vacc'], s['sacc'], s['zero']) or (
            p['BYPASS_PROFILE'] == 2 and source < ni)
    if source == s['rf']:
        return operand == 0
    if source == s['rf'] + 1:
        return operand == 1
    if source == s['sacc']:
        return p['BYPASS_PROFILE'] == 2
    return True


def fu_inventory(p):
    sat = bool(p['SUPPORT_SATURATION'])
    lane = [op for n, op in enumerate(LANE_OPS)
            if not (n in (18, 19) and not p['SUPPORT_MINMAX'] or n == 20 and not p['SUPPORT_MUL']
                    or n == 21 and not p['SUPPORT_MAC'])]
    fus = [dict(id='vector_lane', fu=0, unit='vector_lane', instances=p['NUM_LANES'],
                operations=lane, latency=dict(alu=p['LANE_LATENCY'], mul=p['MUL_LATENCY'],
                                              mac=p['MAC_LATENCY']),
                initiation_interval=1, saturation=['ADD', 'SUB', 'MAC'] if sat else [],
                result_formats={'ADD..MAX': 'element_vector', 'MUL': 'product_vector',
                                'MAC': 'accumulator_vector'})]
    if p['FU_PROFILE']:
        fus.append(dict(id='vector_reduction', fu=1, unit='vector_reduction',
            operations=[o for n, o in enumerate(REDUCTION_OPS)
                        if n not in (1, 2) or p['SUPPORT_MINMAX']],
            latency=p['REDUCTION_LATENCY'], initiation_interval=1,
            accumulate='optional scalar accumulator feedback'))
    if p['FU_PROFILE'] == 2:
        fp = {1: 'DOT_FP16', 2: 'DOT_BF16'}
        fus.append(dict(id='dot_product', fu=2, unit='dot_product',
                        operations=['DOT'] + [fp[op] for op in (1, 2)
                                              if p['SUPPORT_FP_DOT'] >> (op - 1) & 1],
                        terms=p['NUM_LANES'], latency=p['DOT_LATENCY'], initiation_interval=1,
                        **({'floating_point': dict(
                            opcodes={'1': 'FP16', '2': 'BF16'}, result='IEEE 754 binary32 in '
                            'the low 32 accumulator bits', unit='fp_dot_product',
                            rounding='each product and each addition to nearest, ties to even',
                            order='accumulator (or -0), then active lanes by index',
                            nan='canonical quiet NaN 0x7fc00000',
                            flags='overflow or invalid set the overflow flag; no saturation',
                            precision='native contexts only')}
                           if p['SUPPORT_FP_DOT'] else {})))
    if p['SUPPORT_BROADCAST']:
        fus.append(dict(id='broadcast', fu=3, operations=['BROADCAST'], latency=0,
                        initiation_interval=1))
    if p['SUPPORT_LANE_SELECT']:
        fus.append(dict(id='extract', fu=4, operations=['EXTRACT'], latency=0,
                        initiation_interval=1))
    fus.append(dict(id='pass', fu=5, operations=['PASS'], latency=0, initiation_interval=1))
    if p['SUPPORT_REQUANT']:
        fus.append(dict(id='requant', fu=7, unit='vector_requant', spec='12.14.1, 12.14.2',
            operations=['REQUANT'], latency=0, initiation_interval=1,
            operands=dict(a='accumulator vector (signed per signed_mode)',
                          b='element vector of unsigned per-channel scales',
                          zero_point='context immediate, one element lane per channel'),
            shift='opcode (right shift, 0 to min(31, ACC_WIDTH + ELEMENT_WIDTH - 1))',
            semantics='y = ((acc * scale + 2^(shift-1)) >> shift) + zero_point, then saturate '
                      '(saturate) or wrap to ELEMENT_WIDTH; rounding to nearest, ties toward '
                      '+infinity; shift 0 skips rounding',
            result='element vector', flags='overflow when y does not fit, saturated when '
                                           'clamped'))
    if p['SUPPORT_FP32']:
        fus.append(dict(id='vector_fp32', fu=6, unit='vector_fp32',
            spec='7.4.2 element arithmetic at binary32, kernel catalog (scientific)',
            operations={n: o for n, o in enumerate(FP32_OPS, 16)}, latency=0,
            initiation_interval=1,
            operands=dict(a='element vector of binary32', b='element vector (binary operations, '
                          'FDOT)', c='element vector addend (FMAC)'),
            result_formats={'FADD..FABS, I2F, F2I': 'element_vector',
                            'FSUM, FDOT': 'scalar_element (binary32)'},
            rounding='round to nearest, ties to even; subnormals kept; FMAC rounds the product '
                     'first (not fused)',
            nan='canonical quiet NaN 0x7fc00000; FMIN/FMAX return the other operand for one NaN',
            order='FSUM and FDOT: active lanes by index starting at -0',
            conversions='I2F signed or unsigned per signed_mode; F2I nearest even, saturating, '
                        'NaN gives 0',
            flags='overflow or invalid set the overflow flag of the lane (all active lanes for '
                  'FSUM and FDOT); no saturation, no accumulate',
            requires='ELEMENT_WIDTH = 32, ACC_WIDTH >= 32'))
    if p['SUPPORT_MX']:
        fus.append(dict(id='vector_mx', fu=2, unit='vector_mx',
            spec='12.x microscaling block formats (OCP MX), kernel catalog (low precision)',
            operations={n: f'DOT_{f}' for n, f in enumerate(MX_FORMATS, 3)}, latency=0,
            initiation_interval=1,
            elements='8-bit lanes: one element in the low bits of ELEMENT_WIDTH (FP6 and FP4 '
                     'zero-extended), vectors on operands A and B',
            scales='one E8M0 scale per operand, constant for the context: immediate[7:0] for A, '
                   'immediate[15:8] for B; 255 is NaN',
            semantics='sum of a * b * 2^(sa + sb - 254) over the active lanes, each product exact '
                      'and rounded once to binary32, sum in lane order starting at the '
                      'accumulator or -0',
            result='scalar accumulator, binary32 in the low 32 bits (accumulate through SACC)',
            rounding='round to nearest, ties to even; subnormals kept; canonical NaN 0x7fc00000',
            flags='overflow or invalid (infinity times zero, infinity minus infinity) set the '
                  'overflow flag of the active lanes',
            requires='dot product FU, ELEMENT_WIDTH >= 8, ACC_WIDTH >= 32'))
    if p['SUPPORT_COMPLEX']:
        fus.append(dict(id='vector_complex', fu=6, unit='vector_complex',
            spec='7.4.2 element arithmetic on complex elements, kernel catalog (signal processing)',
            operations={n: o for n, o in enumerate(COMPLEX_OPS, 9)}, latency=0,
            initiation_interval=1,
            element='{imaginary, real} signed halves of ELEMENT_WIDTH / 2 bits; the fixed-point '
                    'format is the program\'s',
            operands=dict(a='element vector', b='element vector (all but CABSQ and CCONJ)',
                          c='element vector addend (CMAC)'),
            shift='context immediate[4:0], at most ELEMENT_WIDTH; products are exact and rounded '
                  'half up after the shift (CMUL, CMULC, CMAC, CABSQ)',
            semantics={'CMUL': '(a * b) >> shift', 'CMULC': '(a * conj(b)) >> shift',
                       'CMAC': '((a * b) >> shift) + c', 'CABSQ': 're = (ar^2 + ai^2) >> shift, '
                       'im = 0', 'CADD/CSUB': 'component-wise', 'CCONJ': '(ar, -ai)'},
            result_formats={'all': 'element_vector'},
            flags='overflow when a component leaves the signed half range; saturated when '
                  'clamped (saturate), otherwise the low bits are kept',
            requires='even ELEMENT_WIDTH >= 4; no accumulate'))
    profile = p['VECTOR_EXTENSION_PROFILE']
    if profile:
        operations = {n: o for n, o in enumerate(EXTENSION_OPS)
                      if profile >> (0 if n <= 3 else 1) & 1}
        fus.append(dict(id='vector_extension', fu=6, unit='vector_extension',
            spec='7.4.2 rearrangement, 7.4.4 extended reductions',
            operations=operations, latency=0, initiation_interval=1,
            result_formats={'SUMSQ/POPCOUNT': 'scalar_accumulator',
                            'ARGMAX/ARGMIN': 'scalar_element (lane index)',
                            'PREFIX..NARROW': 'element_vector'},
            accumulate='SUMSQ and POPCOUNT: optional scalar accumulator feedback',
            saturation=['SUMSQ', 'POPCOUNT', 'PREFIX', 'NARROW'] if sat else [],
            masking='inactive source lanes read as zero; COMPRESS results occupy the lowest '
                    'popcount(mask) lanes and carry that output mask',
            errors='ARGMAX/ARGMIN with an empty mask and PERMUTE indexes >= NUM_LANES stop '
                   'with VCT_ERR_EMPTY (0x83)'))
    return fus


def datatypes(p):
    result = []
    for mode, name in enumerate(PRECISION_NAMES):
        if not p['SUPPORTED_PRECISIONS'] >> mode & 1:
            continue
        k = precision_bits(p, mode)
        entry = dict(encoding=mode, name=name, element_bits=k,
                     signedness='per context (signed_mode)',
                     legal_fus=['vector_lane'] + (['vector_reduction'] if p['FU_PROFILE'] else [])
                     + (['dot_product'] if p['FU_PROFILE'] == 2 else []))
        if mode:
            entry.update(excluded_operations=['SLL', 'SRL', 'SRA', 'BROADCAST', 'EXTRACT',
                                              'PASS'],
                         semantics=f'exact {k}-bit operation, result extended to '
                                   f"{p['ELEMENT_WIDTH']} bits",
                         precision_gating=f"upper {p['ELEMENT_WIDTH'] - k} bits of each element "
                                          'operand held at the extension value')
        else:
            entry['legal_fus'] += [f['id'] for f in fu_inventory(p)
                                   if f['fu'] >= 3]
        result.append(entry)
    return result


def contract(overrides):
    p = params(overrides)
    names = source_names(p)
    graph = {operand: [names[n] for n in range(len(names)) if edge_legal(p, n, i)]
             for i, operand in enumerate(('A', 'B', 'C'))}
    fields = layout(p)
    ln, el, aw = p['NUM_LANES'], p['ELEMENT_WIDTH'], p['ACC_WIDTH']
    data_width = ln * aw
    result = dict(
        schema='mosaic-vct-contract-v1', tile_class='VCT', tile_id=p['TILE_ID'],
        variant=('VCT-L', 'VCT-R', 'VCT-D')[p['FU_PROFILE']], parameters=p,
        fu_inventory=fu_inventory(p), datatypes=datatypes(p),
        element_formats={n: f for n, f in enumerate(FORMATS)},
        storage=dict(
            vector_register_file=dict(depth=p['VRF_DEPTH'], width=data_width,
                write_slice_width=p['WRITE_SLICE_WIDTH'], logical_read_ports=2,
                logical_write_ports=1, physical_read_ports=p['VRF_READ_PORTS'],
                physical_write_ports=p['VRF_WRITE_PORTS'],
                read_during_write='slice validity interlocks until commit',
                reset='payload not reset; slice validity cleared',
                protection=p['VRF_PROTECTION']),
            predicates=dict(depth=p['PREDICATE_DEPTH'], width=ln),
            vector_accumulators=dict(depth=p['VECTOR_ACC_DEPTH'], width=data_width),
            scalar_accumulators=dict(depth=p['SCALAR_ACC_DEPTH'], width=aw),
            context_depth=p['CONTEXT_DEPTH'], result_queue_depth=p['RESULT_QUEUE_DEPTH']),
        operand_sources=dict(indexes=names, legal=graph),
        result_destinations=['output ports (mask)', 'vrf slices', 'predicate register',
                             'predicate output', 'execution mask', 'vector accumulator',
                             'scalar accumulator', 'bypass register'],
        ports=dict(
            data_in=dict(count=p['DATA_INPUT_PORTS'], width=data_width,
                         metadata=p['DATA_METADATA_WIDTH'], backpressure=True),
            data_out=dict(count=p['DATA_OUTPUT_PORTS'], width=data_width,
                          metadata=p['DATA_METADATA_WIDTH'], backpressure=True,
                          multicast='output_mask'),
            predicate_in=dict(count=p['PREDICATE_INPUT_PORTS'], width=ln),
            predicate_out=dict(count=p['PREDICATE_OUTPUT_PORTS'], width=ln),
            event_in=dict(count=p['EVENT_INPUT_PORTS'], width=p['EVENT_WIDTH']),
            event_out=dict(count=p['EVENT_OUTPUT_PORTS'], width=p['EVENT_WIDTH']),
            configuration=dict(width=p['CONFIG_DATA_WIDTH'], shared_with_data=False),
            routing='static, compiler-visible; multicast via output mask'),
        synchronization=dict(
            profile=('none (scheduled)', 'shared RDU', 'elastic FIFO join')[p['SYNC_PROFILE']],
            rdu_total_entries=p['RDU_TOTAL_DELAY_ENTRIES'], input_fifo_depth=p['INPUT_FIFO_DEPTH'],
            delay_per_context=True),
        execution_modes=['static spatial', 'spatial temporal'
                         if p['SUPPORT_SPATIAL_TEMPORAL'] else None, 'predicated',
                         'vector lane-masked', 'data-driven (elastic join)'
                         if p['SYNC_PROFILE'] == 2 else None],
        context_fields={name: dict(offset=o, width=w) for name, (o, w) in fields.items() if w},
        context_bits=sum(w for _, w in fields.values()),
        context_image_bits=p['CONFIG_DATA_WIDTH'] * p['CONFIG_WORD_COUNT'],
        timing=dict(
            issue_to_commit=('FU latency + registered bypass stage (if selected; with REGISTER_BYPASS=2 the '
                             'per-context bypass_registered bit selects it)'),
            latency={'lane': p['LANE_LATENCY'], 'multiply': p['MUL_LATENCY'],
                     'mac': p['MAC_LATENCY'], 'reduction': p['REDUCTION_LATENCY'],
                     'dot': p['DOT_LATENCY'], 'broadcast/extract/pass': 0,
                     **({'extension': 0} if p['VECTOR_EXTENSION_PROFILE'] else {})},
            initiation_interval=1, precision_dependent_latency=False,
            context_switch='drains outstanding results before activation'),
        low_power=dict(
            clock_gating='shell body/monitor clock enables; enabled pipeline records',
            operand_isolation='inactive input lanes isolated before shell buffering',
            lane_gating='lane_mask, metadata/tail/predicate masks disable lanes and writes',
            precision_gating='upper element slices held at the extension value in '
                             'reduced-precision contexts' if p['SUPPORTED_PRECISIONS'] != 1
                             else 'not configured',
            writeback_gating='false predicates and masked lanes suppress VRF slice, '
                             'predicate and accumulator writes'),
        counters={f'0x{0x80 + n:02x}': name for n, name in enumerate(COUNTERS)},
        legal_configuration=[
            'schema == 1 and unused image bits above the context are zero',
            'fu present in the profile; opcode legal for that FU',
            'operand/result formats consistent with the FU',
            'precision supported by SUPPORTED_PRECISIONS and defined for the operation '
            '(spec 6.5.2)',
            'operand sources inside the generated graph; VRF/predicate/accumulator indexes '
            'in range',
            'VRF write/read slice groups inside the accumulator lane',
            'required and invalidated live-in masks disjoint',
            'delays within RDU capacity (RDU profile) or zero otherwise'],
        reference_model='src/val/mosaic_blocks/vct/model.py',
        rtl_generation=dict(top='src/rtl/mosaic_blocks/vct.sv',
                            sources=[f'src/rtl/{n}.sv' for n in DEPENDENCIES]),
        verification=dict(regression='make vct-regression'),
        characterization=dict(area='NOT_RUN', timing='NOT_RUN', power='NOT_RUN',
                              synthesis='Design Compiler (deferred)'))
    result['execution_modes'] = [m for m in result['execution_modes'] if m]
    fus = annotate(result['fu_inventory'])
    result['timing_classes'] = summary(**{fu['id']: fu['timing_class'] for fu in fus})
    # Spec 8.10.1 RDU capacity per operand and spec 8.7.1 FIFO attributes.
    result['synchronization']['rdu'] = rdu_allocation(p, p['DATA_INPUT_PORTS'])
    width = p['NUM_LANES'] * p['ELEMENT_WIDTH']
    result['reliability'] = reliability(p)
    result['buffers'] = [*shell_buffers(p, width),
        tile_queue(p['INPUT_FIFO_DEPTH'] if p['SYNC_PROFILE'] == 2 else 0, width,
                   p['DATA_METADATA_WIDTH'], protection=p['CONTROL_PROTECTION'],
                   name='elastic operand FIFO (per input)'),
        tile_queue(1 if p['SYNC_PROFILE'] == 1 else 0, width, p['DATA_METADATA_WIDTH'],
                   protection=p['CONTROL_PROTECTION'], name='RDU holding slot (per input)'),
        tile_queue(p['RESULT_QUEUE_DEPTH'], width, p['DATA_METADATA_WIDTH'],
                   protection=p['CONTROL_PROTECTION'], name='result queue')]
    result['rtl_sha256'] = {
        str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in [*(ROOT / f'src/rtl/{n}.sv' for n in DEPENDENCIES),
                     ROOT / 'src/rtl/mosaic_blocks/vct.sv']}
    result['contract_sha256'] = hashlib.sha256(
        json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result


PRESETS = {
    'default': {},
    'precision_all': dict(SUPPORTED_PRECISIONS=7, FU_PROFILE=2),
    'extension_all': dict(VECTOR_EXTENSION_PROFILE=3, FU_PROFILE=2),
    'fp_dot': dict(SUPPORT_FP_DOT=3, FU_PROFILE=2, ELEMENT_WIDTH=16, ACC_WIDTH=64,
                   NUM_LANES=2),
    'requant': dict(SUPPORT_REQUANT=1),
    'fp32': dict(SUPPORT_FP32=1, ELEMENT_WIDTH=32, ACC_WIDTH=64, NUM_LANES=4),
    'complex': dict(SUPPORT_COMPLEX=1, ELEMENT_WIDTH=16, ACC_WIDTH=40, NUM_LANES=4),
    'mx': dict(SUPPORT_MX=1, FU_PROFILE=2, ELEMENT_WIDTH=8, ACC_WIDTH=32, NUM_LANES=4),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preset', choices=PRESETS, default='default')
    parser.add_argument('--set', action='append', default=[], metavar='NAME=VALUE',
                        help='override one VCT parameter (repeatable)')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    overrides = dict(PRESETS[args.preset])
    for item in args.set:
        name, value = item.split('=', 1)
        if name not in DEFAULTS:
            parser.error(f'unknown VCT parameter {name}')
        overrides[name] = int(value, 0)
    output = args.output or Path(__file__).with_name('generated') / f'{args.preset}.json'
    result = contract(overrides)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + '\n')
    print('Generated', output, result['contract_sha256'])


if __name__ == '__main__':
    main()
