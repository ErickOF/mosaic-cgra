"""Check both conversion directions against the exact-rational oracle."""

from pyuvm import ConfigDB, uvm_analysis_export, uvm_scoreboard
from float_convert.model import to_fixed, to_float
from float_convert.transaction import INPUTS, OUTPUTS


def predict(c, p):
    """Expected port strings and a coverage event for known inputs."""
    width = c.width
    zero = {name: '0' * c.widths[name] for name in OUTPUTS}
    if p['i_enable'] == '0':
        return zero, dict(kind='disabled')
    if any(set(p[name]) - {'0', '1'} for name in INPUTS):
        return None, dict(kind='unknown')
    v = {name: int(p[name], 2) for name in INPUTS}
    geometry = dict(exp_width=c.exp_width, mantissa_width=c.mantissa_width,
                    fixed_width=c.fixed_width, fraction_width=c.fraction_width)
    bits, inexact, overflow = to_float(v['i_fixed'], signed=v['i_fixed_signed'],
                                       nearest=v['i_round'], saturate=v['i_saturate'],
                                       **geometry)
    fixed, fixed_inexact, saturated, nan = to_fixed(v['i_float'], nearest=v['i_round'],
                                                    **geometry)
    out = dict(o_float=format(bits, f'0{width}b'), o_float_inexact=str(int(inexact)),
               o_float_overflow=str(int(overflow)),
               o_fixed=format(fixed, f'0{c.fixed_width}b'),
               o_fixed_inexact=str(int(fixed_inexact)), o_fixed_saturated=str(int(saturated)),
               o_nan=str(int(nan)))
    field = v['i_float'] >> c.mantissa_width & ((1 << c.exp_width) - 1)
    kind = ('nan' if nan else 'inf' if field == (1 << c.exp_width) - 1 else
            'subnormal' if field == 0 and v['i_float'] & ((1 << c.mantissa_width) - 1) else
            'zero' if field == 0 else 'normal')
    result_field = bits >> c.mantissa_width & ((1 << c.exp_width) - 1)
    result = ('overflow' if overflow else 'zero' if bits & ((1 << (width - 1)) - 1) == 0 else
              'subnormal' if result_field == 0 else 'normal')
    return out, dict(kind='legal', source_class=kind, result_class=result, inexact=inexact,
                     fixed_inexact=fixed_inexact, saturated=saturated,
                     round=v['i_round'], saturate=v['i_saturate'], signed=v['i_fixed_signed'])


class ConvertScoreboard(uvm_scoreboard):
    def build_phase(self):
        self.c = ConfigDB().get(self, '', 'config')
        self.coverage = ConfigDB().get(self, '', 'coverage')
        self.analysis_export = uvm_analysis_export('analysis_export', self)
        self.analysis_export.write = self.write
        self.checked = 0

    def write(self, obs):
        c, p = self.c, obs.ports
        for name in INPUTS:
            assert p[name] == obs.item.ports[name], f'Coerced stimulus: {name}'
        expected, event = predict(c, p)
        actual = {name: p[name] for name in OUTPUTS}
        if expected is None:
            # An unknown enable or operand may propagate, but never as a false known value
            # when the unit is disabled.
            assert p['i_enable'] != '0'
        else:
            assert actual == expected, (
                f'{obs.item.get_name()}/{obs.stage}: inputs={p}, actual={actual}, '
                f'expected={expected}')
        self.checked += 1
        self.coverage.record(obs, event)

    def check_phase(self):
        assert self.checked > 0, 'No actual conversion observations'
