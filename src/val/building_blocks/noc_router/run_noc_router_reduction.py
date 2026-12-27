"""Static in-network reduction in the router (spec 9.14, optional)."""

from datetime import UTC, datetime
import json
from pathlib import Path
import shlex
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'lib'))
from mosaic_uvm.regression import (
    campaign_status,
    finish_summary,
    parameter_guard,
    parse_args,
    passed_test,
    require_simulator,
    run_simulation,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_noc_router_regression import ROOT, TEST_DIR, DEPENDENCIES, parameters

BASE = dict(ROUTER_X=1, ROUTER_Y=1, FLOW_CONTROL=0, TRAFFIC_CLASS_TO_VC=0, SUPPORT_REDUCTION=1)
PROFILES = (
    ('reduce_two', BASE | dict(REDUCTION_INPUT_MASK=0b00110)),
    ('reduce_three_nopipe', BASE | dict(REDUCTION_INPUT_MASK=0b01110, OUTPUT_PIPELINE=0,
                                        REDUCTION_MESSAGE_TYPE=9)),
    ('reduce_local_protected', BASE | dict(REDUCTION_INPUT_MASK=0b00011, BUFFER_PROTECTION=2,
                                           ROUTING_ALGORITHM=2)),
)
INVALID = (
    ('reduction_mask_without_support', dict(REDUCTION_INPUT_MASK=3)),
    ('reduction_single_input', dict(SUPPORT_REDUCTION=1, REDUCTION_INPUT_MASK=4)),
    ('reduction_mask_range', dict(SUPPORT_REDUCTION=1, REDUCTION_INPUT_MASK=32)),
    ('reduction_two', dict(SUPPORT_REDUCTION=2, REDUCTION_INPUT_MASK=3)),
    ('reduction_type_range', dict(SUPPORT_REDUCTION=1, REDUCTION_INPUT_MASK=3,
                                  REDUCTION_MESSAGE_TYPE=16)),
    ('reduction_mask_x', dict(SUPPORT_REDUCTION=1, REDUCTION_INPUT_MASK="32'bx")),
)


def main():
    args = parse_args('noc_router_reduction', __doc__, profiles=[n for n, _ in PROFILES],
                      seed=20261218, rtl_category='building_blocks')
    build = args.build_dir.resolve()
    build.mkdir(parents=True, exist_ok=True)
    output = build / 'summary.json'
    summary = dict(status='NOT_RUN', framework='PyUVM', simulator=args.sim, profiles=[],
                   started_at_utc=datetime.now(UTC).isoformat())
    core = ROOT / 'src/rtl/building_blocks/noc_router.sv'
    summary['parameter_checks'] = []
    try:
        require_simulator(args)
        for index, (name, overrides) in enumerate(PROFILES):
            if args.case and name not in args.case:
                continue
            p = parameters(**overrides)
            prefix = '-Pnoc_router.' if args.sim == 'icarus' else '-pvalue+noc_router.'
            flags = ' '.join(shlex.quote(f'{prefix}{k}={v}') for k, v in p.items())
            print('Running', name, flush=True)
            result, log, results, coverage = run_simulation(
                args, ROOT, TEST_DIR, 'noc_router', 'test_noc_router_reduction',
                'ReductionTest', build / name, ' '.join(map(str, (*DEPENDENCIES, core))),
                parameters=p, compile_args=f'{args.compile_args} {flags}',
                environment={'NOC_ROUTER_REDUCTION_SEED': str(args.seed + index),
                             'NOC_ROUTER_REDUCTION_MASK': str(p['REDUCTION_INPUT_MASK']),
                             'NOC_ROUTER_REDUCTION_TYPE': str(p.get('REDUCTION_MESSAGE_TYPE', 15)),
                             # Zero-load hop: input buffer edge plus the optional
                             # output register (global NoC contract hop_model).
                             'NOC_ROUTER_REDUCTION_HOP_CYCLES': str(1 + p.get('OUTPUT_PIPELINE', 1))},
            )
            row = dict(name=name, parameters=p, status='FAIL', log=str(log))
            try:
                if result.returncode:
                    raise ValueError(f'make exited {result.returncode}')
                passed_test(results, 'ReductionTest', 'test_noc_router_reduction')
                data = json.loads(coverage.read_text())
                if data['status'] != 'PASS' or not data['checks']:
                    raise ValueError('Coverage evidence mismatch')
                row.update(status='PASS', checks=data['checks'])
            except (OSError, ValueError, KeyError) as error:
                row['error'] = str(error)
                print('\n'.join(log.read_text().splitlines()[-20:]), flush=True)
            summary['profiles'].append(row)
            print(name, row['status'], flush=True)
        for label, overrides in INVALID:
            summary['parameter_checks'].append(parameter_guard(
                args, build, core, 'noc_router', label, parameters(**overrides),
                'noc_router_parameters_must_be_valid', dependencies=DEPENDENCIES))
        complete = len(summary['profiles']) == (len(set(args.case)) if args.case else len(PROFILES))
        summary['status'] = campaign_status((*summary['profiles'], *summary['parameter_checks']),
                                            complete)
    except (OSError, ValueError) as error:
        summary['error'] = str(error)
    finally:
        finish_summary(output, summary, 'NoC router reduction')
    return 0 if summary['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
