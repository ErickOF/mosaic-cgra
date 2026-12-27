"""ARRAY_POWER_REQUEST regression: array with one cluster_power_domain per cluster.

Generates the power-gated Array-MVP (2 clusters) and Array-Balanced (4 clusters) profiles
into the build directory and runs test_array_power.py on each with Icarus. The platform
(switch, isolation, retention, SRAM and rail acknowledgements) is modeled in the test.
"""
import argparse
import importlib.util
import json
import os
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('array_generator', ROOT / 'src/gen/array/generate.py')
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)
PROFILES = {'mvp_pg': ('mvp_pg.toml', 2), 'balanced_pg': ('balanced_pg.toml', 4),
            'balanced_pg_rails': ('balanced_pg_rails.toml', 4)}


def run(name, build):
    from cocotb_tools.runner import get_runner
    descriptor, clusters = PROFILES[name]
    target = build / name
    target.mkdir(parents=True, exist_ok=True)
    artifacts = target / 'architecture'
    contract = generator.generate(ROOT / 'src/gen/array' / descriptor, target / 'array.sv', artifacts)
    os.environ['ARRAY_RAILS'] = ','.join(str(r) for r in generator.rails(contract['descriptor']))
    sources = [ROOT / line for line in (artifacts / 'sources.f').read_text().split()]
    os.environ.update(ARRAY_RTL=str(target / 'array.sv'), ARRAY_CLUSTERS=str(clusters))
    sys.path.insert(0, str(HERE))
    runner = get_runner('icarus')
    runner.build(sources=sources, hdl_toplevel='array', build_dir=target / 'sim', build_args=['-g2012'],
                 always=True, waves=False, timescale=('1ns', '1ps'))
    results = runner.test(hdl_toplevel='array', test_module='test_array_power', test_dir=HERE,
                          build_dir=target / 'sim', results_xml=target / 'sim' / 'results.xml', waves=False)
    from cocotb_tools.runner import get_results
    passed, failed = get_results(Path(results))
    return failed == 0 and passed > 0


def elaborate_system(build):
    """System-RTL with power_gating = true must elaborate with the platform ports exposed."""
    import subprocess
    spec = importlib.util.spec_from_file_location('system_generator', ROOT / 'src/gen/system/generate.py')
    system = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(system)
    target = build / 'system_pg'
    target.mkdir(parents=True, exist_ok=True)
    system.generate(ROOT / 'src/gen/system/rtl_pg.toml', target / 'system.sv', target / 'architecture')
    sources = [str(ROOT / line) for line in (target / 'architecture/sources.f').read_text().split()]
    ports = (target / 'system.sv').read_text()
    assert 'i_platform_pg_power_good' in ports and 'o_array_power_busy' in ports
    result = subprocess.run(['iverilog', '-g2012', '-s', 'system', '-o', str(target / 'system.vvp'), *sources],
                            capture_output=True, text=True)
    print(result.stderr[-2000:] if result.returncode else 'system power_gating elaboration: PASS')
    return result.returncode == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-dir', type=Path, default=ROOT / 'build/icarus/array/power_regression')
    parser.add_argument('--profile', choices=sorted(PROFILES), action='append')
    args = parser.parse_args()
    ok = True
    summary = {}
    for name in args.profile or PROFILES:
        summary[name] = run(name, args.build_dir)
        print(f'array power {name}: {"PASS" if summary[name] else "FAIL"}')
        ok &= summary[name]
    summary['system_pg_elaboration'] = elaborate_system(args.build_dir)
    ok &= summary['system_pg_elaboration']
    args.build_dir.mkdir(parents=True, exist_ok=True)
    (args.build_dir / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
