#!/usr/bin/env python3
"""Run the cluster or array power sequencing test under VCS NLP with the real UPF.

STATUS: NOT_RUN in this repository's container (no VCS). The command line follows the VCS NLP
conventions (-upf, -debug_access) and the cocotb VCS runner; check the flags against the VCS
release in use. Without VCS the script prints NOT_RUN and exits 2, so it is never mistaken for a pass.

  cluster  cluster_power_domain + src/upf/mosaic_cluster_pg.upf, test_cluster_power_domain
  array    power-gated Array-MVP + src/upf/mosaic_array_pg.upf, test_array_power

NLP applies the supply, isolation, retention and level-shifter semantics itself, so the
emulation wrapper (MOSAIC_UPF_PA) is not used. Violations appear in the VCS log as UPF_* messages;
the script fails when the log contains an error or a 'UPF_ERROR' / 'Error-' line.
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UPF_DIR = ROOT / 'src/upf'


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('target', choices=('cluster', 'array'))
    parser.add_argument('--build-dir', type=Path, default=ROOT / 'build/vcs/upf_nlp')
    parser.add_argument('--vcs-flag', action='append', default=[], help='extra VCS compile flag')
    args = parser.parse_args()
    if not shutil.which('vcs'):
        print('upf-vcs-nlp: NOT_RUN (vcs is not installed)')
        return 2
    from cocotb_tools.runner import get_runner
    build = args.build_dir / args.target
    build.mkdir(parents=True, exist_ok=True)
    if args.target == 'cluster':
        listing = ROOT / 'src/gen/cluster_pg/generated/sources.f'
        top, module, directory = 'cluster_power_domain', 'test_cluster_power_domain', 'cluster_power_domain'
        upf = UPF_DIR / 'mosaic_cluster_pg.upf'
        sources = [ROOT / line for line in listing.read_text().split()]
    else:
        import importlib.util
        spec = importlib.util.spec_from_file_location('array_generator', ROOT / 'src/gen/array/generate.py')
        generator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generator)
        generator.generate(ROOT / 'src/gen/array/mvp_pg.toml', build / 'array.sv', build / 'architecture')
        sources = [ROOT / line for line in (build / 'architecture/sources.f').read_text().split()]
        os.environ.update(ARRAY_RTL=str(build / 'array.sv'), ARRAY_CLUSTERS='2')
        top, module, directory = 'array', 'test_array_power', 'array_power'
        upf = UPF_DIR / 'mosaic_array_pg.upf'
        os.environ['MOSAIC_ARRAY_CLUSTERS'] = '2'
    test_dir = ROOT / 'src/val/mosaic_blocks' / directory
    sys.path.insert(0, str(test_dir))
    os.environ['MOSAIC_UPF_PA'] = '0'
    runner = get_runner('vcs')
    runner.build(sources=sources, hdl_toplevel=top, build_dir=build / 'sim', always=True,
                 build_args=['-sverilog', '-upf', str(upf), '-debug_access+all', *args.vcs_flag])
    runner.test(hdl_toplevel=top, test_module=module, test_dir=test_dir, build_dir=build / 'sim',
                results_xml=build / 'sim/results.xml')
    log = '\n'.join(p.read_text(errors='replace') for p in (build / 'sim').glob('*.log'))
    bad = [line for line in log.splitlines() if 'UPF_ERROR' in line or line.startswith('Error-')]
    print('\n'.join(bad[:20]) or f'upf-vcs-nlp {args.target}: no NLP errors in the log')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
