"""Run the SFT softmax unit (log, erf, atan2, sigmoid, tanh) geometry matrix."""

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
DEFAULTS = dict(INPUT_WIDTH=16, INPUT_FRACTION_WIDTH=8, OUTPUT_WIDTH=16,
                OUTPUT_FRACTION_WIDTH=12, ASYNC_RESET=0)

ROOT = Path(__file__).resolve().parents[4]
TEST_DIR = Path(__file__).resolve().parent
DEPENDENCIES = (ROOT / 'src/rtl/common/dff.sv',
                ROOT / 'src/rtl/building_blocks/generated/sft_math_tables_pkg.sv')
PROFILES = (
    ('default', DEFAULTS),
    ('narrow', DEFAULTS | dict(INPUT_WIDTH=8, INPUT_FRACTION_WIDTH=4, OUTPUT_WIDTH=10,
                               OUTPUT_FRACTION_WIDTH=7, ASYNC_RESET=1)),
    ('wide', DEFAULTS | dict(INPUT_WIDTH=24, INPUT_FRACTION_WIDTH=12, OUTPUT_WIDTH=32,
                             OUTPUT_FRACTION_WIDTH=24)),
    ('integer_input', DEFAULTS | dict(INPUT_WIDTH=6, INPUT_FRACTION_WIDTH=0)),
)
INVALID = (
    ('input_wide', dict(INPUT_WIDTH=29)),
    ('fraction_equals_width', dict(INPUT_WIDTH=8, INPUT_FRACTION_WIDTH=8)),
    ('output_fraction_wide', dict(OUTPUT_WIDTH=32, OUTPUT_FRACTION_WIDTH=25)),
    ('input_x', dict(INPUT_WIDTH="32'bx")),
    ('output_z', dict(OUTPUT_WIDTH="32'bz")),
)


def simulate(args, build, rtl, parameters, seed):
    prefix = '-Psft_softmax_unit.' if args.sim == 'icarus' else '-pvalue+sft_softmax_unit.'
    flags = ' '.join(shlex.quote(f'{prefix}{key}={value}') for key, value in parameters.items())
    return run_simulation(
        args, ROOT, TEST_DIR, 'sft_softmax_unit', 'test_sft_softmax_unit',
        'SftSoftmaxUnitTest', build, ' '.join(map(str, (*DEPENDENCIES, rtl))),
        parameters=parameters, compile_args=f'{args.compile_args} {flags}',
        environment={
            **{f'SFT_SOFTMAX_UNIT_{key}': str(value) for key, value in parameters.items()},
            'SFT_SOFTMAX_UNIT_SEED': str(seed),
            'SFT_SOFTMAX_UNIT_RANDOM_CYCLES': str(args.random_cycles),
        },
    )


def main():
    args = parse_args('sft_softmax_unit', __doc__, profiles=[name for name, _ in PROFILES],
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
                passed_test(results, 'SftSoftmaxUnitTest', 'test_sft_softmax_unit')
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
            parameter_guard(args, build, rtl, 'sft_softmax_unit', name, p,
                            'sft_softmax_unit_parameters_must_be_valid',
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
        finish_summary(output, summary, 'SFT softmax unit')
    return 0 if summary['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
