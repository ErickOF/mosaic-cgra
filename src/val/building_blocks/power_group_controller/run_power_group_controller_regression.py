"""One power request for a set of tiles: profiles and invalid parameters."""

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

ROOT = Path(__file__).resolve().parents[4]
TEST_DIR = Path(__file__).resolve().parent
DEPENDENCIES = ()
PROFILES = (
    ('one', dict(TILES=1, TIMEOUT_CYCLES=40)),
    ('four', dict(TILES=4, TIMEOUT_CYCLES=40)),
    ('fourteen', dict(TILES=14, TIMEOUT_CYCLES=64)),
    ('stagger_2', dict(TILES=7, TIMEOUT_CYCLES=40, STAGGER_CYCLES=2)),
    ('stagger_5', dict(TILES=4, TIMEOUT_CYCLES=40, STAGGER_CYCLES=5)),
    ('no_precheck', dict(TILES=4, TIMEOUT_CYCLES=40, PRECHECK=0)),
    ('fixed_tile', dict(TILES=5, TIMEOUT_CYCLES=40, GATEABLE_MASK=0b10111)),
)
INVALID = (
    ('tiles_zero', dict(TILES=0)),
    ('tag_zero', dict(TAG_WIDTH=0)),
    ('timeout_zero', dict(TIMEOUT_CYCLES=0)),
    ('stagger_negative', dict(STAGGER_CYCLES=-1)),
    ('precheck_two', dict(PRECHECK=2)),
)


def main():
    args = parse_args('power_group_controller', __doc__, profiles=[n for n, _ in PROFILES],
                      seed=20261226, rtl_category='building_blocks')
    build, rtl = args.build_dir.resolve(), args.rtl.resolve()
    build.mkdir(parents=True, exist_ok=True)
    summary = dict(status='NOT_RUN', framework='PyUVM', simulator=args.sim, profiles=[],
                   parameter_checks=[], started_at_utc=datetime.now(UTC).isoformat())
    try:
        require_simulator(args)
        for index, (name, p) in enumerate(PROFILES):
            if args.case and name not in args.case:
                continue
            prefix = '-Ppower_group_controller.' if args.sim == 'icarus' else '-pvalue+power_group_controller.'
            flags = ' '.join(shlex.quote(f'{prefix}{k}={v}') for k, v in p.items())
            print('Running', name, flush=True)
            result, log, results, coverage = run_simulation(
                args, ROOT, TEST_DIR, 'power_group_controller', 'test_power_group_controller',
                'PowerGroupTest', build / name, ' '.join(map(str, (*DEPENDENCIES, rtl))),
                parameters=p, compile_args=f'{args.compile_args} {flags}',
                environment={**{f'POWER_GROUP_CONTROLLER_{k}': str(v) for k, v in p.items()},
                             'POWER_GROUP_CONTROLLER_SEED': str(args.seed + index)},
            )
            row = dict(name=name, parameters=p, status='FAIL', log=str(log))
            try:
                if result.returncode:
                    raise ValueError(f'make exited {result.returncode}')
                passed_test(results, 'PowerGroupTest', 'test_power_group_controller')
                data = json.loads(coverage.read_text())
                if data['status'] != 'PASS':
                    raise ValueError('Coverage evidence mismatch')
                row.update(status='PASS', goals=data['goals'])
            except (OSError, ValueError, KeyError) as error:
                row['error'] = str(error)
                print('\n'.join(log.read_text().splitlines()[-20:]), flush=True)
            summary['profiles'].append(row)
            print(name, row['status'], flush=True)
        summary['parameter_checks'] = [
            parameter_guard(args, build, rtl, 'power_group_controller', name,
                            dict(PROFILES[0][1], **p), 'power_group_controller_parameters_must_be_valid',
                            dependencies=DEPENDENCIES)
            for name, p in INVALID
        ]
        complete = len(summary['profiles']) == (len(set(args.case)) if args.case else len(PROFILES))
        summary['status'] = campaign_status(
            (*summary['profiles'], *summary['parameter_checks']), complete)
    except (OSError, ValueError) as error:
        summary['error'] = str(error)
    finally:
        finish_summary(build / 'summary.json', summary, 'Power group controller')
    return 0 if summary['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
