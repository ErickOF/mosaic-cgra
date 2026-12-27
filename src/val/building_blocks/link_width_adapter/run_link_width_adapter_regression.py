"""Serialize/deserialize link width adapter profiles (spec 9.6)."""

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
DEPENDENCIES = (ROOT / 'src/rtl/common/dff.sv',)
PROFILES = tuple(
    (f'{"ser" if s else "des"}_w{w}_l{l}_a{a}',
     dict(WIDE_WIDTH=w, LINK_WIDTH=l, METADATA_WIDTH=m, SERIALIZE=s, ASYNC_RESET=a))
    for s in (1, 0)
    for w, l, m, a in ((128, 32, 8, 0), (96, 40, 4, 1), (64, 64, 8, 0), (256, 33, 16, 1))
)
INVALID = (
    ('link_wider', dict(WIDE_WIDTH=32, LINK_WIDTH=64)),
    ('link_zero', dict(LINK_WIDTH=0)),
    ('wide_zero', dict(WIDE_WIDTH=0)),
    ('metadata_zero', dict(METADATA_WIDTH=0)),
    ('serialize_two', dict(SERIALIZE=2)),
    ('async_x', dict(ASYNC_RESET="32'bx")),
)


def main():
    args = parse_args('link_width_adapter', __doc__, profiles=[n for n, _ in PROFILES],
                      seed=20261217, rtl_category='building_blocks')
    build, rtl = args.build_dir.resolve(), args.rtl.resolve()
    build.mkdir(parents=True, exist_ok=True)
    summary = dict(status='NOT_RUN', framework='PyUVM', simulator=args.sim, profiles=[],
                   parameter_checks=[], started_at_utc=datetime.now(UTC).isoformat())
    try:
        require_simulator(args)
        for index, (name, p) in enumerate(PROFILES):
            if args.case and name not in args.case:
                continue
            prefix = '-Plink_width_adapter.' if args.sim == 'icarus' else '-pvalue+link_width_adapter.'
            flags = ' '.join(shlex.quote(f'{prefix}{k}={v}') for k, v in p.items())
            print('Running', name, flush=True)
            result, log, results, coverage = run_simulation(
                args, ROOT, TEST_DIR, 'link_width_adapter', 'test_link_width_adapter',
                'AdapterTest', build / name, ' '.join(map(str, (*DEPENDENCIES, rtl))),
                parameters=p, compile_args=f'{args.compile_args} {flags}',
                environment={**{f'LINK_WIDTH_ADAPTER_{k}': str(v) for k, v in p.items()},
                             'LINK_WIDTH_ADAPTER_SEED': str(args.seed + index)},
            )
            row = dict(name=name, parameters=p, status='FAIL', log=str(log))
            try:
                if result.returncode:
                    raise ValueError(f'make exited {result.returncode}')
                passed_test(results, 'AdapterTest', 'test_link_width_adapter')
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
            parameter_guard(args, build, rtl, 'link_width_adapter', name,
                            dict(PROFILES[0][1], **p), 'link_width_adapter_parameters_must_be_valid',
                            dependencies=DEPENDENCIES)
            for name, p in INVALID
        ]
        complete = len(summary['profiles']) == (len(set(args.case)) if args.case else len(PROFILES))
        summary['status'] = campaign_status(
            (*summary['profiles'], *summary['parameter_checks']), complete)
    except (OSError, ValueError) as error:
        summary['error'] = str(error)
    finally:
        finish_summary(build / 'summary.json', summary, 'Link width adapter')
    return 0 if summary['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
