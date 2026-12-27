"""Check the MOSAIC cluster power intent against the elaborated RTL.

Counterpart of check_upf.py for src/upf/mosaic_cluster_pg.upf, whose scope is
cluster_power_domain (always-on cluster_power_manager + switchable cluster).
The UPF runs under tclsh with its commands recorded; the wrapper is elaborated
with pyslang. The checker verifies domains, switches, one clamp for every
cluster output, level shifters for the operating-point voltages, the retention
partition of every sequential element of the cluster, the power state table
and the controller hooks, publishes the machine-readable intent (spec 11.20),
and can emit the power-aware emulation used by run_cluster_upf_pa_regression.py:

* a copy of the wrapper whose cluster outputs go through the UPF clamps and
  turn X when the cluster rail is off without isolation;
* a copy of the cluster whose scratchpad inputs clamp to 0 while the cluster
  is isolated (ISO_SRAM_IN);
* mosaic_cluster_upf_pa, an extra top that corrupts the cluster and scratchpad
  state on supply loss, keeps shadow copies for the four retention groups and
  the scratchpad array rail, models the DVFS rail, and counts sequencing,
  clamp, voltage and retention violations.

It is functional evidence for the intent, not UPF-aware simulation or LP static
checking in a commercial flow.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_upf as base  # noqa: E402

ROOT = base.ROOT
UPF = base.UPF_DIR / 'mosaic_cluster_pg.upf'
WRAPPER = ROOT / 'src/rtl/mosaic_blocks/cluster_power_domain.sv'
TOP = 'cluster_power_domain'
UNISOLATED_SRAM_INPUTS = ('i_clk', 'i_reset_n')
CONTROLS = {  # UPF control -> (wrapper port, driving manager port)
    'o_pm_power_switch_enable': 'o_power_switch_enable',
    'o_pm_isolation_enable': 'o_isolation_enable',
    'o_pm_retention_save': 'o_retention_save',
    'o_pm_retention_restore': 'o_retention_restore',
}
FEEDBACK = ('i_pm_power_good', 'i_pm_power_switch_ack', 'i_pm_isolation_ack', 'i_pm_retention_save_ack',
            'i_pm_retention_restore_ack', 'i_pm_sram_power_ack', 'i_pm_voltage_ready', 'i_pm_reset_ack',
            'i_pm_clock_stopped')


def source_paths():
    sys.path[:0] = [str(ROOT / 'src/gen/cluster'), str(ROOT / 'src/gen/cluster_power_manager')]
    from sources import SOURCES
    from cluster_power_manager_sources import SOURCES as CPM
    first = ['common/isolation_cell', 'mosaic_blocks/cluster_power_manager_pkg']
    order = list(dict.fromkeys(first + list(SOURCES) + [s for s in CPM if s not in SOURCES]))
    order += ['mosaic_blocks/cluster_pg_core', 'mosaic_blocks/cluster_power_domain']
    return [ROOT / f'src/rtl/{name}.sv' for name in order]


def elaborate(paths=None, rtl_override=None):
    from pyslang import driver
    d = driver.Driver()
    d.addStandardArgs()
    files = [str(p) for p in (paths or source_paths())]
    if rtl_override:
        files = [str(rtl_override.get(Path(f).name, f)) for f in files]
    words = ['slang', '--top', TOP, '--compat', 'vcs', '--allow-use-before-declare', '-Wnone'] + files
    if not (d.parseCommandLine(' '.join(words), driver.CommandLineOptions()) and
            d.processOptions() and d.parseAllSources()):
        raise SystemExit('pyslang could not parse the cluster_power_domain sources')
    compilation = d.createCompilation()
    compilation.getAllDiagnostics()
    return compilation, compilation.getRoot().topInstances[0]


def wrapper_parameter(name):
    match = re.search(r'parameter\s+' + name + r'\s*=\s*(-?\d+)', WRAPPER.read_text())
    return int(match.group(1))


def element_path(item):
    return item.rsplit('/', 1)[0] if item.count('/') > 1 else item


def by_name_default_tiles():
    match = re.search(r'mosaic_upf_input MOSAIC_PG_TILES \{([^}]*)\}', UPF.read_text())
    return match.group(1).split()


def analyze():
    from pyslang import ast
    commands = base.record_upf(UPF, {})
    by_name = {}
    for name, positionals, options in commands:
        by_name.setdefault(name, []).append((positionals, options))
    c = base.Checker()
    compilation, top = elaborate()
    wrapper_ports = {p.name: p for p in top.body.portList}
    cluster = base.resolve_instance(top, 'u_cluster')
    cpm = base.resolve_instance(top, 'u_cpm')
    sram = base.resolve_instance(top, 'u_cluster/u_sp')
    c.check('wrapper has u_cpm, u_cluster and u_cluster/u_sp', all(x is not None for x in (cluster, cpm, sram)))
    if any(x is None for x in (cluster, cpm, sram)):
        return c, None
    n_iso = wrapper_parameter('NUM_ISOLATION_GROUPS')
    n_ret = wrapper_parameter('NUM_RETENTION_GROUPS')
    n_points = wrapper_parameter('NUM_OPERATING_POINTS')
    for feature in ('SUPPORT_RETENTION', 'SUPPORT_POWER_GATING', 'SUPPORT_DVFS', 'SUPPORT_SRAM_LOW_POWER'):
        c.check(f'wrapper enables {feature}', wrapper_parameter(feature) == 1)

    domains = {pos[0]: opt for pos, opt in by_name.get('create_power_domain', [])}
    c.check('three power domains', set(domains) == {'PD_AON', 'PD_CLUSTER', 'PD_SRAM'}, sorted(domains))
    c.check('PD_AON includes the wrapper scope', '-include_scope' in domains.get('PD_AON', {}))
    c.check('PD_CLUSTER element is u_cluster',
            base.as_list(domains['PD_CLUSTER']['-elements'][0]) == ['u_cluster'])
    c.check('PD_SRAM element is u_cluster/u_sp',
            base.as_list(domains['PD_SRAM']['-elements'][0]) == ['u_cluster/u_sp'])

    # Controls are wrapper outputs driven by the always-on manager.
    for signal, driver in CONTROLS.items():
        port = wrapper_ports.get(signal)
        manager_port = {p.name: p for p in cpm.body.portList}.get(driver)
        bound = base.connection_symbol(cpm, manager_port) if manager_port else None
        c.check(f'{signal} is driven by u_cpm ({driver})',
                port is not None and manager_port is not None and bound is not None and bound.name in (signal, signal.replace('o_pm_', '')))
    for signal in ('o_pm_sram_array_enable', 'o_pm_sram_periph_enable'):
        c.check(f'{signal} is a wrapper output', signal in wrapper_ports)
    for signal in FEEDBACK:
        port = wrapper_ports.get(signal)
        c.check(f'{signal} is a wrapper input for the platform acknowledgement',
                port is not None and port.direction == ast.ArgumentDirection.In)

    # Switches.
    controls = {}
    for positionals, options in by_name.get('create_power_switch', []):
        controls[positionals[0]] = base.as_list(options['-control_port'][0])[-1]
    c.check('switch controls', controls == {
        'SW_CLUSTER': 'o_pm_power_switch_enable[0]',
        'SW_SRAM_PERIPH': 'o_pm_sram_periph_enable[0]',
        'SW_SRAM_ARRAY': 'o_pm_sram_array_enable[0]'}, controls)

    # Isolation of every cluster output.
    outputs = {p.name: p for p in cluster.body.portList if p.direction == ast.ArgumentDirection.Out}
    clamp, unbound, strategies = {}, [], {}
    for positionals, options in by_name.get('set_isolation', []):
        name = positionals[0]
        strategies[name] = options
        domain = options['-domain'][0]
        if '-no_isolation' in options:
            c.check(f'{name} exempts only the scratchpad clock and reset',
                    sorted(base.as_list(options['-elements'][0])) ==
                    ['u_cluster/u_sp/i_clk', 'u_cluster/u_sp/i_reset_n'])
            continue
        c.check(f'{name} clamps with SS_AON', options.get('-isolation_supply_set', [''])[0] == 'SS_AON')
        if domain != 'PD_CLUSTER':
            continue
        signal = options['-isolation_signal'][0]
        match = re.fullmatch(r'o_pm_isolation_enable\[(\d+)\]', signal)
        c.check(f'{name} enable is o_pm_isolation_enable[g] with g < {n_iso}',
                bool(match) and int(match.group(1)) < n_iso, signal)
        c.check(f'{name} is active high at the parent', options['-isolation_sense'][0] == 'high' and
                options['-location'][0] == 'parent')
        for element in base.as_list(options['-elements'][0]):
            port = element.rsplit('/', 1)[-1]
            ok = element.startswith('u_cluster/') and port in outputs
            c.check(f'{name} element {port} is a cluster output', ok)
            if ok:
                if port in clamp:
                    c.check(f'{port} has a single clamp', False, f'{clamp[port][1]} and {name}')
                clamp[port] = (int(options['-clamp_value'][0]), name,
                               int(match.group(1)) if match else -1)
    missing = sorted(set(outputs) - set(clamp))
    c.check('every cluster output has a clamp', not missing, missing[:8])
    crossings = []
    for name, port in sorted(outputs.items()):
        symbol = base.connection_symbol(cluster, port)
        if symbol is None:
            unbound.append(name)
            continue
        crossings.append(dict(port=name, net=symbol.name, width=port.type.bitWidth,
                              clamp=clamp.get(name, (0, '', -1))[0], strategy=clamp.get(name, (0, '', -1))[1],
                              group=clamp.get(name, (0, '', -1))[2]))
    c.check('every cluster output drives a wrapper net', not unbound, unbound[:8])
    c.check('ISO_SRAM_IN follows the memory isolation group',
            strategies.get('ISO_SRAM_IN', {}).get('-isolation_signal') == ['o_pm_isolation_enable[1]'])
    c.check('ISO_SRAM_OUT follows the periphery switch (active low)',
            strategies.get('ISO_SRAM_OUT', {}).get('-isolation_signal') == ['o_pm_sram_periph_enable[0]'] and
            strategies['ISO_SRAM_OUT'].get('-isolation_sense') == ['low'])
    for name in ('ISO_SRAM_IN', 'ISO_SRAM_OUT'):
        options = strategies.get(name, {})
        c.check(f'{name} is a PD_SRAM strategy on SS_AON',
                options.get('-domain') == ['PD_SRAM'] and options.get('-isolation_supply_set') == ['SS_AON'])
    sram_inputs = [(p.name, p.type.bitWidth) for p in sram.body.portList
                   if p.direction == ast.ArgumentDirection.In]
    sram_outputs = [p.name for p in sram.body.portList if p.direction == ast.ArgumentDirection.Out]
    c.check('the scratchpad has inputs and outputs to isolate', bool(sram_inputs and sram_outputs))

    # Level shifters and the operating-point table.
    shifters = {pos[0]: opt for pos, opt in by_name.get('set_level_shifter', [])}
    c.check('level shifters in both directions',
            shifters.get('LS_CL_OUT', {}).get('-applies_to') == ['outputs'] and
            shifters.get('LS_CL_IN', {}).get('-applies_to') == ['inputs'] and
            all(s.get('-rule') == ['both'] for s in shifters.values()))
    c.check('output shifter follows the isolation cell in PD_AON',
            shifters.get('LS_CL_OUT', {}).get('-location') == ['parent'] and
            shifters.get('LS_CL_OUT', {}).get('-output_supply_set') == ['SS_AON'])
    states = {}
    for positionals, options in by_name.get('add_port_state', []):
        states[positionals[0]] = options.get('-state', [])
    nominal = float(dict(states['VDD'])['ON'])
    points = [(n, float(v)) for n, v in states['VDD_DVFS']]
    c.check(f'one voltage per operating point ({n_points})', len(points) == n_points, points)
    c.check('operating-point voltages are positive and increasing',
            all(v > 0 for _, v in points) and [v for _, v in points] == sorted({v for _, v in points}))
    c.check('cluster rail and SRAM periphery share the point voltages',
            [s for s in states['SW_CLUSTER/vout'] if s[1] != 'off'] == states['VDD_DVFS'] ==
            [s for s in states['SW_SRAM_PERIPH/vout'] if s[1] != 'off'])
    threshold = float(shifters['LS_CL_OUT']['-threshold'][0])
    shifted = [n for n, v in points if abs(v - nominal) > threshold]
    ok_states = [name for name, _ in points] == [f'OP{i}' for i in range(len(points))]
    c.check('operating points are named OP0..OPn in id order', ok_states)

    # Retention partition: every sequential element of the cluster, once.
    retention = {}
    sram_retention = {}
    tile_ret = {}
    for positionals, options in by_name.get('set_retention', []):
        name = positionals[0]
        if name.startswith('RET_SRAM'):
            sram_retention[name] = options
            continue
        nested = re.fullmatch(r'RET_(TILE|BODY)(\d+)', name)
        if nested:
            tile_ret.setdefault(int(nested.group(2)), {})[nested.group(1)] = options
            continue
        g = int(re.fullmatch(r'RET_CL(\d)', name).group(1))
        save = base.as_list(options['-save_signal'][0])
        restore = base.as_list(options['-restore_signal'][0])
        c.check(f'{name} save/restore are group {g} controls and g < {n_ret}',
                save == [f'o_pm_retention_save[{g}]', 'high'] and
                restore == [f'o_pm_retention_restore[{g}]', 'high'] and g < n_ret)
        c.check(f'{name} retains on SS_AON', options['-retention_supply_set'] == ['SS_AON'])
        elements = base.as_list(options['-elements'][0]) if '-elements' in options else None
        if elements:
            for element in elements:
                c.check(f'{name} element {element} exists', base.resolve_instance(top, element) is not None)
        retention[g] = elements
    # Power-gated tiles: loaded with mosaic_tile_pg.upf in nested mode, one RET_TILE (shell, group signal)
    # and one RET_BODY (body, group save OR the tile's own hook) each; they stay in the group of their tile.
    manifest = json.loads((ROOT / 'src/gen/cluster/generated_pg/manifest.json').read_text())
    classes = manifest['tile_class_table']
    gateable = [i for i, k in enumerate(classes) if k != 4]
    names = ['bct', 'vct', 'sft', 'mst', 'cpt']
    loads = [(pos, opt) for pos, opt in by_name.get('load_upf', [])]
    scopes = {base.as_list(o['-scope'][0])[0]: pos[0] for pos, o in loads}
    c.check('mosaic_tile_pg.upf is loaded once per gateable tile (CPT never)',
            sorted(scopes) == sorted(f'u_cluster/u_tile{i}' for i in gateable), sorted(scopes))
    c.check('every tile load uses mosaic_tile_pg.upf', all(v.endswith('mosaic_tile_pg.upf') for v in scopes.values()))
    c.check('tile classes of the UPF default match the generated cluster',
            by_name_default_tiles() == [names[k] if k != 4 else '-' for k in classes], (by_name_default_tiles(), classes))
    for cls_name in sorted({names[classes[i]] for i in gateable}):
        nested_cmds = [n for n, _, _ in base.record_upf(base.UPF_DIR / 'mosaic_tile_pg.upf',
                       dict(MOSAIC_TILE_CLASS=cls_name, MOSAIC_TILE_RETENTION=1, MOSAIC_TILE_NESTED=1))]
        c.check(f'nested {cls_name} tile UPF leaves retention and the state table to the cluster',
                'set_retention' not in nested_cmds and 'create_pst' not in nested_cmds and
                'create_power_switch' in nested_cmds and 'set_isolation' in nested_cmds, sorted(set(nested_cmds)))
    for i in gateable:
        c.check(f'tile {i} instance exists', base.resolve_instance(top, f'u_cluster/u_tile{i}') is not None)
    c.check('every gateable tile has RET_TILE and RET_BODY', sorted(tile_ret) == gateable and
            all(set(v) == {'TILE', 'BODY'} for v in tile_ret.values()), sorted(tile_ret))
    text = WRAPPER.read_text()
    tile_group = lambda i: 0 if i < len(classes) // 2 else 1
    for i, d in sorted(tile_ret.items()):
        g = tile_group(i)
        c.check(f'RET_TILE{i} is in group {g} of its tile',
                base.as_list(d['TILE']['-save_signal'][0]) == [f'o_pm_retention_save[{g}]', 'high'] and
                base.as_list(d['TILE']['-restore_signal'][0]) == [f'o_pm_retention_restore[{g}]', 'high'] and
                d['TILE']['-domain'] == [f'u_cluster/u_tile{i}/PD_TILE'])
        c.check(f'RET_BODY{i} saves with group {g} or the tile hook (tile_ret_*[{i}])',
                base.as_list(d['BODY']['-save_signal'][0]) == [f'tile_ret_save[{i}]', 'high'] and
                base.as_list(d['BODY']['-restore_signal'][0]) == [f'tile_ret_restore[{i}]', 'high'] and
                d['BODY']['-domain'] == [f'u_cluster/u_tile{i}/PD_BODY'] and
                d['BODY']['-retention_supply_set'] == ['SS_AON'] and
                f'assign tile_ret_save[{i}] = o_pm_retention_save[{g}] | o_tile_body_save[{i}];' in text and
                f'assign tile_ret_restore[{i}] = o_pm_retention_restore[{g}] | o_tile_body_restore[{i}];' in text)
        retention[g] = (retention[g] or []) + [f'u_cluster/u_tile{i}']
    c.check('four retention groups, the last one domain-wide', sorted(retention) == [0, 1, 2, 3] and
            retention[3] is None and all(retention[g] for g in (0, 1, 2)))
    arrays = base.as_list(sram_retention.get('RET_SRAM_ARRAY', {}).get('-elements', [[]])[0])
    c.check('RET_SRAM_ARRAY exempts the array and RET_SRAM retains the periphery in group 3',
            '-no_retention' in sram_retention.get('RET_SRAM_ARRAY', {}) and
            set(sram_retention) == {'RET_SRAM', 'RET_SRAM_ARRAY'} and
            base.as_list(sram_retention['RET_SRAM']['-save_signal'][0]) == ['o_pm_retention_save[3]', 'high'] and
            base.as_list(sram_retention['RET_SRAM']['-restore_signal'][0]) == ['o_pm_retention_restore[3]', 'high'])
    state = base.sequential_state(cluster.body)
    unsupported = [s['path'] for s in state if s.get('width') is None]
    c.check('every sequential element of the cluster is modelled', not unsupported, unsupported[:8])
    prefix = cluster.hierarchicalPath + '.'
    sram_prefix = sram.hierarchicalPath + '.'
    group_of = {}
    for s in state:
        path = s['path']
        if path.startswith(sram_prefix):
            s['domain'] = 'PD_SRAM'
            s['kind'] = 'array' if path.endswith('.g_inferred.memory') else 'periph'
            s['group'] = 3 if s['kind'] == 'periph' else None
            continue
        s['domain'], s['kind'], s['group'] = 'PD_CLUSTER', 'logic', 3
        relative = path[len(prefix):]
        for g in (0, 1, 2):
            if any(relative.startswith(e.split('/', 1)[1] + '.') for e in retention[g]):
                s['group'] = g
                break
    bits = {g: 0 for g in range(4)}
    for s in state:
        if s['kind'] != 'array' and s.get('width'):
            bits[s['group']] += s['width'] * base.words(s)
    array_paths = sorted(s['path'][len(sram_prefix):].replace('.', '/') for s in state if s['kind'] == 'array')
    sram_bits = sum(s['width'] * base.words(s) for s in state if s['kind'] == 'array')
    c.check('retention groups hold state', all(bits[g] > 0 for g in range(4)), bits)
    listed = sorted(a[len('u_cluster/u_sp/'):] for a in arrays)
    c.check('RET_SRAM_ARRAY lists every scratchpad array of the RTL', array_paths == listed,
            (array_paths[:2], listed[:2]))

    pst = [pos[0] for pos, _ in by_name.get('add_pst_state', [])]
    cluster_pst = [x for x in pst if not x.startswith('TILE')]
    c.check('power state table', cluster_pst == [f'RUN_OP{i}' for i in range(n_points)] + ['RETENTION', 'OFF'], pst)
    expected_tile = [f'TILE{i}_{k}' for i in gateable for k in
                     [f'{x}_OP{p}' for p in range(n_points) for x in ('ON', 'BODY_OFF')] + ['CLUSTER_OFF']]
    c.check('one tile power state table per gateable tile', [x for x in pst if x.startswith('TILE')] == sorted(
        expected_tile, key=lambda x: (int(x[4:x.index('_')]), expected_tile.index(x))) , pst)

    intent = dict(
        schema=1, profile='cluster_pg', upf=str(UPF.relative_to(ROOT)), top=TOP,
        parameters=dict(NUM_ISOLATION_GROUPS=n_iso, NUM_RETENTION_GROUPS=n_ret,
                        NUM_OPERATING_POINTS=n_points),
        domains=dict(PD_AON=dict(elements=['.', 'u_cpm'], supply='SS_AON', state='always_on',
                                 voltage=nominal),
                     PD_CLUSTER=dict(elements=['u_cluster'], supply='SS_CLUSTER', state='switchable',
                                     voltages=dict(points)),
                     PD_SRAM=dict(elements=['u_cluster/u_sp'], supplies=['SS_SRAM_PERIPH', 'SS_SRAM_ARRAY'],
                                  state='switchable, array retains in RETENTION')),
        switches=dict(SW_CLUSTER='o_pm_power_switch_enable[0]', SW_SRAM_PERIPH='o_pm_sram_periph_enable[0]',
                      SW_SRAM_ARRAY='o_pm_sram_array_enable[0]'),
        isolation=dict(location='parent', supply='SS_AON', acknowledgement='i_pm_isolation_ack',
                       groups=n_iso, outputs=len(crossings), clamp_high=sorted(
                           x['port'] for x in crossings if x['clamp']), crossings=crossings),
        level_shifters=dict(rule='both', threshold=threshold, points_needing_shifters=shifted,
                            outputs='after the isolation cell, location parent',
                            inputs='destination side, source rail SS_AON'),
        retention=dict(groups={str(g): dict(save=f'o_pm_retention_save[{g}]',
                                            restore=f'o_pm_retention_restore[{g}]',
                                            elements=retention[g] or 'rest of u_cluster', bits=bits[g])
                               for g in range(4)}, total_bits=sum(bits.values())),
        sram=dict(array_bits=sram_bits, periphery_retained_bits=sum(
            s['width'] * base.words(s) for s in state if s['kind'] == 'periph'), modes={'0': 'active', '1': 'retain', '2': 'off'}),
        power_states={name: opt['-state'][0] for (name,), opt in by_name.get('add_pst_state', [])},
        sequence=['DRAINING', 'SAVING', 'ISOLATING', 'POWERING_DOWN', 'RETENTION|OFF', 'POWERING_UP',
                  'CLOCK_STARTING', 'RESTORING|REINITIALIZING', 'WAKEUP', 'ACTIVE'],
        dvfs_sequence=['DRAINING', 'DVFS_TRANSITION (rail moves, clock stopped)', 'CLOCK_STARTING', 'WAKEUP'],
        dvfs_rail_select='o_pm_rail_point (registered in the wrapper, takes the requested point only in DVFS_TRANSITION)',
        sequential_elements=len(state), checks=c.rows)
    model = dict(crossings=crossings, state=state, points=dict(points), nominal=nominal,
                 retention=retention, sram_inputs=sram_inputs, n_iso=n_iso, n_ret=n_ret,
                 cluster_path=cluster.hierarchicalPath, sram_path=sram.hierarchicalPath)
    return c, (intent, model)


def emit_isolated_wrapper(model, path, sram_clamp):
    """Copy the wrapper with the cluster output clamps and the scratchpad input clamps."""
    text = WRAPPER.read_text(encoding='utf-8')
    declarations, assigns = [], []
    for x in model['crossings']:
        raw = f"upf_raw_{x['port']}"
        pin = f".{x['port']}({x['port']})"
        if pin not in text:
            raise SystemExit(f"cluster pin {pin} not found in the wrapper")
        text = text.replace(pin, f".{x['port']}({raw})")
        clamp = f"{{{x['width']}{{1'b1}}}}" if x['clamp'] else f"{x['width']}'d0"
        declarations.append(f"    wire [{x['width'] - 1}:0] {raw};")
        assigns.append(f"    assign {x['port']} = isolation_enable[{x['group']}] === 1'b1 ? {clamp} :\n"
                       f"        o_pm_power_switch_enable[0] === 1'b1 ? {raw} : {{{x['width']}{{1'bx}}}};")
    marker = '    cluster_pg_core u_cluster ('
    text = text.replace(marker, '    // UPF emulation: PD_CLUSTER output clamps in PD_AON (src/upf/check_cluster_upf.py).\n' +
                        '\n'.join(declarations) + '\n' + marker)
    text = text.replace('endmodule\n`default_nettype wire',
                        '\n'.join(assigns) + '\n    mosaic_cluster_upf_pa u_upf_pa ();\nendmodule\n`default_nettype wire')
    text = text.replace('// GENERATED by src/gen/cluster_pg/generate.py; edit the generator.',
                        '// GENERATED by src/upf/check_cluster_upf.py from cluster_power_domain.sv for '
                        'power-aware emulation; do not edit.', 1)
    path.write_text(text, encoding='utf-8')


def emit_isolated_cluster(model, path):
    """Copy cluster_pg_core.sv with ISO_SRAM_IN (clamp 0, o_pm_isolation_enable[1]) on the scratchpad inputs."""
    source = (ROOT / 'src/rtl/mosaic_blocks/cluster_pg_core.sv').read_text(encoding='utf-8')
    instance = source.index(') u_sp (')
    end = base.connection_text(source, instance + len(') u_sp '))
    pins = source[instance:end]
    for port, width in model['sram_inputs']:
        if port in UNISOLATED_SRAM_INPUTS:
            continue
        match = re.search(r'\.' + re.escape(port) + r'\s*\(', pins)
        if not match:
            raise SystemExit(f'u_sp has no connection for {port}')
        close = base.connection_text(pins, match.end() - 1)
        net = pins[match.end():close].strip()
        pins = pins[:match.end()] + f"upf_sram_iso ? {width}'d0 : ({net})" + pins[close:]
    begin = source.rindex('banked_scratchpad #(', 0, instance)
    declaration = (f"wire upf_sram_iso = {TOP}.o_pm_isolation_enable[1] === 1'b1;\n    ")
    text = source[:begin] + declaration + source[begin:instance] + pins + source[end:]
    path.write_text('// DERIVED by src/upf/check_cluster_upf.py: ISO_SRAM_IN for power-aware emulation.\n' + text,
                    encoding='utf-8')


def emit_pa(model, path, negative=None):
    """Write the cluster power-aware emulation module (instantiated by the isolated wrapper).

    negative='no_retention' drops the restore of every retention group and
    negative='no_sram_rail' loses the scratchpad array with the periphery; both
    are negative controls that must produce violations or mismatches.
    """
    state = model['state']
    depth = max((len(s.get('dims', ())) for s in state), default=0)
    points = sorted(model['points'].items(), key=lambda kv: int(kv[0][2:]))
    outputs = ', '.join(f"{TOP}.{x['port']}" for x in model['crossings'])
    lines = [
        '// GENERATED by src/upf/check_cluster_upf.py from src/upf/mosaic_cluster_pg.upf; do not edit.',
        '// Power-aware emulation of the cluster power domains for simulators without UPF support.',
        'module mosaic_cluster_upf_pa;',
        f'    wire pwr = {TOP}.o_pm_power_switch_enable[0];',
        f'    wire [3:0] iso = {TOP}.o_pm_isolation_enable;',
        f'    wire [3:0] save = {TOP}.o_pm_retention_save;',
        f'    wire [3:0] restore = {TOP}.o_pm_retention_restore;',
        f'    wire good = {TOP}.i_pm_power_good[0];',
        f'    wire voltage_ready = {TOP}.i_pm_voltage_ready;',
        f'    wire sram_array = {TOP}.o_pm_sram_array_enable[0];',
        f'    wire sram_periph = {TOP}.o_pm_sram_periph_enable[0];',
        f'    wire clk_en = {TOP}.o_pm_cluster_clock_enable;',
        f'    wire [3:0] point = {TOP}.o_pm_rail_point;',
        '    integer power_off_events = 0, power_on_events = 0, saves = 0, restores = 0;',
        '    integer sram_array_off_events = 0, periph_off_events = 0, dvfs_changes = 0, violations = 0;',
        '    integer xwords, off_xwords = 0, clamp_cycles = 0, voltage_checks = 0;',
        '    integer sram_checks = 0, sram_mismatch = 0, group_off_x = 0;',
        '    integer saved_x [0:3];',
        '    integer saves_g0 = 0, saves_g1 = 0, saves_g2 = 0, saves_g3 = 0;',
        '    integer restores_g0 = 0, restores_g1 = 0, restores_g2 = 0, restores_g3 = 0;',
        "    reg [3:0] saved = 4'b0000;",
        "    reg cluster_off = 1'b0, periph_off = 1'b0, array_off = 1'b0;",
        "    reg arm_sram = 1'b0, check_sram = 1'b0;",
        '    reg [63:0] sram_signature, sram_reference;',
        '    reg [3:0] last_point;',
        '    real rail = 0.0;',
        '    real op_v [0:15];',
        '    initial begin',
        '        saved_x[0] = 0; saved_x[1] = 0; saved_x[2] = 0; saved_x[3] = 0;',
        "        last_point = 4'd0;",
    ]
    lines += [f'        op_v[{int(n[2:])}] = {v};' for n, v in points]
    lines += ['    end', '']
    for i, s in enumerate(state):
        if s['kind'] != 'array':
            dims = ''.join(f' [{lo}:{hi}]' for lo, hi in s.get('dims', ()))
            lines.append(f"    reg [{s['width'] - 1}:0] sh{i}{dims};")
    if depth:
        lines.append('    integer ' + ', '.join(f'k{d}' for d in range(depth)) + ';')

    def task(name, select, body):
        out = ['', f'    task automatic {name};', '        begin']
        for i, s in enumerate(state):
            if select(s):
                out.append('            ' + base.element_loops(s, body.format(path=s['path'], i=i)))
        return out + ['        end', '    endtask']

    def in_group(g):
        return lambda s: s['kind'] == 'logic' and s['group'] == g or (g == 3 and s['kind'] == 'periph')

    for g in range(4):
        lines += task(f'corrupt_group{g}', in_group(g), "{path}{{index}} = 'x;")
        lines += task(f'save_group{g}', in_group(g), 'sh{i}{{index}} = {path}{{index}};')
        lines += task(f'restore_group{g}', in_group(g), '{path}{{index}} = sh{i}{{index}};')
        lines += task(f'xcount_group{g}', in_group(g),
                      "if ((^{path}{{index}}) === 1'bx) xwords = xwords + 1;")
    # PD_CLUSTER loses its state on its own switch; the periphery of the scratchpad on its own.
    cluster_groups = [0, 1, 2, 3]
    array = lambda s: s['kind'] == 'array'
    lines += task('corrupt_array', array, "{path}{{index}} = 'x;")
    lines += task('fill_array', array, "{path}{{index}} = (k0 + 64'd1) * 64'h9e3779b97f4a7c15 + {i};")
    lines += task('sign_array', array, 'sram_signature = sram_signature ^ ({path}{{index}} + (sram_signature << 1));')
    lines += ['', '    // Spec 11.23: supply loss corrupts the domain; retention restores a saved copy.',
              '    always @(pwr) begin',
              "        if (pwr === 1'b0 && !cluster_off) begin",
              "            cluster_off = 1'b1;",
              '            power_off_events = power_off_events + 1;',
              "            if (iso !== 4'b1111) begin",
              '                violations = violations + 1;',
              '                $display("MOSAIC_CLUSTER_UPF_PA ERROR: cluster supply removed before isolation at %0t", $time);',
              '            end',
              '            if (clk_en !== 1\'b0) begin',
              '                violations = violations + 1;',
              '                $display("MOSAIC_CLUSTER_UPF_PA ERROR: cluster supply removed with the clock running at %0t", $time);',
              '            end']
    lines += [f'            corrupt_group{g};' for g in cluster_groups if True]
    lines += ["        end else if (pwr === 1'b1 && cluster_off) begin",
              "            cluster_off = 1'b0;",
              '            power_on_events = power_on_events + 1;',
              '        end',
              '    end',
              '    // The scratchpad periphery has its own switch; its control state follows retention group 3.',
              '    always @(sram_periph) begin',
              "        if (sram_periph === 1'b0 && !periph_off) begin",
              "            periph_off = 1'b1;",
              '            periph_off_events = periph_off_events + 1;',
              '            corrupt_array;' if negative == 'no_sram_rail' else '',
              "            if (iso[1] !== 1'b1) begin",
              '                violations = violations + 1;',
              '                $display("MOSAIC_CLUSTER_UPF_PA ERROR: scratchpad periphery off without isolation at %0t", $time);',
              '            end',
              '        end else if (sram_periph === 1\'b1) periph_off = 1\'b0;',
              '    end',
              '    always @(sram_array) begin',
              "        if (sram_array === 1'b0 && !array_off) begin",
              "            array_off = 1'b1;",
              '            sram_array_off_events = sram_array_off_events + 1;',
              '            corrupt_array;',
              "        end else if (sram_array === 1'b1) array_off = 1'b0;",
              '    end']
    for g in range(4):
        lines += [f'    always @(negedge save[{g}]) if (pwr === 1\'b1) begin',
                  f'        save_group{g};',
                  '        xwords = 0;',
                  f'        xcount_group{g};',
                  f'        saved_x[{g}] = xwords;',
                  f"        saved[{g}] = 1'b1;",
                  '        saves = saves + 1;',
                  f'        saves_g{g} = saves_g{g} + 1;',
                  '    end',
                  f'    always @(posedge save[{g}]) if (pwr !== 1\'b1) begin',
                  '        violations = violations + 1;',
                  f'        $display("MOSAIC_CLUSTER_UPF_PA ERROR: save of group {g} without cluster supply at %0t", $time);',
                  '    end',
                  f'    always @(posedge restore[{g}]) begin',
                  '        if (pwr !== 1\'b1 || good !== 1\'b1) begin',
                  '            violations = violations + 1;',
                  f'            $display("MOSAIC_CLUSTER_UPF_PA ERROR: restore of group {g} without a valid supply at %0t", $time);',
                  '        end',
                  '        xwords = 0;',
                  f'        xcount_group{g};',
                  '        off_xwords = off_xwords + xwords;',
                  f"        if (saved[{g}]) begin",
                  '' if negative == 'no_retention' else f'            restore_group{g};',
                  '            xwords = 0;',
                  f'            xcount_group{g};',
                  f'            if (xwords > saved_x[{g}]) begin',
                  '                violations = violations + 1;',
                  f'                $display("MOSAIC_CLUSTER_UPF_PA ERROR: group {g} unknown state after restore at %0t", $time);',
                  '            end',
                  '' if negative == 'no_retention' else '            restores = restores + 1;',
                  '' if negative == 'no_retention' else f'            restores_g{g} = restores_g{g} + 1;',
                  '        end',
                  f"        saved[{g}] = 1'b0;",
                  '    end']
    sensitive = ' or '.join(f'posedge i_clk' for _ in range(1))
    lines += [
        '    // Spec 11.23: isolation is released only with a valid supply and rail.',
        '    always @(negedge iso[0] or negedge iso[1] or negedge iso[2] or negedge iso[3])',
        "        if (pwr !== 1'b1 || good !== 1'b1 || voltage_ready !== 1'b1) begin",
        '            violations = violations + 1;',
        '            $display("MOSAIC_CLUSTER_UPF_PA ERROR: isolation released before power good and rail ready at %0t", $time);',
        '        end',
        '    // Spec 11.7: the rail moves only with the clock stopped. The domain stays powered,',
        '    // so the level shifters, not the isolation clamps, protect the crossings.',
        '    always @(point) begin',
        "        if (^point !== 1'bx && ^last_point !== 1'bx && point !== last_point) begin",
        '            dvfs_changes = dvfs_changes + 1;',
        "            if (clk_en !== 1'b0) begin",
        '                violations = violations + 1;',
        '                $display("MOSAIC_CLUSTER_UPF_PA ERROR: rail changed with the cluster clock running at %0t", $time);',
        '            end',
        '        end',
        '        last_point = point;',
        '        if (point < 16) rail = op_v[point];',
        '    end',
        '    // The clock restarts only on a ready rail at the requested point.',
        '    always @(posedge clk_en) begin',
        '        voltage_checks = voltage_checks + 1;',
        "        if (voltage_ready !== 1'b1 || pwr !== 1'b1 || good !== 1'b1) begin",
        '            violations = violations + 1;',
        '            $display("MOSAIC_CLUSTER_UPF_PA ERROR: cluster clock started on an unready rail at %0t", $time);',
        '        end',
        '    end',
        f'    always @(posedge {TOP}.i_aon_clk) if (cluster_off && {TOP}.i_aon_rstb === 1\'b1) begin',
        '        clamp_cycles = clamp_cycles + 1;',
        f"        if ((^{{{outputs}}}) === 1'bx) begin",
        '            violations = violations + 1;',
        '            if (violations < 8)',
        '                $display("MOSAIC_CLUSTER_UPF_PA ERROR: unknown cluster output while the cluster is off at %0t", $time);',
        '        end',
        '    end',
        '    // Scratchpad contents: filled on arm, compared on check (cocotb pulses the regs).',
        '    always @(posedge arm_sram) begin',
        '        fill_array;',
        '        sram_signature = 64\'d0;',
        '        sign_array;',
        '        sram_reference = sram_signature;',
        '    end',
        '    always @(posedge check_sram) begin',
        '        sram_signature = 64\'d0;',
        '        sign_array;',
        '        sram_checks = sram_checks + 1;',
        '        if (sram_signature !== sram_reference) sram_mismatch = sram_mismatch + 1;',
        '    end',
        '    final $display("MOSAIC_CLUSTER_UPF_PA summary off=%0d on=%0d saves=%0d restores=%0d '
        'periph_off=%0d array_off=%0d dvfs=%0d clamped_cycles=%0d sram_checks=%0d sram_mismatch=%0d '
        f'state={len(state)} violations=%0d",',
        '        power_off_events, power_on_events, saves, restores, periph_off_events, sram_array_off_events,',
        '        dvfs_changes, clamp_cycles, sram_checks, sram_mismatch, violations);',
        'endmodule', '']
    path.write_text('\n'.join(lines), encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--write', action='store_true', help='refresh src/upf/generated/cluster_pg.json')
    parser.add_argument('--negative', choices=('no_retention', 'no_sram_rail'),
                        help='emit a negative-control emulation (with --emit-pa)')
    parser.add_argument('--emit-pa', type=Path, metavar='DIR',
                        help='write the emulation module, wrapper copy and cluster copy here')
    args = parser.parse_args(argv)
    checker, result = analyze()
    for row in checker.rows:
        if row['status'] != 'PASS':
            print(f"cluster: FAIL {row['check']} {row['detail']}")
    print(f"cluster: {'PASS' if checker.passed else 'FAIL'} ({len(checker.rows)} checks, "
          f"{len(result[1]['state']) if result else 0} sequential elements)")
    if result and args.write:
        out = base.UPF_DIR / 'generated' / 'cluster_pg.json'
        out.parent.mkdir(exist_ok=True)
        slim = dict(result[0])
        out.write_text(json.dumps(slim, indent=1, sort_keys=True) + '\n')
    if result and args.emit_pa:
        args.emit_pa.mkdir(parents=True, exist_ok=True)
        emit_pa(result[1], args.emit_pa / 'mosaic_cluster_upf_pa.sv', args.negative)
        emit_isolated_wrapper(result[1], args.emit_pa / 'cluster_power_domain.sv', True)
        emit_isolated_cluster(result[1], args.emit_pa / 'cluster_pg_core.sv')
    return 0 if checker.passed else 1


if __name__ == '__main__':
    sys.exit(main())
