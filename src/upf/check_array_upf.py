#!/usr/bin/env python3
"""Static checks of mosaic_array_pg.upf against the power-gated array RTL.

For each power-gated array profile (Array-MVP, Array-Balanced) this generates the array, then
checks that
  * every cluster slot is an array_cluster_<i>_pg wrapper (u_cpm, u_cluster, u_cluster/u_sp
    present) loaded with mosaic_cluster_pg.upf in scope u_cluster<i>;
  * the wrapper is the cluster_power_domain the cluster UPF was verified on (same text, port
    widths aside, so the cluster checker's 245 checks carry over);
  * the supply network connects VDD, VSS and one VDD_DVFS<i> per cluster;
  * the always-on array_power_control and the platform hooks (o_pg_*, i_pg_*) are present.
Verification of the sequencing itself is in run_array_power_regression.py and in the cluster
power-aware emulation; neither replaces a UPF-aware simulator or formal low-power checker.
"""
import argparse
import importlib.util
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import check_upf as base  # noqa: E402

UPF = HERE / 'mosaic_array_pg.upf'
PROFILES = {'mvp_pg': 2, 'balanced_pg': 4, 'balanced_pg_rails': 4}
PG_HOOKS = ('power_switch_enable', 'isolation_enable', 'retention_save', 'retention_restore',
            'sram_power_mode', 'rail_point', 'power_state')


def generator():
    spec = importlib.util.spec_from_file_location('array_generator', ROOT / 'src/gen/array/generate.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def elaborate(files):
    from pyslang import driver
    d = driver.Driver()
    d.addStandardArgs()
    words = ['slang', '--top', 'array', '--compat', 'vcs', '--allow-use-before-declare', '-Wnone'] + [str(f) for f in files]
    if not (d.parseCommandLine(' '.join(words), driver.CommandLineOptions()) and
            d.processOptions() and d.parseAllSources()):
        raise SystemExit('pyslang could not parse the power-gated array sources')
    compilation = d.createCompilation()
    compilation.getAllDiagnostics()
    return compilation.getRoot().topInstances[0]


def normalized(text):
    return re.sub(r'\[\d+:0\]', '[W]', text)


def check_profile(name, clusters, checker, work):
    gen = generator()
    target = work / name
    contract = gen.generate(ROOT / 'src/gen/array' / f'{name}.toml', target / 'array.sv', target / 'architecture')
    files = [ROOT / line if not line.startswith('/') else Path(line)
             for line in (target / 'architecture/sources.f').read_text().split()]
    top = elaborate(files)
    ports = {p.name for p in top.body.portList}
    checker.check(f'{name}: array declares power_gating', contract['features']['power_gating'] is True)
    for hook in PG_HOOKS:
        checker.check(f'{name}: platform output o_pg_{hook}', f'o_pg_{hook}' in ports)
    for hook in ('power_good', 'power_switch_ack', 'isolation_ack', 'retention_save_ack',
                 'retention_restore_ack', 'sram_power_ack', 'voltage_ready'):
        checker.check(f'{name}: platform input i_pg_{hook}', f'i_pg_{hook}' in ports)
    checker.check(f'{name}: always-on u_power present', base.resolve_instance(top, 'u_power') is not None)
    reference = normalized((ROOT / 'src/rtl/mosaic_blocks/cluster_power_domain.sv').read_text())
    rails = gen.rails(contract['descriptor'])
    commands = base.record_upf(UPF, {'MOSAIC_ARRAY_CLUSTERS': clusters, 'MOSAIC_ARRAY_RAILS': ' '.join(map(str, rails))})
    loads = [c for c in commands if c[0] == 'load_upf']
    checker.check(f'{name}: one load_upf per cluster', len(loads) == clusters)
    scopes = [o['-scope'][0] for _, o in ((p, o) for _, p, o in loads)]
    for c in range(clusters):
        scope = f'u_cluster{c}'
        checker.check(f'{name}: scope {scope} loaded', scope in scopes)
        wrapper = base.resolve_instance(top, scope)
        checker.check(f'{name}: {scope} is array_cluster_{c}_pg',
                      wrapper is not None and wrapper.body.definition.name == f'array_cluster_{c}_pg')
        for inner in ('u_cpm', 'u_cluster', 'u_cluster/u_sp'):
            checker.check(f'{name}: {scope}/{inner} present', base.resolve_instance(top, f'{scope}/{inner}') is not None)
        text = (target / f'architecture/cluster_{c}/array_cluster_{c}_pg.sv').read_text()
        text = text.replace(f'array_cluster_{c}_pg', 'cluster_power_domain').replace(f'array_cluster_{c}', 'cluster_pg_core')
        checker.check(f'{name}: {scope} wrapper equals the verified cluster_power_domain',
                      normalized(text) == reference)
        connects = {tuple(base.as_list(o['-ports'][0])) for n, _, o in commands if n == 'connect_supply_net'
                    for _ in [0] if '-ports' in o}
        for rail in ('VDD', 'VSS'):
            checker.check(f'{name}: {scope}/{rail} connected', (f'{scope}/{rail}',) in connects)
        checker.check(f'{name}: {scope}/VDD_DVFS on rail {rails[c]}',
                      any(n == 'connect_supply_net' and p == [f'VDD_DVFS{rails[c]}'] and
                          base.as_list(o.get('-ports', [''])[0]) == [f'{scope}/VDD_DVFS'] for n, p, o in commands))
    nets = [p[0] for n, p, _ in commands if n == 'create_supply_net']
    checker.check(f'{name}: one DVFS net per rail', sorted(n for n in nets if n.startswith('VDD_DVFS')) ==
                  sorted(f'VDD_DVFS{r}' for r in set(rails)))
    return dict(clusters=clusters, manifest=contract['manifest_sha256'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--build-dir', type=Path)
    args = parser.parse_args(argv)
    checker = base.Checker()
    summary = {}
    with tempfile.TemporaryDirectory() as tmp:
        work = args.build_dir or Path(tmp)
        for name, clusters in PROFILES.items():
            summary[name] = check_profile(name, clusters, checker, work)
    for row in checker.rows:
        if row['status'] != 'PASS':
            print(f"array: FAIL {row['check']} {row['detail']}")
    print(f"array: {'PASS' if checker.passed else 'FAIL'} ({len(checker.rows)} checks)")
    return 0 if checker.passed else 1


if __name__ == '__main__':
    sys.exit(main())
