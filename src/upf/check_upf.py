"""Check the MOSAIC tile power intent against the elaborated RTL.

The UPF is evaluated by a real Tcl interpreter (tclsh) whose UPF commands are
recorded instead of executed, so Tcl control flow in the UPF behaves exactly as
it does in a signoff tool. The tile is elaborated with pyslang using the same
parameters as a validation profile. The checker then:

* verifies that every domain element, isolation element and control signal of
  the UPF exists with the right direction and driver (spec 11.12.1, 11.13);
* publishes the machine-readable intent (spec 11.20): domains, supplies,
  switch, isolation clamp of every crossing, retention list and state table;
* optionally emits a power-aware emulation module for Icarus/VCS. It applies
  the UPF clamps on the parent side of every body output, drives the outputs to
  X when the body is off without isolation, corrupts every sequential element
  of the body on supply loss, saves and restores them as the retention
  strategy says, and checks the sequencing rules of spec 11.23.

The emulation is functional evidence for the intent. It is not a substitute
for UPF-aware simulation or LP static checks in a commercial flow.
"""
import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UPF_DIR = ROOT / 'src/upf'
TILE_UPF = UPF_DIR / 'mosaic_tile_pg.upf'
CLASSES = ('bct', 'vct', 'sft', 'mst')
COMMANDS = ('upf_version', 'create_supply_port', 'create_supply_net', 'connect_supply_net',
            'create_supply_set', 'create_power_domain', 'create_power_switch', 'set_isolation',
            'set_retention', 'set_level_shifter', 'add_port_state', 'create_pst', 'add_pst_state', 'load_upf')
# Controls the UPF expects the shell (always-on) to drive, and the physical
# acknowledgements the integration must return to the shell.
CONTROLS = ('o_body_isolate', 'o_body_power_enable', 'o_body_save', 'o_body_restore')
FEEDBACK = ('i_body_power_good', 'i_body_isolation_ack', 'i_body_save_done', 'i_body_restore_done')
FLAGS = {'-include_scope', '-no_isolation', '-no_retention'}

TCL_RECORDER = r'''
proc __json_str {s} {
    return "\"[string map [list \\ \\\\ \" \\\" \n \\n \t \\t \r \\r] $s]\""
}
proc __json_word {w} {
    if {[catch {llength $w} n] || $n <= 1} { return [__json_str $w] }
    set out {}
    foreach e $w { lappend out [__json_str $e] }
    return "\[[join $out ,]\]"
}
proc __record {cmd args} {
    set out [list [__json_str $cmd]]
    foreach a $args { lappend out [__json_word $a] }
    puts "\[[join $out ,]\]"
}
foreach __c {%s} { proc $__c {args} "__record $__c {*}\$args" }
proc unknown {args} { error "unsupported UPF command: [lindex $args 0]" }
%s
source {%s}
'''


def as_list(value):
    return value if isinstance(value, list) else [value]


def record_upf(path, variables):
    """Run the UPF under tclsh and return its commands as (name, positionals, options)."""
    tclsh = shutil.which('tclsh')
    if not tclsh:
        raise SystemExit('tclsh is required (for example: apt-get install tcl)')
    setup = '\n'.join(f'set {k} {{{v}}}' for k, v in variables.items())
    script = TCL_RECORDER % (' '.join(COMMANDS), setup, path)
    result = subprocess.run([tclsh], input=script, text=True, capture_output=True)
    if result.returncode:
        raise SystemExit(f'{path}: {result.stderr.strip() or result.stdout.strip()}')
    commands = []
    for line in result.stdout.splitlines():
        name, *words = json.loads(line)
        positionals, options, i = [], {}, 0
        while i < len(words):
            word = words[i]
            if isinstance(word, str) and word in FLAGS:
                options.setdefault(word, []).append(True)
                i += 1
            elif isinstance(word, str) and word.startswith('-') and i + 1 < len(words):
                options.setdefault(word, []).append(words[i + 1])
                i += 2
            else:
                positionals.append(word)
                i += 1
        commands.append((name, positionals, options))
    return commands


def load_runner(cls):
    path = ROOT / f'src/val/mosaic_blocks/{cls}/run_{cls}_regression.py'
    spec = importlib.util.spec_from_file_location(f'mosaic_upf_{cls}_runner', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def profile_parameters(cls, case):
    profiles = dict(load_runner(cls).PROFILES)
    if case == 'power' and case not in profiles and 'default' in profiles:
        # Classes without a power regression profile are checked statically
        # with the default profile and both power features enabled.
        return profiles['default'] | dict(SUPPORT_RETENTION=1, SUPPORT_POWER_OFF=1)
    if case not in profiles:
        raise SystemExit(f'{cls} has no validation profile {case!r}')
    return profiles[case]


def sources(cls):
    spec = importlib.util.spec_from_file_location(
        f'mosaic_upf_{cls}_deps', ROOT / f'src/val/mosaic_blocks/{cls}/dependencies.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return [ROOT / f'src/rtl/{name}.sv' for name in module.DEPENDENCIES] + [
        ROOT / f'src/rtl/mosaic_blocks/{cls}.sv']


def elaborate(cls, parameters):
    from pyslang import driver
    d = driver.Driver()
    d.addStandardArgs()
    words = ['slang', '--top', cls, '--compat', 'vcs', '--allow-use-before-declare', '-Wnone']
    for name, value in parameters.items():
        words += ['-G', f'{name}={value}']
    words += [str(path) for path in sources(cls)]
    if not (d.parseCommandLine(' '.join(words), driver.CommandLineOptions()) and
            d.processOptions() and d.parseAllSources()):
        raise SystemExit(f'pyslang could not parse the {cls} sources')
    compilation = d.createCompilation()
    # Elaboration diagnostics are not fatal here: the regressions own lint.
    compilation.getAllDiagnostics()
    return compilation, compilation.getRoot().topInstances[0]


def child(scope, name):
    from pyslang import ast
    for member in scope:
        if member.name == name and member.kind in (ast.SymbolKind.Instance,
                                                   ast.SymbolKind.GenerateBlock):
            if member.kind == ast.SymbolKind.GenerateBlock and member.isUninstantiated:
                continue
            return member.body if member.kind == ast.SymbolKind.Instance else member
    return None


def resolve_instance(top, path):
    from pyslang import ast
    scope, instance = top.body, None
    for name in path.split('/'):
        found = None
        for member in scope:
            if member.name != name:
                continue
            if member.kind == ast.SymbolKind.Instance:
                found = member
            elif member.kind == ast.SymbolKind.GenerateBlock and not member.isUninstantiated:
                found = member
        if found is None:
            return None
        instance = found
        scope = found.body if found.kind == ast.SymbolKind.Instance else found
    return instance if instance is not None and instance.kind == ast.SymbolKind.Instance else None


def connection_symbol(instance, port):
    """Return the parent net bound to a port, or None for a non-trivial expression."""
    from pyslang import ast
    connection = instance.getPortConnection(port)
    expression = connection.expression if connection else None
    if expression is not None and expression.kind == ast.ExpressionKind.Assignment:
        expression = expression.left
    if expression is not None and expression.kind == ast.ExpressionKind.NamedValue:
        return expression.symbol
    return None


def sequential_state(body):
    """Static variables assigned by edge-triggered processes below an instance."""
    from pyslang import ast
    found = {}

    def edge(block):
        if block.procedureKind == ast.ProceduralBlockKind.AlwaysFF:
            return True
        if block.procedureKind == ast.ProceduralBlockKind.Always and \
                block.body.kind == ast.StatementKind.Timed:
            text = str(block.body.timing.syntax or '')
            return 'posedge' in text or 'negedge' in text
        return False

    def root(expression):
        while expression is not None:
            kind = expression.kind
            if kind == ast.ExpressionKind.NamedValue:
                return [expression.symbol]
            if kind in (ast.ExpressionKind.ElementSelect, ast.ExpressionKind.RangeSelect,
                        ast.ExpressionKind.MemberAccess):
                expression = expression.value
                continue
            if kind == ast.ExpressionKind.Concatenation:
                return [s for operand in expression.operands for s in root(operand)]
            return []
        return []

    def accessible(symbol):
        # Block-local and subroutine variables have no stable hierarchical name.
        return not symbol.parentScope.isProceduralContext

    def visit_block(obj):
        if isinstance(obj, ast.ProceduralBlockSymbol) and not obj.parentScope.isUninstantiated \
                and edge(obj):
            def visit_assignment(node):
                if isinstance(node, ast.AssignmentExpression):
                    for symbol in root(node.left):
                        if symbol.kind == ast.SymbolKind.Variable and accessible(symbol) and \
                                symbol.lifetime == ast.VariableLifetime.Static:
                            found[symbol.hierarchicalPath] = symbol
                return True
            obj.body.visit(visit_assignment)
        return True

    body.visit(visit_block)
    state = []
    for path, symbol in sorted(found.items()):
        t = symbol.type
        if t.isUnpackedArray:
            dims = []
            while t.isUnpackedArray and getattr(t.canonicalType, 'hasFixedRange', False):
                t = t.canonicalType
                dims.append((min(t.fixedRange.left, t.fixedRange.right),
                             max(t.fixedRange.left, t.fixedRange.right)))
                t = t.elementType
            if t.isUnpackedArray or not t.isIntegral:
                state.append(dict(path=path, width=None))
                continue
            state.append(dict(path=path, width=t.bitWidth, dims=dims))
        else:
            state.append(dict(path=path, width=t.bitWidth))
    return state


def words(item):
    count = 1
    for lo, hi in item.get('dims', ()):
        count *= hi - lo + 1
    return count


def element_loops(item, body):
    """Nest one for loop per unpacked dimension around a statement on [k0][k1]..."""
    dims = item.get('dims', ())
    index = ''.join(f'[k{d}]' for d in range(len(dims)))
    text = body.format(index=index)
    for d, (lo, hi) in reversed(list(enumerate(dims))):
        text = f'for (k{d} = {lo}; k{d} <= {hi}; k{d} = k{d} + 1) {text}'
    return text


class Checker:
    def __init__(self):
        self.rows = []

    def check(self, name, ok, detail=''):
        self.rows.append(dict(check=name, status='PASS' if ok else 'FAIL', detail=detail))
        return ok

    @property
    def passed(self):
        return all(row['status'] == 'PASS' for row in self.rows)


def analyze(cls, retention, parameters):
    from pyslang import ast
    commands = record_upf(TILE_UPF, dict(MOSAIC_TILE_CLASS=cls,
                                         MOSAIC_TILE_RETENTION=int(retention)))
    by_name = {}
    for name, positionals, options in commands:
        by_name.setdefault(name, []).append((positionals, options))
    c = Checker()
    compilation, top = elaborate(cls, parameters)
    tile_ports = {p.name: p for p in top.body.portList}
    domains = {pos[0]: opt for pos, opt in by_name.get('create_power_domain', [])}
    c.check('two power domains', set(domains) == {'PD_TILE', 'PD_BODY'}, sorted(domains))
    c.check('PD_TILE includes the tile scope', '-include_scope' in domains.get('PD_TILE', {}))
    body_path = as_list(domains.get('PD_BODY', {}).get('-elements', [[]])[0])
    body_path = body_path[0] if len(body_path) == 1 else ''
    body = resolve_instance(top, body_path) if body_path else None
    c.check('PD_BODY element is one instance', body is not None, body_path)
    if body is None:
        return c, None
    body_ports = {p.name: p for p in body.body.portList}
    outputs = {n: p for n, p in body_ports.items() if p.direction == ast.ArgumentDirection.Out}
    shell = resolve_instance(top, body_path.rsplit('/', 1)[0] + '/u_shell')
    c.check('u_shell sits next to the body', shell is not None)
    shell_ports = {p.name: p for p in shell.body.portList} if shell else {}

    # Every control is a tile net driven by an output of the always-on shell.
    for signal in CONTROLS:
        port = tile_ports.get(signal)
        driver_port = shell_ports.get(signal)
        bound = connection_symbol(shell, driver_port) if driver_port else None
        c.check(f'{signal} is driven by u_shell (PD_TILE)',
                port is not None and driver_port is not None and
                driver_port.direction == ast.ArgumentDirection.Out and
                bound is not None and bound.name == signal)
    for signal in FEEDBACK:
        port = tile_ports.get(signal)
        c.check(f'{signal} is a tile input for the platform acknowledgement',
                port is not None and port.direction == ast.ArgumentDirection.In)

    switch = by_name.get('create_power_switch', [])
    control = switch[0][1].get('-control_port', [[]])[0] if switch else []
    c.check('switch control is o_body_power_enable', as_list(control)[-1:] == ['o_body_power_enable'])

    # Isolation: one 0-clamp strategy for all outputs, explicit 1-clamp ports.
    clamp, strategies = {}, {}
    for positionals, options in by_name.get('set_isolation', []):
        name = positionals[0]
        strategies[name] = options
        value = int(options['-clamp_value'][0])
        signal = options['-isolation_signal'][0]
        sense = options['-isolation_sense'][0]
        c.check(f'{name} uses o_body_isolate active high',
                signal == 'o_body_isolate' and sense == 'high')
        c.check(f'{name} clamps on the always-on side',
                options.get('-location', [''])[0] == 'parent' and
                options.get('-isolation_supply_set', [''])[0] == 'SS_AON')
        if '-elements' in options:
            for element in as_list(options['-elements'][0]):
                port = element.rsplit('/', 1)[-1]
                ok = element.startswith(body_path + '/') and port in outputs
                c.check(f'{name} element {port} is a body output', ok)
                if ok:
                    clamp[port] = (value, name)
        elif options.get('-applies_to', [''])[0] == 'outputs':
            for port in outputs:
                clamp.setdefault(port, (value, name))
    missing = sorted(set(outputs) - set(clamp))
    c.check('every body output has a clamp', not missing, missing)

    crossings, unbound = [], []
    for name, port in sorted(outputs.items()):
        symbol = connection_symbol(body, port)
        if symbol is None:
            unbound.append(name)
            continue
        width = port.type.bitWidth if port.type else 1
        crossings.append(dict(port=name, net=symbol.hierarchicalPath, width=width,
                              clamp=clamp[name][0], strategy=clamp[name][1]))
    c.check('every body output drives a parent net', not unbound, unbound)

    retention_rules = by_name.get('set_retention', [])
    c.check('retention strategy present only for retention tiles',
            bool(retention_rules) == bool(retention))
    if retention_rules:
        options = retention_rules[0][1]
        c.check('retention save is o_body_save high',
                as_list(options['-save_signal'][0]) == ['o_body_save', 'high'])
        c.check('retention restore is o_body_restore high',
                as_list(options['-restore_signal'][0]) == ['o_body_restore', 'high'])
        c.check('retention covers the whole body', '-elements' not in options)

    pst = [pos[0] for pos, _ in by_name.get('add_pst_state', [])]
    c.check('power state table has TILE_ON and BODY_OFF', pst == ['TILE_ON', 'BODY_OFF'], pst)

    state = sequential_state(body)
    unsupported = [s['path'] for s in state if s.get('width') is None]
    c.check('every sequential element of the body is modelled', not unsupported, unsupported[:8])
    top_name = top.name
    intent = dict(
        schema=1, profile='tile_pg', tile_class=cls, upf=str(TILE_UPF.relative_to(ROOT)),
        retention=bool(retention), parameters=parameters,
        domains=dict(PD_TILE=dict(elements=['.'], supply='SS_AON', state='always_on'),
                     PD_BODY=dict(elements=[body_path], supply='SS_BODY', state='switchable')),
        switch=dict(name='SW_BODY', control='o_body_power_enable', ack='i_body_power_good'),
        isolation=dict(signal='o_body_isolate', sense='high', location='parent',
                       acknowledgement='i_body_isolation_ack', crossings=crossings),
        retention_rule=dict(save='o_body_save', restore='o_body_restore',
                            elements='all sequential elements of the body',
                            bits=sum(s['width'] * words(s) for s in state if s.get('width'))) if retention else None,
        state_policy=dict(
            always_on='u_shell: contexts, configuration, runtime state, stream queues, '
                      'tile_power_controller',
            drained='body FIFOs, RDU, result queues and pipelines before SAVING/ISOLATING',
            retained='every sequential element of u_body in RETENTION' if retention else None,
            reinitialized='every sequential element of u_body after OFF (REINITIALIZING flush)'),
        power_states=dict(TILE_ON=dict(VDD='ON', VDD_BODY='ON'),
                          BODY_OFF=dict(VDD='ON', VDD_BODY='OFF')),
        sequence=['DRAINING', 'SAVING', 'ISOLATING', 'POWERING_DOWN', 'RETENTION|OFF',
                  'POWERING_UP', 'RESTORING|REINITIALIZING', 'WAKEUP', 'ACTIVE'],
        sequential_elements=len(state),
        checks=c.rows)
    model = dict(top=top_name, body=body.hierarchicalPath, crossings=crossings, state=state,
                 retention=bool(retention), tile_outputs=sorted(
                     n for n, p in tile_ports.items() if p.direction == ast.ArgumentDirection.Out))
    return c, (intent, model)


def connection_text(text, start):
    """Return the end index of the balanced parenthesized expression at text[start]."""
    depth = 0
    for i in range(start, len(text)):
        depth += {'(': 1, ')': -1}.get(text[i], 0)
        if depth == 0:
            return i
    raise ValueError('unbalanced port connection')


def emit_isolated_tile(model, cls, path):
    """Copy the tile wrapper with the UPF isolation cells on the parent side.

    Every body output is rebound to a raw net. The original parent net is then
    driven by the clamp while o_body_isolate is high and by X while the body
    supply is off without isolation, as a UPF-aware simulator would do. The body
    keeps seeing its own unclamped outputs.
    """
    import re
    source = (ROOT / f'src/rtl/mosaic_blocks/{cls}.sv').read_text(encoding='utf-8')
    begin = source.index(f'{cls}_body #(')
    begin = source.rindex('\n', 0, begin) + 1
    instance = source.index(') u_body (', begin)
    end = connection_text(source, instance + len(') u_body '))
    ports = source[instance:end]
    indent = re.match(r'\s*', source[begin:]).group(0)
    declarations, assigns = [], []
    for x in model['crossings']:
        raw = f"upf_raw_{x['port']}"
        match = re.search(r'\.' + re.escape(x['port']) + r'\s*\(', ports)
        if match:
            close = connection_text(ports, match.end() - 1)
            net = ports[match.end():close].strip()
            ports = ports[:match.end()] + raw + ports[close:]
        else:
            star = ports.rindex('.*')
            net = x['port']
            ports = ports[:star] + f'.{x["port"]}({raw}), ' + ports[star:]
        clamp = f"{{{x['width']}{{1'b1}}}}" if x['clamp'] else f"{x['width']}'d0"
        declarations.append(f"{indent}wire [{x['width'] - 1}:0] {raw};")
        assigns.append(f"{indent}assign {net} = o_body_isolate === 1'b1 ? {clamp} :\n"
                       f"{indent}    o_body_power_enable === 1'b1 ? {raw} : {{{x['width']}{{1'bx}}}};")
    header = (f'{indent}// UPF emulation (src/upf/check_upf.py): ISO_BODY_* clamps on the '
              f'always-on side.\n')
    text = (source[:begin] + header + '\n'.join(declarations) + '\n' + source[begin:instance] +
            ports + source[end:end + 1])
    rest = source[end + 1:]
    semicolon = rest.index(';') + 1
    text += rest[:semicolon] + '\n' + '\n'.join(assigns) + rest[semicolon:]
    text = text.replace('// GENERATED', '// DERIVED', 1)
    path.write_text(f'// GENERATED by src/upf/check_upf.py from src/rtl/mosaic_blocks/{cls}.sv '
                    f'for power-aware emulation; do not edit.\n' + text, encoding='utf-8')


def emit_pa(model, path):
    """Write the power-aware emulation module derived from the recorded intent."""
    top = model['top']
    lines = [
        '`timescale 1ns / 1ps',
        '// GENERATED by src/upf/check_upf.py from src/upf/mosaic_tile_pg.upf; do not edit.',
        '// Power-aware emulation of the tile body domain for simulators without UPF',
        '// support. Instantiate it as an extra top-level module next to the tile.',
        'module mosaic_upf_pa;',
        f'    wire iso = {top}.o_body_isolate;',
        f'    wire pwr = {top}.o_body_power_enable;',
        f'    wire good = {top}.i_body_power_good;',
        f'    wire save = {top}.o_body_save;',
        f'    wire restore = {top}.o_body_restore;',
        '    integer power_off_events = 0, power_on_events = 0, saves = 0, restores = 0;',
        '    integer clamp_cycles = 0, violations = 0;',
        '    reg saved = 1\'b0, body_off = 1\'b0;',
        '',
    ]
    depth = max((len(s.get('dims', ())) for s in model['state']), default=0)
    for i, s in enumerate(model['state']):
        dims = ''.join(f' [{lo}:{hi}]' for lo, hi in s.get('dims', ()))
        lines.append(f"    reg [{s['width'] - 1}:0] sh{i}{dims};")
    if depth:
        lines.append('    integer ' + ', '.join(f'k{d}' for d in range(depth)) + ';')
    for task, body in (('corrupt_body', "{path}{{index}} = 'x;"),
                       ('save_body', 'sh{i}{{index}} = {path}{{index}};'),
                       ('restore_body', '{path}{{index}} = sh{i}{{index}};')):
        lines += ['', f'    task automatic {task};', '        begin']
        for i, s in enumerate(model['state']):
            lines.append('            ' + element_loops(s, body.format(path=s['path'], i=i)))
        lines += ['        end', '    endtask']
    lines.append('')
    known_outputs = ', '.join(f'{top}.{n}' for n in model['tile_outputs'])
    lines += [
        '    // Supply loss corrupts the whole body; retention keeps a shadow copy.',
        '    always @(pwr) begin',
        '        if (pwr === 1\'b0 && !body_off) begin',
        '            body_off = 1\'b1;',
        '            power_off_events = power_off_events + 1;',
        '            if (iso !== 1\'b1) begin',
        '                violations = violations + 1;',
        '                $display("MOSAIC_UPF_PA ERROR: body supply removed before isolation at %0t", $time);',
        '            end',
        '            corrupt_body;',
        '        end else if (pwr === 1\'b1 && body_off) begin',
        '            body_off = 1\'b0;',
        '            power_on_events = power_on_events + 1;',
        '        end',
        '    end',
        '    always @(negedge save) if (pwr === 1\'b1) begin',
        '        save_body;',
        '        saved = 1\'b1;',
        '        saves = saves + 1;',
        '    end',
        '    always @(posedge restore) begin',
        '        if (pwr !== 1\'b1 || good !== 1\'b1) begin',
        '            violations = violations + 1;',
        '            $display("MOSAIC_UPF_PA ERROR: restore without a valid body supply at %0t", $time);',
        '        end',
    ]
    if model['retention']:
        lines += ['        if (saved) begin', '            restore_body;',
                  '            restores = restores + 1;', '        end']
    lines += [
        '        saved = 1\'b0;',
        '    end',
        '    always @(posedge save) if (pwr !== 1\'b1) begin',
        '        violations = violations + 1;',
        '        $display("MOSAIC_UPF_PA ERROR: save without body supply at %0t", $time);',
        '    end',
        '    // Spec 11.23: isolation is released only with a valid domain.',
        '    always @(negedge iso) if (pwr !== 1\'b1 || good !== 1\'b1) begin',
        '        violations = violations + 1;',
        '        $display("MOSAIC_UPF_PA ERROR: isolation released before power good at %0t", $time);',
        '    end',
        f'    always @(posedge {top}.i_clk) if (body_off) begin',
        '        clamp_cycles = clamp_cycles + 1;',
        f'        if ((^{{{known_outputs}}}) === 1\'bx && {top}.i_rstb === 1\'b1) begin',
        '            violations = violations + 1;',
        '            if (violations < 8)',
        '                $display("MOSAIC_UPF_PA ERROR: unknown tile output while the body is off at %0t", $time);',
        '        end',
        '    end',
        '    final $display("MOSAIC_UPF_PA summary off=%0d on=%0d saves=%0d restores=%0d '
        f'clamped_cycles=%0d state={len(model["state"])} violations=%0d",',
        '        power_off_events, power_on_events, saves, restores, clamp_cycles, violations);',
        'endmodule',
        '',
    ]
    path.write_text('\n'.join(lines), encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--class', dest='cls', choices=CLASSES, action='append')
    parser.add_argument('--case', default='power', help='validation profile for the parameters')
    parser.add_argument('--no-retention', action='store_true')
    parser.add_argument('--write', action='store_true', help='refresh src/upf/generated')
    parser.add_argument('--emit-pa', type=Path, metavar='DIR',
                        help='write the emulation module and the isolated tile copy here')
    args = parser.parse_args(argv)
    classes = args.cls or list(CLASSES)
    if args.emit_pa and len(classes) != 1:
        parser.error('--emit-pa needs exactly one --class')
    ok = True
    for cls in classes:
        parameters = profile_parameters(cls, args.case)
        retention = not args.no_retention and bool(parameters.get('SUPPORT_RETENTION'))
        checker, result = analyze(cls, retention, parameters)
        for row in checker.rows:
            if row['status'] != 'PASS':
                print(f"{cls}: FAIL {row['check']} {row['detail']}")
        print(f"{cls}: {'PASS' if checker.passed else 'FAIL'} "
              f"({len(checker.rows)} checks, {len(result[1]['state']) if result else 0} "
              f"sequential elements in the body)")
        ok &= checker.passed
        if result and args.write:
            out = UPF_DIR / 'generated' / f'tile_pg_{cls}.json'
            out.parent.mkdir(exist_ok=True)
            out.write_text(json.dumps(result[0], indent=1, sort_keys=True) + '\n')
        if result and args.emit_pa:
            args.emit_pa.mkdir(parents=True, exist_ok=True)
            emit_pa(result[1], args.emit_pa / 'mosaic_upf_pa.sv')
            emit_isolated_tile(result[1], cls, args.emit_pa / f'{cls}.sv')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
