"""Run the FP16/BF16 (and other narrow format) matrix and its parameter guards."""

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
from fp_multiplier.config import DEFAULTS

ROOT = Path(__file__).resolve().parents[4]
TEST_DIR = Path(__file__).resolve().parent
DEPENDENCIES = (ROOT / 'src/rtl/common/operand_isolation.sv',)
PROFILES = (
    ('fp16', DEFAULTS | dict(EXP_WIDTH=5, MANTISSA_WIDTH=10)),
    ('bf16', DEFAULTS | dict(EXP_WIDTH=8, MANTISSA_WIDTH=7)),
    ('fp8_e4m3', DEFAULTS | dict(EXP_WIDTH=4, MANTISSA_WIDTH=3)),
    ('fp8_e5m2', DEFAULTS | dict(EXP_WIDTH=5, MANTISSA_WIDTH=2)),
    ('fp32', DEFAULTS | dict(EXP_WIDTH=8, MANTISSA_WIDTH=23)),
    ('e2m1', DEFAULTS | dict(EXP_WIDTH=2, MANTISSA_WIDTH=1)),
)
INVALID = (
    *(
        (f'{name.lower()}_{label}', {name: value})
        for name, cases in (
            ('EXP_WIDTH', (('one', 1), ('wide', 12), ('negative', -1), ('x', "32'bx"),
                           ('z', "32'bz"))),
            ('MANTISSA_WIDTH', (('zero', 0), ('wide', 53), ('negative', -1), ('x', "32'bx"),
                                ('z', "32'bz"))),
        )
        for label, value in cases
    ),
)


def simulate(args, build, rtl, parameters, seed):
    prefix = '-Pfp_multiplier.' if args.sim == 'icarus' else '-pvalue+fp_multiplier.'
    flags = ' '.join(shlex.quote(f'{prefix}{key}={value}') for key, value in parameters.items())
    return run_simulation(
        args, ROOT, TEST_DIR, 'fp_multiplier', 'test_fp_multiplier',
        'FpMultiplierTest', build, ' '.join(map(str, (*DEPENDENCIES, rtl))),
        parameters=parameters, compile_args=f'{args.compile_args} {flags}',
        environment={
            **{f'FP_MULTIPLIER_{key}': str(value) for key, value in parameters.items()},
            'FP_MULTIPLIER_SEED': str(seed),
            'FP_MULTIPLIER_RANDOM_CYCLES': str(args.random_cycles),
            'FP_MULTIPLIER_CHECK_INTERNALS': '1',
        },
    )


def main():
    args = parse_args('fp_multiplier', __doc__, profiles=[name for name, _ in PROFILES],
                      seed=20261216, rtl_category='building_blocks')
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
                passed_test(results, 'FpMultiplierTest', 'test_fp_multiplier')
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
            parameter_guard(args, build, rtl, 'fp_multiplier', name, p,
                            'fp_multiplier_parameters_must_be_valid',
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
        finish_summary(output, summary, 'FP multiplier')
    return 0 if summary['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
