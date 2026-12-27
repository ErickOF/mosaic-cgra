"""Run the complex vector unit geometry matrix and its parameter guards."""

from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import shlex
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'lib'))
from mosaic_uvm.regression import (
    campaign_status,
    finish_summary,
    license_unavailable,
    parameter_guard,
    parse_args,
    passed_test,
    require_simulator,
    run_simulation,
    verification_hashes,
)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
DEFAULTS = dict(NUM_LANES=4, ELEMENT_WIDTH=16)

ROOT = Path(__file__).resolve().parents[4]
TEST_DIR = Path(__file__).resolve().parent
DEPENDENCIES = ()
PROFILES = (
    ('lanes1_e16', DEFAULTS | dict(NUM_LANES=1)),
    ('lanes4_e16', DEFAULTS),
    ('lanes8_e8', DEFAULTS | dict(NUM_LANES=8, ELEMENT_WIDTH=8)),
    ('lanes2_e32', DEFAULTS | dict(NUM_LANES=2, ELEMENT_WIDTH=32)),
    ('lanes3_e4', DEFAULTS | dict(NUM_LANES=3, ELEMENT_WIDTH=4)),
)
INVALID = (
    ('lanes_zero', dict(NUM_LANES=0)),
    ('lanes_wide', dict(NUM_LANES=65)),
    ('lanes_x', dict(NUM_LANES="32'bx")),
    ('lanes_z', dict(NUM_LANES="32'bz")),
    ('element_odd', dict(ELEMENT_WIDTH=9)),
    ('element_narrow', dict(ELEMENT_WIDTH=2)),
    ('element_wide', dict(ELEMENT_WIDTH=34)),
    ('element_x', dict(ELEMENT_WIDTH="32'bx")),
)


def simulate(args, build, rtl, parameters, seed):
    prefix = '-Pvector_complex.' if args.sim == 'icarus' else '-pvalue+vector_complex.'
    flags = ' '.join(shlex.quote(f'{prefix}{key}={value}') for key, value in parameters.items())
    return run_simulation(
        args, ROOT, TEST_DIR, 'vector_complex', 'test_vector_complex',
        'VectorComplexTest', build, ' '.join(map(str, (*DEPENDENCIES, rtl))),
        parameters=parameters, compile_args=f'{args.compile_args} {flags}',
        environment={
            **{f'VECTOR_COMPLEX_{key}': str(value) for key, value in parameters.items()},
            'VECTOR_COMPLEX_SEED': str(seed),
            'VECTOR_COMPLEX_RANDOM_CYCLES': str(args.random_cycles),
        },
    )


def main():
    args = parse_args('vector_complex', __doc__, profiles=[name for name, _ in PROFILES],
                      seed=20261218, rtl_category='building_blocks')
    build, rtl = args.build_dir.resolve(), args.rtl.resolve()
    build.mkdir(parents=True, exist_ok=True)
    output = build / 'summary.json'
    output.unlink(missing_ok=True)
    summary = dict(status='NOT_RUN', framework='PyUVM', simulator=args.sim, profiles=[],
                   parameter_checks=[], started_at_utc=datetime.now(UTC).isoformat(),
                   synthesis='Design Compiler (deferred)')
    try:
        summary['rtl_sha256'] = hashlib.sha256(rtl.read_bytes()).hexdigest()
        summary['dependency_sha256'] = {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in DEPENDENCIES
        }
        summary['verification_sha256'] = verification_hashes(TEST_DIR)
        require_simulator(args)
        for index, (name, p) in enumerate(PROFILES):
            if args.case and name not in args.case:
                continue
            print('Running', name, flush=True)
            result, log, results, coverage = simulate(args, build / name, rtl, p, args.seed + index)
            row = dict(name=name, parameters=p, status='FAIL', log=str(log))
            try:
                if result.returncode:
                    raise ValueError(f'make exited {result.returncode}')
                passed_test(results, 'VectorComplexTest', 'test_vector_complex')
                data = json.loads(coverage.read_text())
                if (data['status'] != 'PASS' or data['parameters'] != p or not data['goals']
                        or not all(data['goals'].values())
                        or data['random_transactions'] != args.random_cycles
                        or data['seed'] != args.seed + index):
                    raise ValueError('Coverage evidence mismatch')
                row.update(data, name=name, log=str(log), coverage=str(coverage))
            except (OSError, ValueError, KeyError, ET.ParseError) as error:
                row['error'] = str(error)
                if license_unavailable(log.read_text()):
                    row['status'] = 'NOT_RUN'
                print('\n'.join(log.read_text().splitlines()[-22:]), flush=True)
            summary['profiles'].append(row)
            print(name, row['status'], flush=True)
        summary['parameter_checks'] = [
            parameter_guard(args, build, rtl, 'vector_complex', name, p,
                            'vector_complex_parameters_must_be_valid',
                            dependencies=DEPENDENCIES)
            for name, p in INVALID
        ]
        complete = (len(summary['profiles']) == (len(set(args.case)) if args.case
                                                 else len(PROFILES))
                    and len(summary['parameter_checks']) == len(INVALID))
        summary['status'] = campaign_status((*summary['profiles'], *summary['parameter_checks']),
                                            complete)
    except (OSError, ValueError) as error:
        summary['error'] = str(error)
        print(error, file=sys.stderr)
    finally:
        finish_summary(output, summary, 'Vector complex')
    return 0 if summary['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
