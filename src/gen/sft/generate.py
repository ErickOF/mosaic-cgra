"""Publish a reproducible SFT profile, connectivity and numerical ABI description."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from timing_classes import annotate, summary  # noqa: E402
from buffer_attributes import basic_fifo, rdu_allocation, reliability, shell_buffers, tile_queue  # noqa: E402,F401
from contract import DEFAULTS, FIELDS, connectivity, profile, validate
from sft_sources import SOURCES

ROOT = Path(__file__).resolve().parents[3]
OPERATIONS = ('ALU', 'MULTIPLY', 'LUT', 'POLYNOMIAL', 'RECIPROCAL', 'RSQRT', 'EXP', 'REDUCE',
              'FORMAT', 'ACCUMULATOR')
FUNCTION_OPERATIONS = {10: 'LOG', 11: 'ERF', 12: 'ATAN2', 13: 'SIGMOID', 14: 'TANH', 15: 'SOFTMAX'}


def function_enabled(p, op):
    return bool(p['SUPPORT_SOFTMAX'] if op == 15 else p['SUPPORT_FUNCTIONS'] >> (op - 10) & 1)
COUNTERS = ('issue', 'retire', *(f'dispatch_{o.lower()}' for o in OPERATIONS),
            'output_stall', 'credit_stall', 'false_predicate', 'rf_write', 'accumulator_write',
            'reduction_update', 'programming_transfer', 'context_advance', 'corrected_state',
            'fatal_detection', 'idle_cycles', 'enabled_clock_cycles', 'numerical_error_commit',
            'table_lookups', 'polynomial_steps', 'newton_iterations',
            *(f'approximation_quality_{q}' for q in range(4)))


def baseline(p):
    """Spec 6.12 items that complete the local SFT ABI description."""
    ops = [0, 2, 7, 8, 9] + ([1, 3] if p['FU_PROFILE'] else []) + (
        [4, 5] if p['FU_PROFILE'] >= 2 else []) + ([6] if p['FU_PROFILE'] == 3 else [])
    assert len(COUNTERS) == 32
    return dict(
        tile_class='SFT', tile_id=p['TILE_ID'],
        variant=('SFT-min', 'SFT-balanced', 'SFT-norm', 'SFT-transformer')[p['FU_PROFILE']],
        supported_operations={str(n): OPERATIONS[n] for n in sorted(ops)},
        timing=dict(
            latency={'exact (ALU, MULTIPLY, REDUCE, FORMAT, ACCUMULATOR)':
                     '3 engine edges from empty-queue acceptance to commit',
                     'approximations (LUT, POLYNOMIAL, RECIPROCAL, RSQRT, EXP)':
                     '3 engine edges plus the native tagged request/result latency',
                     'pipeline_parameters': dict(
                         LUT_PIPELINE_DEPTH=p['LUT_PIPELINE_DEPTH'],
                         POLY_EVALUATION_ARCH=p['POLY_EVALUATION_ARCH'],
                         EXP_PIPELINE_DEPTH=p['EXP_PIPELINE_DEPTH']),
                     'characterized': 'regression coverage archives observed '
                                      'issue-to-commit cycles per operation'},
            initiation_interval='1 issue per engine cycle; one shared approximation engine',
            precision_dependent_latency='polynomial degree and Newton iterations',
            context_switch='drains in-flight work and retirement credits first'),
        storage=dict(
            local_rf=dict(depth=p['LOCAL_RF_DEPTH'], width=p['SHELL_DATA_WIDTH'],
                          read_ports=p['LOCAL_RF_READ_PORTS'],
                          write_ports=p['LOCAL_RF_WRITE_PORTS']),
            lut=dict(banks=p['LUT_BANKS'], entries=1 << p['LUT_ADDRESS_WIDTH'],
                     width=p['OUTPUT_WIDTH'], protection=p['TABLE_PROTECTION']),
            polynomial=dict(banks=p['POLY_BANKS'], max_degree=p['POLY_MAX_DEGREE'],
                            coefficient_width=p['POLY_COEFFICIENT_WIDTH'],
                            protection=p['COEFFICIENT_PROTECTION']) if p['FU_PROFILE'] else None,
            reduction_state=dict(depth=p['REDUCTION_STATE_DEPTH'], width=p['REDUCTION_ACC_WIDTH']),
            input_fifo_depth=p['INPUT_FIFO_DEPTH'], result_queue_depth=p['RESULT_QUEUE_DEPTH'],
            context_depth=p['CONTEXT_DEPTH']),
        result_destinations=['output ports (output_mask)', 'local rf', 'accumulator',
                             'reduction state', 'predicate output'],
        ports=dict(
            data_in=dict(count=p['DATA_INPUT_PORTS'], width=p['SHELL_DATA_WIDTH'],
                         metadata=p['DATA_METADATA_WIDTH'], backpressure=True),
            data_out=dict(count=p['DATA_OUTPUT_PORTS'], width=p['SHELL_DATA_WIDTH'],
                          metadata=p['DATA_METADATA_WIDTH'], backpressure=True),
            predicate_in=dict(count=p['PREDICATE_INPUT_PORTS'], width=p['PREDICATE_WIDTH']),
            predicate_out=dict(count=p['PREDICATE_OUTPUT_PORTS'], width=p['PREDICATE_WIDTH']),
            event_in=dict(count=p['EVENT_INPUT_PORTS'], width=p['EVENT_WIDTH']),
            event_out=dict(count=p['EVENT_OUTPUT_PORTS'], width=p['EVENT_WIDTH']),
            configuration=dict(width=p['CONFIG_DATA_WIDTH'], shared_with_data=False),
            routing='static, compiler-visible; output mask multicast'),
        synchronization=dict(
            profile={0: 'none (scheduled)', 1: 'static with RDU-delayed operands',
                     2: 'elastic FIFO join'}[p['SYNC_PROFILE']],
            input_fifo_depth=p['INPUT_FIFO_DEPTH'], max_inflight=p['MAX_INFLIGHT']),
        execution_modes=['static spatial', 'predicated'] +
        (['spatial temporal'] if p['SUPPORT_SPATIAL_TEMPORAL'] else []) +
        (['data-driven (elastic)'] if p['SYNC_PROFILE'] == 2 else []),
        low_power=dict(
            clock_gating='shell body/monitor clock enables; idle engine holds state',
            operand_isolation='approximation units receive operands only on dispatch',
            precision_gating='quality modes select fewer Newton iterations / lower degree',
            writeback_gating='false predicates suppress RF, accumulator and reduction writes'),
        floating_point=dict(
            spec='7.8.1', formats=[name for name, key in (('FP16', 'SUPPORT_FP16'),
                                                          ('BF16', 'SUPPORT_BF16')) if p[key]],
            context_fields={'input_float': '0 fixed, 1 FP16, 2 BF16 operand (low 16 bits)',
                            'output_float': '0 fixed, 1 FP16, 2 BF16 result (low 16 bits)'},
            input='POLYNOMIAL, RECIPROCAL, RSQRT, EXP with signed_data; converted to '
                  'INPUT_WIDTH/INPUT_FRAC_BITS fixed point, rounding per context, saturating; '
                  'NaN gives an error result of zero (flags 0x1001)',
            output='LUT, POLYNOMIAL, RECIPROCAL, RSQRT, EXP; the OUTPUT_WIDTH result read with '
                   'OUTPUT_FRAC_BITS fraction bits, rounding per context, overflow to infinity '
                   'or, when saturating, to the largest finite value',
            flags={'10': 'input inexact', '11': 'input saturated', '12': 'NaN input',
                   '13': 'output inexact', '14': 'output overflow'},
            conversion_latency=0,
            unit='building_blocks/float_convert') if p['SUPPORT_FP16'] or p['SUPPORT_BF16']
        else None,
        trigonometry=dict(
            spec='7.5.7', implementation='piecewise (quadrant) polynomial on the shared '
                                         'programmable polynomial unit',
            context_field={'trig': '1 sine, 2 cosine (operation POLYNOMIAL)'},
            phase='turns, INPUT_FRAC_BITS fraction bits; integer part ignored',
            reduction='two leading fraction bits select the quadrant (cosine adds one); odd '
                      'quadrants mirror the reduced phase; the bank evaluates sin(pi/2*u) on '
                      'u = 4 * reduced phase in [0, 1]',
            sign='quadrants 2 and 3 negate the result; the most negative value saturates',
            accuracy='set by the programmed bank; characterization samples every phase with '
                     'the reference least-squares bank (sft/model.py SINE_FITS)') if p['SUPPORT_TRIG']
        else None,
        elementary_functions=dict(
            unit='building_blocks/sft_function_unit',
            tables='building_blocks/generated/sft_math_tables_pkg (tools/generate_sft_math.py, '
                   'MPFR-certified, 24 fraction bits)',
            operations={str(op): name for op, name in FUNCTION_OPERATIONS.items()
                        if function_enabled(p, op)},
            operands='signed fixed point (signed_data required) in INPUT_WIDTH/INPUT_FRAC_BITS; '
                     'ATAN2 reads y from input A and x from input B',
            result='signed OUTPUT_WIDTH/OUTPUT_FRAC_BITS, rounded half up and saturated',
            context_fields={'opcode': 'LOG: 0 ln, 1 log2, 2 log10; SOFTMAX: 0 EXPSUB, '
                                      '1 EXPSUM, 2 NORM, 3 CLEAR'},
            softmax=dict(
                unit='building_blocks/sft_softmax_unit',
                primitives={'0 EXPSUB': 'exp(a - b)', '1 EXPSUM': 'exp(a - b), also added to '
                            'the running sum', '2 NORM': 'exp(a - b) / running sum, exact '
                            'division rounded half up', '3 CLEAR': 'zero the running sum'},
                operands='a = logit, b = row maximum supplied by the program (a - b <= 0; a '
                         'positive difference is clamped to 0 and flagged saturated)',
                sum='40-bit, 24 fraction bits, one per tile; survives flush and context '
                    'changes, cleared by CLEAR or reset; up to 2^16 terms',
                flags={'0': 'NORM with a zero sum (result 0)', '1': 'saturated',
                       '2': 'exponential underflowed to zero'},
                accuracy='exp within 3 ulp of Q4.12 (sft_softmax_unit/test_model.py)')
            if p['SUPPORT_SOFTMAX'] else None,
            ranges={'LOG': 'positive input; log(0) returns the most negative value, '
                           'a negative input is an invalid-operand error result',
                    'ERF': 'odd, saturates to +-1 beyond |x| = 3',
                    'ATAN2': 'radians in [-pi, pi], atan2(0, 0) = 0'},
            flags={'0': 'invalid operand', '1': 'result saturated', '2': 'zero operand'},
            latency='native tagged handshake, one result register, one request in flight',
            accuracy='0.67 output ulp or better against the correctly rounded function at the '
                     'default Q8.8 input and Q4.12 output (sft_function_unit/test_model.py)')
        if p['SUPPORT_FUNCTIONS'] or p['SUPPORT_SOFTMAX'] else None,
        counters={f'0x{0x80 + n:02x}': name for n, name in enumerate(COUNTERS)},
        legal_configuration=[
            'schema == 1 and reserved image bits zero',
            'operation present in the FU profile; opcode legal for that operation',
            'datatype <= 2 with the signedness each datatype allows (spec 6.5.2)',
            'saturation, interpolation, false tokens and local chaining only when supported',
            'operand sources inside the generated graph; bank and state ids in range',
            'reciprocal/rsqrt iterations equal the quality and within the maximum',
            'polynomial degree within POLY_MAX_DEGREE',
            'input_float/output_float only for supported formats and the native FUs; '
            'input_float needs signed_data',
            'trig only with SUPPORT_TRIG and operation POLYNOMIAL',
            'operations 10-14 only for the SUPPORT_FUNCTIONS bits and 15 only with SUPPORT_SOFTMAX, '
            'with signed_data, no float conversion and opcode <= 2 (LOG), <= 3 (SOFTMAX) or 0'],
        reference_model='src/val/mosaic_blocks/sft/model.py',
        rtl_generation=dict(top='src/rtl/mosaic_blocks/sft.sv',
                            sources=[f'src/rtl/{name}.sv' for name in SOURCES]),
        verification=dict(regression='make sft-regression'),
        characterization=dict(area='NOT_RUN', timing='NOT_RUN', power='NOT_RUN',
                              synthesis='Design Compiler (deferred)'))


def generate(parameters, output):
    p=validate(parameters)
    operations = {0: 'ENABLE_ALU', 1: 'ENABLE_MULTIPLIER', 2: 'ENABLE_LUT',
        3: 'ENABLE_POLYNOMIAL', 4: 'ENABLE_RECIPROCAL', 5: 'ENABLE_RSQRT',
        6: 'ENABLE_EXPONENTIAL', 7: 'ENABLE_REDUCTION', 8: 'ENABLE_FORMATTER',
        9: 'ENABLE_ACCUMULATOR'}
    inventory = [flag.removeprefix('ENABLE_').lower() for flag in operations.values() if p[flag]]
    functions = {op: name for op, name in FUNCTION_OPERATIONS.items()
                 if function_enabled(p, op)}
    inventory += [name.lower() for name in functions.values()]
    result=dict(schema='mosaic-sft-local-v1',parameters=p,fu_inventory=inventory,
        context_fields={k:dict(offset=o,width=w) for k,(o,w) in FIELDS.items()},
        connectivity=connectivity(p),formats={0:'opaque native bits, without conversion',1:'input fixed-point',
            2:'output fixed-point',3:'exact reduction (SUMSQ has twice the input fraction)'},
        bank_policy='selected image in each immutable context; disjoint native physical bank slice',
        issue=dict(slots_per_cycle=1,max_inflight=p['MAX_INFLIGHT'],
            execution='one shared engine; no out-of-order FU overlap',retirement='acceptance order',
            timing='3 engine edges for exact ops; native tagged handshake latency for approximations; queue and backpressure add wait'),
        numerical_models={str(op):[hex(0x53460000 | quality<<8 | op) for quality in range(3)]
            for op, flag in operations.items() if p[flag]} | {str(op):
            [hex(0x53460000 | quality<<8 | op) for quality in range(3)] for op in functions},
        numerical_policy='native fixed-point primitives; explicit format conversion only, '
                         'plus optional FP16/BF16 conversion around the native FUs',
        signoff=dict(python_simulation='see regression summary',synthesis='Design Compiler (deferred)',
            lint='NOT_RUN',formal='NOT_RUN',physical='NOT_RUN',power='NOT_RUN'))
    result.update(baseline(p))
    classes = dict(log='CI', erf='CI', atan2='CI', sigmoid='CI', tanh='CI', softmax='CI', alu='CM', multiplier='CM', lut='CM', polynomial='CI', reciprocal='CI',
                   rsqrt='CI', exponential='CM', reduction='CM', formatter='CM',
                   accumulator='CM')
    result['fu_timing_classes'] = {fu: classes[fu] for fu in inventory}
    result['timing_classes'] = summary(**result['fu_timing_classes'], issue_queue='CE')
    # Spec 8.10.1 RDU capacity per operand and spec 8.7.1 FIFO attributes.
    result['synchronization']['rdu'] = rdu_allocation(p, 2)
    result['reliability'] = reliability(p)
    # Spec 8.6.1 local state: each context owns its table and coefficient slice.
    lut_entries = 1 << p['LUT_ADDRESS_WIDTH']
    result['local_state'] = dict(
        lut=dict(entries=lut_entries, width=p['OUTPUT_WIDTH'], banks_per_context=p['LUT_BANKS'],
                 physical_banks=p['CONTEXT_DEPTH'] * p['LUT_BANKS'],
                 storage_bits=p['CONTEXT_DEPTH'] * p['LUT_BANKS'] * lut_entries * p['OUTPUT_WIDTH'])
        if p['ENABLE_LUT'] else None,
        coefficients=dict(sets_per_context=p['POLY_BANKS'], terms=p['POLY_MAX_DEGREE'] + 1,
                          width=p['POLY_COEFFICIENT_WIDTH'],
                          physical_sets=p['CONTEXT_DEPTH'] * p['POLY_BANKS'])
        if p['ENABLE_POLYNOMIAL'] else None,
        selection='context field bank picks the table or coefficient set',
        double_buffering=dict(
            available=p['CONTEXT_DEPTH'] > 1,
            mode='per-context slices: a table or coefficient set loads into an inactive '
                 'context while the active context keeps executing on its own slice',
            ordering='the active context slice is immutable; activate the preloaded '
                     'context to switch tables'),
        access_gating='bank read ports are enabled only for the addressed bank and '
                      'programming touches only the validating context slice',
        contents='carried in the context image (LUT entries from bit 512, then '
                 'coefficients) and written during validation')
    result['buffers'] = [*shell_buffers(p, p['SHELL_DATA_WIDTH']),
        tile_queue(p['INPUT_FIFO_DEPTH'] if p['SYNC_PROFILE'] == 2 else 0, p['SHELL_DATA_WIDTH'],
                   p['DATA_METADATA_WIDTH'], protection=p['CONTROL_PROTECTION'],
                   name='operand FIFO (per input)'),
        tile_queue(p['RESULT_QUEUE_DEPTH'], p['SHELL_DATA_WIDTH'], p['DATA_METADATA_WIDTH'],
                   protection=p['CONTROL_PROTECTION'], name='result queue')]
    result['rtl_sha256']={str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest()
        for path in [*(ROOT/f'src/rtl/{name}.sv' for name in SOURCES),
                     ROOT/'src/rtl/mosaic_blocks/sft.sv']}
    result['contract_sha256']=hashlib.sha256(json.dumps(result,sort_keys=True).encode()).hexdigest()
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',type=int,choices=range(4),default=1)
    parser.add_argument('--functions',type=int,default=0,help='SUPPORT_FUNCTIONS mask')
    parser.add_argument('--softmax',type=int,default=0,help='SUPPORT_SOFTMAX')
    parser.add_argument('--output',type=Path,default=Path(__file__).with_name('generated')/'profile.json')
    args=parser.parse_args()
    result=generate(profile(FU_PROFILE=args.profile,SUPPORT_FUNCTIONS=args.functions,SUPPORT_SOFTMAX=args.softmax),args.output)
    print('Generated',args.output,result['contract_sha256'])
