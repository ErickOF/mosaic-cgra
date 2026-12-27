"""Run the scalar extension width/feature matrix and its parameter guards."""

from datetime import UTC, datetime
import hashlib
from itertools import product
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
from scalar_extension.config import DEFAULTS

ROOT = Path(__file__).resolve().parents[4]
TEST_DIR = Path(__file__).resolve().parent
DEPENDENCIES = tuple(
    ROOT / f'src/rtl/{name}.sv'
    for name in ('building_blocks/scalar_extension_pkg', 'common/operand_isolation')
)
PROFILES = (
    *(
        (f'w{w}_s{s}_b{b}_f{f}',
         DEFAULTS | dict(DATA_WIDTH=w, SUPPORT_SATURATION=s, SUPPORT_BITMANIP=b, SUPPORT_FUSED=f))
        for w in (1, 2, 3, 5, 8, 16, 32, 64)
        for s, b, f in ((1, 1, 1), (0, 1, 1), (1, 0, 1), (1, 1, 0))
    ),
    ('w4_s0_b0_f0', DEFAULTS | dict(DATA_WIDTH=4, SUPPORT_SATURATION=0, SUPPORT_BITMANIP=0,
                                    SUPPORT_FUSED=0)),
    ('w7_s1_b1_f1', DEFAULTS | dict(DATA_WIDTH=7)),
)
INVALID = (
    *(
        (f'width_{label}', dict(DATA_WIDTH=value))
        for label, value in (('zero', 0), ('negative', -1), ('x', "32'bx"), ('z', "32'bz"),
                             ('packed_overflow', 536870904))
    ),
    *(
        (f'{name.lower()}_{label}', {name: value})
        for name, (label, value) in product(
            ('SUPPORT_SATURATION', 'SUPPORT_BITMANIP', 'SUPPORT_FUSED'),
            (('two', 2), ('negative', -1), ('x', "32'bx"), ('z', "32'bz")),
        )
    ),
    *(
        (f'opcode_width_{label}', dict(OPCODE_WIDTH=value))
        for label, value in (('narrow', 4), ('wide', 6), ('x', "32'bx"))
    ),
)


def simulate(args, build, rtl, parameters, seed):
    prefix = '-Pscalar_extension.' if args.sim == 'icarus' else '-pvalue+scalar_extension.'
    flags = ' '.join(shlex.quote(f'{prefix}{key}={value}') for key, value in parameters.items())
    return run_simulation(
        args, ROOT, TEST_DIR, 'scalar_extension', 'test_scalar_extension',
        'ScalarExtensionTest', build, ' '.join(map(str, (*DEPENDENCIES, rtl))),
        parameters=parameters, compile_args=f'{args.compile_args} {flags}',
        environment={
            **{f'SCALAR_EXTENSION_{key}': str(value) for key, value in parameters.items()},
            'SCALAR_EXTENSION_SEED': str(seed),
            'SCALAR_EXTENSION_RANDOM_CYCLES': str(args.random_cycles),
            'SCALAR_EXTENSION_CHECK_INTERNALS': '1',
        },
    )


def main():
    args = parse_args('scalar_extension', __doc__, profiles=[name for name, _ in PROFILES],
                      seed=20261215, rtl_category='building_blocks')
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
                passed_test(results, 'ScalarExtensionTest', 'test_scalar_extension')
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
            parameter_guard(args, build, rtl, 'scalar_extension', name, p,
                            'scalar_extension_parameters_must_be_valid',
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
        finish_summary(output, summary, 'Scalar extension')
    return 0 if summary['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
