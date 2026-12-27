"""Power-aware emulation regression for the cluster power intent (spec 11.7, 11.12, 11.23).

Generates the emulation files from src/upf/mosaic_cluster_pg.upf
(check_cluster_upf.py --emit-pa) and runs the cocotb test of cluster_power_domain
on them with Icarus: boot, ACTIVE, two DVFS points, RETENTION round trip with
the scratchpad array on its retain rail, OFF round trip. A case passes when the
test passes and the emulation reports no violation, at least two supply losses,
a restore of all four retention groups, one array rail loss, two rail moves and
an intact scratchpad after retention. Two negative controls (no retention, no
SRAM retain rail) must fail.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_upf  # noqa: E402
import check_cluster_upf as cluster  # noqa: E402

ROOT = check_upf.ROOT
TEST_DIR = ROOT / 'src/val/mosaic_blocks/cluster_power_domain'
SUMMARY = re.compile(r'MOSAIC_CLUSTER_UPF_PA summary off=(\d+) on=(\d+) saves=(\d+) restores=(\d+) '
                     r'periph_off=(\d+) array_off=(\d+) dvfs=(\d+) clamped_cycles=(\d+) '
                     r'sram_checks=(\d+) sram_mismatch=(\d+) state=(\d+) violations=(\d+)')
KEYS = ('power_off', 'power_on', 'saves', 'restores', 'periph_off', 'array_off', 'dvfs',
        'clamped_cycles', 'sram_checks', 'sram_mismatch', 'sequential_elements', 'violations')


def worker(args):
    """Build and run one emulation inside this process (called through --worker)."""
    from cocotb_tools.runner import get_runner
    os.environ['MOSAIC_UPF_PA'] = '1'
    sources = [Path(line) for line in args.sources.read_text().split()]
    runner = get_runner('icarus')
    runner.build(sources=sources, hdl_toplevel=cluster.TOP, build_dir=args.build, build_args=['-g2012'],
                 always=True, waves=False, timescale=('1ns', '1ps'))
    runner.test(hdl_toplevel=cluster.TOP, test_module='test_cluster_power_domain', test_dir=TEST_DIR,
                build_dir=args.build, results_xml=args.build / 'results.xml', waves=False)
    return 0


def run_case(args, name, negative):
    build = args.build_dir / name
    emulation = build / 'emulation'
    checker, result = cluster.analyze()
    row = dict(case=name, status='FAIL', static_checks=len(checker.rows), negative_control=bool(negative))
    if not checker.passed or result is None:
        row['error'] = [r for r in checker.rows if r['status'] != 'PASS']
        return row
    emulation.mkdir(parents=True, exist_ok=True)
    cluster.emit_pa(result[1], emulation / 'mosaic_cluster_upf_pa.sv', negative)
    cluster.emit_isolated_wrapper(result[1], emulation / 'cluster_power_domain.sv', True)
    cluster.emit_isolated_cluster(result[1], emulation / 'cluster_pg_core.sv')
    override = {'cluster_pg_core.sv': emulation / 'cluster_pg_core.sv', 'cluster_power_domain.sv': emulation / 'cluster_power_domain.sv'}
    paths = [override.get(p.name, p) for p in cluster.source_paths()] + [emulation / 'mosaic_cluster_upf_pa.sv']
    listing = build / 'sources.f'
    listing.write_text('\n'.join(str(p) for p in paths) + '\n')
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(TEST_DIR), os.environ.get('PYTHONPATH', '')]),
               MOSAIC_UPF_EXPECT_RETENTION='0' if negative == 'no_retention' else '1')
    log = build / 'simulation.log'
    with log.open('w', encoding='utf-8') as handle:
        process = subprocess.run([sys.executable, str(Path(__file__)), '--worker', '--sources', str(listing),
                                  '--build', str(build / 'sim')], stdout=handle, stderr=subprocess.STDOUT, env=env)
    text = log.read_text(errors='replace')
    match = SUMMARY.search(text)
    row.update(log=str(log), simulator_exit=process.returncode)
    if not match:
        row['error'] = 'no MOSAIC_CLUSTER_UPF_PA summary in the simulation log'
        return row
    row.update(dict(zip(KEYS, map(int, match.groups()))))
    test_passed = bool(re.search(r'TESTS=(\d+) PASS=\1 FAIL=0', text))
    clean = (row['violations'] == 0 and row['sram_mismatch'] == 0 and row['power_off'] >= 2 and
             row['restores'] >= 4 and row['array_off'] >= 1 and row['dvfs'] >= 2 and row['sram_checks'] >= 1)
    row['test_passed'] = test_passed
    if negative:
        # A negative control must be detected by the emulation or by the test itself.
        row['detected'] = not (test_passed and clean)
        row['status'] = 'PASS' if row['detected'] else 'FAIL'
    else:
        row['status'] = 'PASS' if test_passed and clean else 'FAIL'
    return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--build-dir', type=Path)
    parser.add_argument('--worker', action='store_true')
    parser.add_argument('--sources', type=Path)
    parser.add_argument('--build', type=Path)
    parser.add_argument('--no-negative', action='store_true', help='skip the negative controls')
    args = parser.parse_args(argv)
    if args.worker:
        return worker(args)
    if args.build_dir is None:
        parser.error('--build-dir is required')
    args.build_dir = args.build_dir.resolve()
    cases = [('power_domain', None)]
    if not args.no_negative:
        cases += [('negative_no_retention', 'no_retention'), ('negative_no_sram_rail', 'no_sram_rail')]
    rows = [run_case(args, name, negative) for name, negative in cases]
    status = 'PASS' if all(r['status'] == 'PASS' for r in rows) else 'FAIL'
    summary = dict(schema=1, status=status, simulator='icarus', upf=str(cluster.UPF.relative_to(ROOT)),
                   generated_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                   evidence='power-aware emulation, not UPF-aware simulation signoff', cases=rows)
    args.build_dir.mkdir(parents=True, exist_ok=True)
    (args.build_dir / 'summary.json').write_text(json.dumps(summary, indent=1) + '\n')
    for row in rows:
        print(f"{row['case']}: {row['status']}", {k: row[k] for k in (
            'power_off', 'saves', 'restores', 'array_off', 'dvfs', 'sram_mismatch', 'violations') if k in row})
    print(f'UPF cluster power-aware emulation {status}: {args.build_dir / "summary.json"}')
    return 0 if status == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
