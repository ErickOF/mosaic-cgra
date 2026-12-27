"""Publish the machine-readable BCT tile contract (spec 6.12) for one profile.

The contract is derived from the same Python definitions the BCT validation uses
(parameter defaults, context layout, source indexes, datatype legality and the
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
from bct.defaults import DEFAULTS, PORTS, resolve  # noqa: E402
from bct.dependencies import DEPENDENCIES  # noqa: E402
from bct.model import (FORMAT_NAMES, FLOAT_GEOMETRY, SUBWORD_BITS, extension_legal,  # noqa: E402
                       format_legal, layout, sources)

ALU_OPS = ('ADD', 'SUB', 'AND', 'OR', 'XOR', 'NOT', 'SLL', 'SRL', 'SRA', 'EQ', 'NE', 'LT',
           'LE', 'GT', 'GE', 'SELECT', 'PASS_A', 'PASS_B', 'MIN', 'MAX')
EXTENSION_OPS = ('ABS', 'NEG', 'CLZ', 'POPCOUNT', 'BIT_EXTRACT', 'BIT_INSERT', 'CLAMP',
                 'SELECT_LT', 'SHIFT_ADD', 'ADD_LT', 'ADD_NE', 'ROUND_SHIFT')
BASE_COUNTERS = ('issue', 'commit', 'alu_or_extension_issue', 'multiply_issue', 'mac_issue',
                 'rf_reads', 'rf_write', 'invalid_rf_live_in', 'predicate_reads',
                 'predicate_write', 'false_suppression', 'false_token', 'bypass_use',
                 'bypass_capture', 'rdu_advance', 'rdu_wait', 'elastic_join_wait',
                 'input_stall', 'output_stall', 'activation', 'advance', 'overflow',
                 'saturation_or_fp_invalid', 'noncanonical', 'error_cycles', 'idle_cycles',
                 'clock_enabled_cycles', 'clock_disabled_cycles', 'input_transfers',
                 'output_copies', 'predicate_outputs', 'completed_residency')
EXTENDED_COUNTERS = ('compare_issue', 'shift_issue', 'select_issue', 'extension_issue',
                     'minmax_issue', 'int8_issue', 'int16_issue', 'int32_issue',
                     'int4x_issue', 'fp16_issue', 'bf16_issue', 'precision_gated_issue',
                     'fp_invalid', 'fp_overflow', 'fp_underflow', 'fp_inexact',
                     'add_sub_issue', 'logic_issue')


def source_names(p):
    s = sources(p)
    names = [f'input_{n}' for n in range(p['DATA_INPUT_PORTS'])] + ['rf_read_a', 'rf_read_b']
    names += [f'immediate_{n}' for n in range(p['IMMEDIATE_COUNT'])] + ['zero', 'one']
    names += [f'accumulator_{n}' for n in range(max(1, p['ACCUMULATOR_COUNT']))]
    names += ['bypass', 'previous_result', 'local_predicate']
    assert len(names) == s['predicate'] + 1
    return names


def edge_legal(p, source, operand):
    """Mirror of bct_body edge_legal: the generated sparse operand graph."""
    s = sources(p)
    if operand == 2 and p['FU_PROFILE'] != 2 and p['EXTENSION_PROFILE'] == 0:
        return source == s['zero']
    if s['accumulator'] <= source < s['bypass']:
        return p['FU_PROFILE'] == 2
    if source == s['predicate']:
        return p['BYPASS_PROFILE'] == 2
    if source in (s['bypass'], s['previous']):
        return p['BYPASS_PROFILE'] != 0 or p['FU_PROFILE'] == 2
    return True


def fu_inventory(p):
    sat = bool(p['SUPPORT_SATURATION'])
    alu_ops = ALU_OPS[:20 if p['SUPPORT_MINMAX'] else 18]
    fus = [dict(id='alu', fu=0, unit='scalar_alu', operations=list(alu_ops), inputs=['A', 'B'],
                outputs=['data', 'flags'], latency=p['ALU_LATENCY'], initiation_interval=1,
                pipeline='combinational FU plus configured enabled stages',
                saturation=['ADD', 'SUB'] if sat else [], rounding='not applicable',
                exceptions=['signed overflow (optional trap)'])]
    if p['FU_PROFILE'] >= 1:
        fus.append(dict(id='multiplier', fu=1, unit='multiplier', operations=['MUL'],
            inputs=['A', 'B'], outputs=['data'], latency=p['MULTIPLY_LATENCY'],
            initiation_interval=1, operand_width=p['MULTIPLY_OPERAND_WIDTH'],
            product='exact, extended to DATA_WIDTH', saturation=[], rounding='exact'))
    if p['FU_PROFILE'] == 2:
        fus.append(dict(id='mac', fu=2, unit='mac', operations=['MAC'],
            inputs=['A', 'B', 'C (accumulator)'], outputs=['data', 'flags'],
            latency=p['MAC_LATENCY'], initiation_interval=1,
            accumulation_width=p['DATA_WIDTH'], saturation=['MAC'] if sat else [],
            exceptions=['signed overflow', 'unsigned carry']))
    if p['EXTENSION_PROFILE']:
        ops = [EXTENSION_OPS[n] for n in range(12) if extension_legal(p, n)]
        fus.append(dict(id='scalar_extension', fu=3, unit='scalar_extension', operations=ops,
            inputs=['A', 'B', 'C'], outputs=['data', 'flags'], latency=p['ALU_LATENCY'],
            initiation_interval=1, saturation=[o for o in ('ABS', 'NEG', 'ADD_LT', 'ADD_NE')
                                               if o in ops] if sat else [],
            rounding='ROUND_SHIFT: round half up'))
    supported = p['SUPPORTED_FORMATS']
    if supported >> 4 & 1 and p['FU_PROFILE']:
        fus.append(dict(id='packed_int4_dot', unit='dot_product', fu=[1, 2][:p['FU_PROFILE']],
            operations=['DOT4 (multiply)'] + (['DOT4_ACC (MAC)'] if p['FU_PROFILE'] == 2 else []),
            lanes=p['DATA_WIDTH'] // 4, latency={'multiply': p['MULTIPLY_LATENCY'],
                                                 'mac': p['MAC_LATENCY']},
            initiation_interval=1))
    for fmt in (5, 6):
        if supported >> fmt & 1:
            e, f = FLOAT_GEOMETRY[fmt]
            fus.append(dict(id=f'{FORMAT_NAMES[fmt]}_multiplier', unit='fp_multiplier', fu=1,
                operations=['FMUL'], exponent_bits=e, mantissa_bits=f,
                latency=p['MULTIPLY_LATENCY'], initiation_interval=1,
                rounding='round to nearest, ties to even', subnormals='supported',
                nan='canonical quiet NaN',
                exceptions=['invalid', 'overflow', 'underflow (tininess before rounding)',
                            'inexact'],
                flag_map=['nan', 'zero', 'negative', 'inexact', 'underflow', 'overflow',
                          'invalid']))
    return fus


def datatypes(p):
    result = []
    for fmt, name in enumerate(FORMAT_NAMES):
        if not p['SUPPORTED_FORMATS'] >> fmt & 1:
            continue
        legal = sorted({fu for fu in range(4) for sa in (0, 1) for sb in (0, 1)
                        if format_legal(p, dict(format=fmt, fu=fu, signed_a=sa, signed_b=sb))
                        and (fu <= p['FU_PROFILE'] or (fu == 3 and p['EXTENSION_PROFILE']))})
        entry = dict(encoding=fmt, name=name, legal_fus=legal)
        if fmt == 0:
            entry['interpretation'] = f"{p['DATA_WIDTH']}-bit integer, signedness per operand"
        elif fmt in SUBWORD_BITS:
            k = SUBWORD_BITS[fmt]
            entry['interpretation'] = (
                'native datapath' if k >= p['DATA_WIDTH'] else
                f'low {k} bits, executed on {k}-bit units; result extended by signed_a')
            entry['precision_gating'] = k < p['DATA_WIDTH']
        elif fmt == 4:
            entry['interpretation'] = (f"{p['DATA_WIDTH'] // 4} packed INT4 lanes; dot product, "
                                       'common signedness')
        else:
            entry['interpretation'] = 'IEEE binary16-class word in operand bits [15:0]'
        result.append(entry)
    return result


def contract(overrides):
    p = resolve(overrides)
    p.setdefault('INPUT_ELASTIC_MASK', (1 << p['DATA_INPUT_PORTS']) - 1)
    p.setdefault('OUTPUT_ELASTIC_MASK', (1 << p['DATA_OUTPUT_PORTS']) - 1)
    names = source_names(p)
    graph = {operand: [names[n] for n in range(len(names)) if edge_legal(p, n, i)]
             for i, operand in enumerate(('A', 'B', 'C'))}
    fields = layout(p)
    result = dict(
        schema='mosaic-bct-contract-v1', tile_class='BCT', tile_id=p['TILE_ID'],
        variant=('BCT-A', 'BCT-M', 'BCT-MAC')[p['FU_PROFILE']], parameters=p,
        fu_inventory=fu_inventory(p), datatypes=datatypes(p),
        storage=dict(
            register_file=dict(depth=p['RF_DEPTH'], width=p['DATA_WIDTH'],
                logical_read_ports=2, logical_write_ports=1,
                physical_read_ports=p['RF_READ_PORTS'], physical_write_ports=p['RF_WRITE_PORTS'],
                read_during_write='no forwarding; dependent reads interlock until commit',
                reset='payload not reset; validity cleared', protection=p['RF_PROTECTION'],
                organization=('multi_ported', 'banked', 'replicated',
                    'synchronous_read')[p['RF_ORGANIZATION']],
                read_latency_cycles=1 if p['RF_ORGANIZATION'] == 3 else 0,
                banks=p['RF_BANKS'] if p['RF_ORGANIZATION'] == 1 else 1,
                access_constraints=('operands read through RF0 and RF1 must name the same register '
                    'or registers in different banks (register % banks); a conflicting context is '
                    'rejected at validation') if p['RF_ORGANIZATION'] == 1 else
                    ('registered read ports: issue stalls one cycle after an RF read address or '
                     'enable changes; a same-cycle write is forwarded write-first')
                    if p['RF_ORGANIZATION'] == 3 else 'none'),
            predicates=dict(depth=p['PREDICATE_DEPTH']),
            accumulators=dict(count=p['ACCUMULATOR_COUNT'] if p['FU_PROFILE'] == 2 else 0),
            immediates=p['IMMEDIATE_COUNT'], context_depth=p['CONTEXT_DEPTH'],
            result_queue_depth=p['RESULT_QUEUE_DEPTH']),
        operand_sources=dict(indexes=names, legal=graph),
        result_destinations=['output ports (mask)', 'rf write', 'local predicate',
                             'predicate output', 'accumulator', 'bypass register'],
        ports={name: dict(direction=d, width=w) for name, (d, w) in PORTS.items()},
        synchronization=dict(
            profile=('none (scheduled)', 'shared RDU', 'elastic FIFO join')[p['SYNC_PROFILE']],
            rdu_total_entries=p['RDU_TOTAL_DELAY_ENTRIES'],
            input_fifo_depth=p['INPUT_FIFO_DEPTH'],
            delay_per_context=True),
        context_fields={name: dict(offset=o, width=w) for name, (o, w) in fields.items() if w},
        context_bits=sum(w for _, w in fields.values()),
        context_image_bits=p['CONFIG_DATA_WIDTH'] * p['CONFIG_WORD_COUNT'],
        timing=dict(
            issue_to_commit=('FU latency + registered bypass stage (if selected; with REGISTER_BYPASS=2 the '
                             'per-context bypass_registered bit selects it) + 1'),
            latency={'alu': p['ALU_LATENCY'], 'multiply': p['MULTIPLY_LATENCY'],
                     'mac': p['MAC_LATENCY'], 'extension': p['ALU_LATENCY']},
            initiation_interval=1, precision_dependent_latency=False,
            context_switch='drains old operations and outputs before activation'),
        low_power=dict(
            clock_gating='shell body/monitor clock enables; enabled pipeline records',
            operand_isolation='every FU input cone is isolated when not selected',
            precision_gating='INTk subword units receive only the live k bits'
                             if any(p['SUPPORTED_FORMATS'] >> f & 1 and SUBWORD_BITS[f] <
                                    p['DATA_WIDTH'] for f in SUBWORD_BITS) else 'not configured',
            writeback_gating='false predicates suppress RF/predicate/accumulator/bypass writes'),
        counters=dict(base={f'0x{0x80 + n:02x}': name for n, name in enumerate(BASE_COUNTERS)},
                      extended={f'0x{0xa0 + n:02x}': name
                                for n, name in enumerate(EXTENDED_COUNTERS)}
                      if p['EXTENDED_COUNTERS'] else {}),
        legal_configuration=[
            'schema == 1 and unused image bits above the context are zero',
            'fu present in the profile; opcode legal for that FU',
            'format supported by SUPPORTED_FORMATS and implemented by the FU (spec 6.5.2)',
            'saturation only on saturable operations when SUPPORT_SATURATION',
            'operand sources inside the generated graph; RF/predicate/accumulator indexes in range',
            'required and invalidated live-in masks disjoint',
            'MAC feedback signedness/saturation compatible with stored accumulator type',
            'delays within RDU capacity (RDU profile) or zero otherwise',
            'terminal and automatic advance not combined; next context in range'],
        reference_model='src/val/mosaic_blocks/bct/model.py',
        rtl_generation=dict(top='src/rtl/mosaic_blocks/bct.sv',
                            sources=[f'src/rtl/{n}.sv' for n in DEPENDENCIES]),
        verification=dict(regression='make bct-regression',
                          unit_regressions=['make scalar-alu-regression',
                                            'make scalar-extension-regression',
                                            'make fp-multiplier-regression']),
        characterization=dict(area='NOT_RUN', timing='NOT_RUN', power='NOT_RUN',
                              synthesis='Design Compiler (deferred)'))
    fus = annotate(result['fu_inventory'])
    result['timing_classes'] = summary(**{fu['id']: fu['timing_class'] for fu in fus},
        sync_wait='CE' if p['SYNC_PROFILE'] == 2 else 'C0')
    # Spec 8.10.1 RDU capacity per operand and spec 8.7.1 FIFO attributes.
    result['synchronization']['rdu'] = rdu_allocation(p, p['DATA_INPUT_PORTS'])
    result['reliability'] = reliability(p)
    result['buffers'] = [*shell_buffers(p),
        tile_queue(p['INPUT_FIFO_DEPTH'] if p['SYNC_PROFILE'] == 2 else 0, p['DATA_WIDTH'],
                   p['DATA_METADATA_WIDTH'], protection=p['CONTROL_PROTECTION'],
                   name='elastic operand FIFO (per input)'),
        tile_queue(p['RESULT_QUEUE_DEPTH'], p['DATA_WIDTH'], p['DATA_METADATA_WIDTH'],
                   protection=p['CONTROL_PROTECTION'], name='result queue')]
    result['rtl_sha256'] = {
        str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in [*(ROOT / f'src/rtl/{n}.sv' for n in DEPENDENCIES),
                     ROOT / 'src/rtl/mosaic_blocks/bct.sv']}
    result['contract_sha256'] = hashlib.sha256(
        json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result


PRESETS = {
    'default': {},
    'formats_all': dict(SUPPORTED_FORMATS=0x7f, FU_PROFILE=2, EXTENSION_PROFILE=3,
                        EXTENDED_COUNTERS=1),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preset', choices=PRESETS, default='default')
    parser.add_argument('--set', action='append', default=[], metavar='NAME=VALUE',
                        help='override one BCT parameter (repeatable)')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    overrides = dict(PRESETS[args.preset])
    for item in args.set:
        name, value = item.split('=', 1)
        if name not in DEFAULTS:
            parser.error(f'unknown BCT parameter {name}')
        overrides[name] = int(value, 0)
    output = args.output or Path(__file__).with_name('generated') / f'{args.preset}.json'
    result = contract(overrides)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + '\n')
    print('Generated', output, result['contract_sha256'])


if __name__ == '__main__':
    main()
