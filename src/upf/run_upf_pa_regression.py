"""Power-aware emulation regression for the tile power intent (spec 11.23).

For every tile class with a power validation profile, this generates the
emulation files from src/upf/mosaic_tile_pg.upf (check_upf.py --emit-pa), then
runs that class's own PyUVM regression case with the tile copy that carries the
UPF clamps and the extra top-level emulation module. A case passes when the
class regression passes, the emulation saw at least one power-off and, for
retention profiles, one save and restore, and it reported no sequencing,
clamp or X-leak violation.
"""
import argparse
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_upf  # noqa: E402

ROOT = check_upf.ROOT
# SFT has no power sequence in its regression yet; it is checked statically.
CLASSES = ('bct', 'vct', 'mst')
SUMMARY = re.compile(r'MOSAIC_UPF_PA summary off=(\d+) on=(\d+) saves=(\d+) restores=(\d+) '
                     r'clamped_cycles=(\d+) state=(\d+) violations=(\d+)')


def run_class(args, cls):
    build = args.build_dir / cls
    emulation = build / 'emulation'
    parameters = check_upf.profile_parameters(cls, 'power')
    checker, result = check_upf.analyze(cls, bool(parameters.get('SUPPORT_RETENTION')), parameters)
    row = dict(tile_class=cls, status='FAIL', static_checks=len(checker.rows))
    if not checker.passed or result is None:
        row['error'] = [r for r in checker.rows if r['status'] != 'PASS']
        return row
    emulation.mkdir(parents=True, exist_ok=True)
    check_upf.emit_pa(result[1], emulation / 'mosaic_upf_pa.sv')
    check_upf.emit_isolated_tile(result[1], cls, emulation / f'{cls}.sv')
    top = '-top mosaic_upf_pa' if args.sim == 'vcs' else '-s mosaic_upf_pa'
    command = [sys.executable, str(ROOT / f'src/val/mosaic_blocks/{cls}/run_{cls}_regression.py'),
               '--sim', args.sim, '--build-dir', str(build / 'regression'), '--case', 'power',
               '--rtl', str(emulation / f'{cls}.sv'), '--seed', str(args.seed),
               f'--compile-args={args.compile_args} {emulation / "mosaic_upf_pa.sv"} {top}',
               '--make', args.make]
    log = build / 'regression.log'
    with log.open('w', encoding='utf-8') as handle:
        process = subprocess.run(command, stdout=handle, stderr=subprocess.STDOUT)
    simulation = build / 'regression/power/simulation.log'
    text = simulation.read_text(errors='replace') if simulation.exists() else ''
    match = SUMMARY.search(text)
    row.update(log=str(log), simulation_log=str(simulation), regression_exit=process.returncode)
    if not match:
        row['error'] = 'no MOSAIC_UPF_PA summary in the simulation log'
        return row
    off, on, saves, restores, clamped, state, violations = map(int, match.groups())
    row.update(power_off=off, power_on=on, saves=saves, restores=restores,
               clamped_cycles=clamped, sequential_elements=state, violations=violations)
    retention = bool(parameters.get('SUPPORT_RETENTION'))
    ok = (process.returncode == 0 and violations == 0 and off >= 1 and on >= off and
          (not retention or (saves >= 1 and restores >= 1)))
    row['status'] = 'PASS' if ok else 'FAIL'
    return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--sim', choices=('icarus', 'vcs'), default='icarus')
    parser.add_argument('--build-dir', type=Path, required=True)
    parser.add_argument('--class', dest='cls', choices=CLASSES, action='append')
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--compile-args', default='')
    parser.add_argument('--make', default='make')
    parser.add_argument('--jobs', type=int, default=3)
    args = parser.parse_args(argv)
    args.build_dir = args.build_dir.resolve()
    classes = args.cls or list(CLASSES)
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        rows = list(pool.map(lambda cls: run_class(args, cls), classes))
    status = 'PASS' if all(r['status'] == 'PASS' for r in rows) else 'FAIL'
    summary = dict(schema=1, status=status, simulator=args.sim, upf=str(check_upf.TILE_UPF.relative_to(ROOT)),
                   generated_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                   evidence='power-aware emulation, not UPF-aware simulation signoff',
                   cases=rows)
    args.build_dir.mkdir(parents=True, exist_ok=True)
    (args.build_dir / 'summary.json').write_text(json.dumps(summary, indent=1) + '\n')
    for row in rows:
        print(f"{row['tile_class']}: {row['status']}", {k: row[k] for k in (
            'power_off', 'saves', 'restores', 'violations') if k in row})
    print(f'UPF power-aware emulation {status}: {args.build_dir / "summary.json"}')
    return 0 if status == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main())
