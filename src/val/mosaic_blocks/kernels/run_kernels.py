"""Build a tile profile and run its kernel programs: make kernels-regression SIM=icarus."""
import json
import os
from pathlib import Path
import shlex
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'lib'))
from mosaic_uvm.regression import parse_args, passed_test, require_simulator, run_simulation
ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / 'vct'))
sys.path.insert(0, str(HERE.parent / 'bct'))
sys.path.insert(0, str(HERE.parent / 'mst'))
BLOCKS = HERE.parent


def sft_profile():
    sys.path.insert(0, str(ROOT / 'src/gen/sft'))
    sys.path.insert(0, str(BLOCKS))
    from contract import profile
    return profile(FU_PROFILE=3, SUPPORT_SOFTMAX=1, SUPPORT_FUNCTIONS=31, SUPPORT_TRIG=1)


def run_sft(args, build):
    from sft.dependencies import DEPENDENCIES
    from generate import generate
    p = sft_profile()
    generate(p, build / 'profile.json')
    prefix = '-Psft.' if args.sim == 'icarus' else '-pvalue+sft.'
    values = dict(p)
    for mask, ports in (('INPUT_ELASTIC_MASK', 'DATA_INPUT_PORTS'), ('OUTPUT_ELASTIC_MASK', 'DATA_OUTPUT_PORTS')):
        values[mask] = f"{p[ports]}'d{p[mask]}"
    flags = ' '.join(shlex.quote(f'{prefix}{k}={v}') for k, v in values.items())
    rtl = ROOT / 'src/rtl/mosaic_blocks/sft.sv'
    sources = ' '.join(str(ROOT / f'src/rtl/{n}.sv') for n in DEPENDENCIES) + f' {rtl}'
    report = build / 'kernels.json'
    result, log, results, coverage = run_simulation(
        args, ROOT, HERE, 'sft', 'test_sft_kernels', 'SftKernelTest', build, sources, parameters=p,
        compile_args=f'{args.compile_args} {flags}',
        environment={**{f'SFT_{k}': str(v) for k, v in p.items()}, 'SFT_SEED': str(args.seed),
                     'SFT_RANDOM_CYCLES': '1000', 'KERNEL_REPORT_FILE': str(report)})
    ok = result.returncode == 0
    if ok:
        passed_test(results, 'SftKernelTest', 'test_sft_kernels')
    return ok, log, report


def run_vct(args, build, label='int8', kernel_set=''):
    from vct.dependencies import DEPENDENCIES
    from vct.defaults import PORTS
    import run_vct_regression as rv
    overrides = VCT_PROFILES[label]
    _, p = rv.profile(label, **overrides)
    prefix = '-Pvct.' if args.sim == 'icarus' else '-pvalue+vct.'
    values = dict(p)
    for mask, ports in (('INPUT_ELASTIC_MASK', 'DATA_INPUT_PORTS'), ('OUTPUT_ELASTIC_MASK', 'DATA_OUTPUT_PORTS')):
        values[mask] = f"{p[ports]}'d{p[mask]}"
    flags = ' '.join(shlex.quote(f'{prefix}{k}={v}') for k, v in values.items())
    rtl = ROOT / 'src/rtl/mosaic_blocks/vct.sv'
    sources = ' '.join(str(ROOT / f'src/rtl/{n}.sv') for n in DEPENDENCIES) + f' {rtl} ' + ' '.join(map(str, rv.ASSERTIONS))
    report = build / 'kernels.json'
    result, log, results, coverage = run_simulation(
        args, ROOT, HERE, 'vct', 'test_vct_kernels', 'VctKernelTest', build, sources, parameters=p,
        compile_args=f'{args.compile_args} {flags} {rv.assertion_defines(args)}',
        environment={**{f'VCT_{k}': str(v) for k, v in p.items()}, 'VCT_SEED': str(args.seed),
                     'VCT_RANDOM_CYCLES': '1000', 'KERNEL_REPORT_FILE': str(report),
                     'KERNEL_SET': kernel_set})
    ok = result.returncode == 0
    if ok:
        passed_test(results, 'VctKernelTest', 'test_vct_kernels')
    return ok, log, report


def run_bct(args, build, label='kernels'):
    from bct.dependencies import DEPENDENCIES as NAMES
    import run_bct_regression as rb
    _, p = rb.profile(label, **BCT_PROFILE)
    prefix = '-Pbct.' if args.sim == 'icarus' else '-pvalue+bct.'
    values = dict(p)
    for mask, ports in (('INPUT_ELASTIC_MASK', 'DATA_INPUT_PORTS'), ('OUTPUT_ELASTIC_MASK', 'DATA_OUTPUT_PORTS')):
        values[mask] = f"{p[ports]}'d{p[mask]}"
    flags = ' '.join(shlex.quote(f'{prefix}{k}={v}') for k, v in values.items())
    rtl = ROOT / 'src/rtl/mosaic_blocks/bct.sv'
    sources = ' '.join(str(ROOT / f'src/rtl/{n}.sv') for n in NAMES) + f' {rtl} ' + ' '.join(map(str, rb.ASSERTIONS))
    report = build / 'kernels.json'
    result, log, results, coverage = run_simulation(
        args, ROOT, HERE, 'bct', 'test_bct_kernels', 'BctKernelTest', build, sources, parameters=p,
        compile_args=f'{args.compile_args} {flags} {rb.assertion_defines(args)}',
        environment={**{f'BCT_{k}': str(v) for k, v in p.items()}, 'BCT_SEED': str(args.seed),
                     'BCT_RANDOM_CYCLES': '1000', 'KERNEL_REPORT_FILE': str(report)})
    ok = result.returncode == 0
    if ok:
        passed_test(results, 'BctKernelTest', 'test_bct_kernels')
    return ok, log, report


def run_mst(args, build, label='kernels'):
    from mst.dependencies import DEPENDENCIES as NAMES
    import run_mst_regression as rm
    _, p = rm.profile(label, **MST_PROFILE)
    prefix = '-Pmst.' if args.sim == 'icarus' else '-pvalue+mst.'
    values = dict(p)
    for mask, ports in (('INPUT_ELASTIC_MASK', 'NUM_STREAM_INPUTS'), ('OUTPUT_ELASTIC_MASK', 'NUM_STREAM_OUTPUTS')):
        values[mask] = f"{p[ports]}'d{p[mask]}"
    flags = ' '.join(shlex.quote(f'{prefix}{k}={v}') for k, v in values.items())
    rtl = ROOT / 'src/rtl/mosaic_blocks/mst.sv'
    sources = ' '.join(str(ROOT / f'src/rtl/{n}.sv') for n in NAMES) + f' {rtl}'
    report = build / 'kernels.json'
    result, log, results, coverage = run_simulation(
        args, ROOT, HERE, 'mst', 'test_mst_kernels', 'MstKernelTest', build, sources, parameters=p,
        compile_args=f'{args.compile_args} {flags}',
        environment={**{f'MST_{k}': str(v) for k, v in p.items()}, 'MST_SEED': str(args.seed),
                     'MST_RANDOM_CYCLES': '1', 'KERNEL_REPORT_FILE': str(report)})
    ok = result.returncode == 0
    if ok:
        passed_test(results, 'MstKernelTest', 'test_mst_kernels')
    return ok, log, report


MST_PROFILE = dict(SUPPORT_GATHER=1, SUPPORT_SCATTER=1, SUPPORT_ATOMICS=1, SUPPORT_3D=1, SUPPORT_CIRCULAR=1,
                   NUM_STORE_CHANNELS=2)


BCT_PROFILE = dict(FU_PROFILE=2, EXTENSION_PROFILE=3, SUPPORTED_FORMATS=1 | 1 << 4, ENABLE_MAC=1)


VCT_PROFILES = {
    'fp32': dict(SUPPORT_FP32=1, ELEMENT_WIDTH=32, ACC_WIDTH=64, NUM_LANES=4, WRITE_SLICE_WIDTH=8,
                 DATA_INPUT_PORTS=3, DATA_OUTPUT_PORTS=2, FU_PROFILE=1, BYPASS_PROFILE=2, CONFIG_WORD_COUNT=64),
    'complex': dict(SUPPORT_COMPLEX=1, SUPPORT_FP32=1, ELEMENT_WIDTH=32, ACC_WIDTH=64, NUM_LANES=4, WRITE_SLICE_WIDTH=8,
                    DATA_INPUT_PORTS=3, DATA_OUTPUT_PORTS=2, FU_PROFILE=1, BYPASS_PROFILE=2, CONFIG_WORD_COUNT=64),
    'mx': dict(SUPPORT_MX=1, FU_PROFILE=2, ELEMENT_WIDTH=8, ACC_WIDTH=32, NUM_LANES=4, WRITE_SLICE_WIDTH=8,
               BYPASS_PROFILE=2, CONFIG_WORD_COUNT=64),
    'prefix': dict(VECTOR_EXTENSION_PROFILE=3, ELEMENT_WIDTH=16, ACC_WIDTH=40, NUM_LANES=4, FU_PROFILE=2,
                   WRITE_SLICE_WIDTH=8, CONFIG_WORD_COUNT=64),
    'fpdot': dict(SUPPORT_FP_DOT=3, ELEMENT_WIDTH=16, ACC_WIDTH=64, NUM_LANES=2, FU_PROFILE=2),
    'int8': dict(FU_PROFILE=2, DATA_INPUT_PORTS=3, SUPPORT_REQUANT=1, VECTOR_EXTENSION_PROFILE=3,
                 CONFIG_WORD_COUNT=64),
}
def run_vct_sets(args, build):
    ok_all, last = True, None
    for label, kset in (('int8', ''), ('fp32', 'fp32'), ('complex', 'complex'), ('mx', 'mx'), ('prefix', 'prefix'), ('int8', 'stencil'), ('fpdot', 'fpdot')):
        if os.getenv('VCT_SETS') and (kset or label) not in os.getenv('VCT_SETS').split(','):
            continue
        ok, log, report = run_vct(args, build / (kset or label), label, kset)
        print('  vct', label, 'PASS' if ok else 'FAIL', log, flush=True)
        ok_all &= ok
        last = log
    return ok_all, last, build


TILES = {'sft': run_sft, 'vct': run_vct_sets, 'bct': run_bct, 'mst': run_mst}


def main():
    args = parse_args('sft', __doc__, seed=20261219)
    only = os.getenv('KERNEL_TILES')
    args.sim_bin_dir = args.sim_bin_dir
    build = args.build_dir.resolve()
    build.mkdir(parents=True, exist_ok=True)
    require_simulator(args)
    status = {}
    for tile, runner in TILES.items():
        if only and tile not in only.split(','):
            continue
        ok, log, report = runner(args, build / tile)
        status[tile] = ok
        print(tile, 'PASS' if ok else 'FAIL', log, flush=True)
        if not ok:
            print('\n'.join(Path(log).read_text().splitlines()[-30:]))
    return 0 if all(status.values()) else 1


if __name__ == '__main__':
    sys.exit(main())
