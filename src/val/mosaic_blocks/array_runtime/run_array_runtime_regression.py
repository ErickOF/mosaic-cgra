"""Array + runtime controller campaign: kernels launched, run and released by hardware policy."""
import importlib.util
import json
from pathlib import Path
import sys
import tomllib
ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT/'src/val'), str(HERE.parent), str(ROOT/'src/val/lib')]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT/path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


array_generator = load('array_generator', 'src/gen/array/generate.py')
wrapper_generator = load('array_runtime_generator', 'src/gen/array_runtime/generate.py')
from mosaic_uvm.regression import (parse_args, require_simulator, run_simulation, passed_test,
    verification_hashes, finish_summary, campaign_status)
# name -> (array descriptor, wrapper parameters, sequence mode)
PROFILES = {
    'mvp': ('mvp.toml', {}, 'mvp'),
    'elastic': ('elastic.toml', {'RT_ENABLE_RESOURCE_RESIZING': 1}, 'elastic'),
    'sparing': ('elastic.toml', {'RT_ENABLE_RESOURCE_RESIZING': 1}, 'sparing'),
    'safe_resize': ('elastic.toml', {'RT_ENABLE_RESOURCE_RESIZING': 1}, 'safe_resize'),
}


def run_profile(args, build, name):
    descriptor, parameters, mode = PROFILES[name]
    target = build/name
    target.mkdir(parents=True, exist_ok=True)
    text = tomllib.loads((ROOT/'src/gen/array'/descriptor).read_text())
    path = target/'descriptor.toml'
    path.write_text(array_generator.toml_text(text))
    artifacts = target/'architecture'
    contract = array_generator.generate(path, target/'array.sv', artifacts)
    wrapper = target/'wrapper'
    wrapper_generator.generate(artifacts, target/'array_runtime.sv', wrapper, array_rtl=target/'array.sv')
    sources = ' '.join(str(ROOT/line) if not line.startswith('/') else line
                       for line in (wrapper/'sources.f').read_text().split())
    flag = '-P' if args.sim == 'icarus' else '-pvalue+'
    overrides = ' '.join(f'{flag}array_runtime.{key}={value}' for key, value in parameters.items())
    result, log, xml, coverage = run_simulation(args, ROOT, HERE, 'array_runtime',
        'test_array_runtime', 'ArrayRuntimeTest', target/'simulation', sources,
        compile_args=(args.compile_args+' '+overrides).strip(), parameters=parameters, environment={
            'ARRAY_ARTIFACTS': str(artifacts), 'ARRAY_RUNTIME_ARTIFACTS': str(wrapper),
            'ARRAY_SEED': str(args.seed), 'ARRAY_RANDOM_CYCLES': str(args.random_cycles),
            'ARRAY_RUNTIME_MODE': mode})
    row = dict(name=name, status='FAIL', log=str(log))
    try:
        if result.returncode:
            raise ValueError(f'make exited {result.returncode}')
        passed_test(xml, 'ArrayRuntimeTest', 'test_array_runtime')
        data = json.loads(coverage.read_text())
        if data['status'] != 'PASS' or not all(data['goals'].values()):
            raise ValueError('Missing required coverage')
        row.update(data, coverage=str(coverage))
    except (OSError, ValueError, KeyError) as error:
        row['error'] = str(error)
        print('\n'.join(log.read_text().splitlines()[-30:]), flush=True)
    print(name, row['status'], flush=True)
    return row


def main():
    args = parse_args('array_runtime', __doc__, profiles=tuple(PROFILES), seed=20261220,
                      rtl_category='mosaic_blocks')
    build = args.build_dir.resolve()
    build.mkdir(parents=True, exist_ok=True)
    summary = dict(status='NOT_RUN', framework='PyUVM', simulator=args.sim, profiles=[],
        validation_mode='Python-only', synthesis='Design Compiler (deferred)', lint='NOT_RUN')
    try:
        require_simulator(args)
        summary['verification_sha256'] = verification_hashes(HERE)
        for name in [n for n in PROFILES if not args.case or n in args.case]:
            summary['profiles'].append(run_profile(args, build, name))
        summary['status'] = campaign_status(summary['profiles'], True)
    except (OSError, ValueError, KeyError) as error:
        summary['error'] = str(error)
    finally:
        finish_summary(build/'summary.json', summary, 'Array runtime')
    return 0 if summary['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
