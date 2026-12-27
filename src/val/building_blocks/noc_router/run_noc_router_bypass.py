"""Router bypass wrapper (spec 9.22) on credit and valid/ready profiles."""

from datetime import UTC, datetime
import json
from pathlib import Path
import shlex
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'lib'))
from mosaic_uvm.regression import (
    campaign_status,
    finish_summary,
    parse_args,
    passed_test,
    require_simulator,
    run_simulation,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_noc_router_regression import ROOT, TEST_DIR, DEPENDENCIES, parameters

PROFILES = (
    ('bypass_credit', dict(ENABLE_BYPASS=1, ROUTER_X=1, ROUTER_Y=1)),
    ('bypass_ready', dict(ENABLE_BYPASS=1, ROUTER_X=2, ROUTER_Y=1, FLOW_CONTROL=0, NUM_VCS=4)),
    ('bypass_parity_adaptive', dict(ENABLE_BYPASS=1, ROUTER_X=1, ROUTER_Y=2,
                                    ENABLE_LINK_PARITY=1, ROUTING_ALGORITHM=2)),
)


def main():
    args = parse_args('noc_router_bypass', __doc__, profiles=[n for n, _ in PROFILES],
                      seed=20261217, rtl_category='building_blocks')
    build = args.build_dir.resolve()
    build.mkdir(parents=True, exist_ok=True)
    output = build / 'summary.json'
    summary = dict(status='NOT_RUN', framework='PyUVM', simulator=args.sim, profiles=[],
                   started_at_utc=datetime.now(UTC).isoformat())
    wrapper = ROOT / 'src/rtl/building_blocks/noc_router_bypass.sv'
    core = ROOT / 'src/rtl/building_blocks/noc_router.sv'
    try:
        require_simulator(args)
        for index, (name, overrides) in enumerate(PROFILES):
            if args.case and name not in args.case:
                continue
            p = parameters(**overrides)
            prefix = '-Pnoc_router_bypass.' if args.sim == 'icarus' else '-pvalue+noc_router_bypass.'
            flags = ' '.join(shlex.quote(f'{prefix}{k}={v}') for k, v in p.items())
            print('Running', name, flush=True)
            result, log, results, coverage = run_simulation(
                args, ROOT, TEST_DIR, 'noc_router_bypass', 'test_noc_router_bypass',
                'BypassTest', build / name, ' '.join(map(str, (*DEPENDENCIES, core, wrapper))),
                parameters=p, compile_args=f'{args.compile_args} {flags}',
                environment={'NOC_ROUTER_BYPASS_SEED': str(args.seed + index)},
            )
            row = dict(name=name, parameters=p, status='FAIL', log=str(log))
            try:
                if result.returncode:
                    raise ValueError(f'make exited {result.returncode}')
                passed_test(results, 'BypassTest', 'test_noc_router_bypass')
                data = json.loads(coverage.read_text())
                if data['status'] != 'PASS' or not data['checks']:
                    raise ValueError('Coverage evidence mismatch')
                row.update(status='PASS', checks=data['checks'])
            except (OSError, ValueError, KeyError) as error:
                row['error'] = str(error)
                print('\n'.join(log.read_text().splitlines()[-20:]), flush=True)
            summary['profiles'].append(row)
            print(name, row['status'], flush=True)
        complete = len(summary['profiles']) == (len(set(args.case)) if args.case else len(PROFILES))
        summary['status'] = campaign_status(summary['profiles'], complete)
    except (OSError, ValueError) as error:
        summary['error'] = str(error)
    finally:
        finish_summary(output, summary, 'NoC router bypass')
    return 0 if summary['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
