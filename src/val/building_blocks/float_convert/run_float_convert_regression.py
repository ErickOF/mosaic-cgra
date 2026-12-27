"""Run the FP16/BF16 fixed-point conversion matrix and its parameter guards."""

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
from float_convert.config import DEFAULTS

ROOT = Path(__file__).resolve().parents[4]
TEST_DIR = Path(__file__).resolve().parent
DEPENDENCIES = ()
PROFILES = (
    ('fp16_q8_8', DEFAULTS | dict(EXP_WIDTH=5, MANTISSA_WIDTH=10, FIXED_WIDTH=16, FRACTION_WIDTH=8)),
    ('bf16_q8_8', DEFAULTS | dict(EXP_WIDTH=8, MANTISSA_WIDTH=7, FIXED_WIDTH=16, FRACTION_WIDTH=8)),
    ('fp16_q32_31', DEFAULTS | dict(EXP_WIDTH=5, MANTISSA_WIDTH=10, FIXED_WIDTH=32,
                                    FRACTION_WIDTH=31)),
    ('fp16_q32_4', DEFAULTS | dict(EXP_WIDTH=5, MANTISSA_WIDTH=10, FIXED_WIDTH=32,
                                   FRACTION_WIDTH=4)),
    ('bf16_q24_12', DEFAULTS | dict(EXP_WIDTH=8, MANTISSA_WIDTH=7, FIXED_WIDTH=24,
                                    FRACTION_WIDTH=12)),
    ('fp16_int8', DEFAULTS | dict(EXP_WIDTH=5, MANTISSA_WIDTH=10, FIXED_WIDTH=8,
                                  FRACTION_WIDTH=0)),
    ('fp32_q64_20', DEFAULTS | dict(EXP_WIDTH=8, MANTISSA_WIDTH=23, FIXED_WIDTH=64,
                                    FRACTION_WIDTH=20)),
)
INVALID = (
    *(
        (f'{name.lower()}_{label}', {name: value})
        for name, cases in (
            ('EXP_WIDTH', (('one', 1), ('wide', 12), ('x', "32'bx"), ('z', "32'bz"))),
            ('MANTISSA_WIDTH', (('zero', 0), ('wide', 53), ('x', "32'bx"), ('z', "32'bz"))),
            ('FIXED_WIDTH', (('one', 1), ('wide', 65), ('x', "32'bx"))),
            ('FRACTION_WIDTH', (('negative', -1), ('full', 16), ('x', "32'bx"))),
        )
        for label, value in cases
    ),
)


def simulate(args, build, rtl, parameters, seed):
    prefix = '-Pfloat_convert.' if args.sim == 'icarus' else '-pvalue+float_convert.'
    flags = ' '.join(shlex.quote(f'{prefix}{key}={value}') for key, value in parameters.items())
    return run_simulation(
        args, ROOT, TEST_DIR, 'float_convert', 'test_float_convert',
        'FloatConvertTest', build, ' '.join(map(str, (*DEPENDENCIES, rtl))),
        parameters=parameters, compile_args=f'{args.compile_args} {flags}',
        environment={
            **{f'FLOAT_CONVERT_{key}': str(value) for key, value in parameters.items()},
            'FLOAT_CONVERT_SEED': str(seed),
            'FLOAT_CONVERT_RANDOM_CYCLES': str(args.random_cycles),
        },
    )


def main():
    args = parse_args('float_convert', __doc__, profiles=[name for name, _ in PROFILES],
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
                passed_test(results, 'FloatConvertTest', 'test_float_convert')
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
            parameter_guard(args, build, rtl, 'float_convert', name, p,
                            'float_convert_parameters_must_be_valid',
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
        finish_summary(output, summary, 'Float convert')
    return 0 if summary['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
