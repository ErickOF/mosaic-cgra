"""Check every result and exception bit against the exact-rational oracle."""

from pyuvm import ConfigDB, uvm_analysis_export, uvm_scoreboard
from fp_multiplier.model import predict
from fp_multiplier.transaction import INPUTS, OUTPUTS


class FpScoreboard(uvm_scoreboard):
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
        assert actual == expected, (
            f'{obs.item.get_name()}/{obs.stage}: inputs={p}, actual={actual}, expected={expected}')
        if c.check_internals:
            zero = '0' * c.width
            for name, port in (('a', 'i_operand_a'), ('b', 'i_operand_b')):
                assert obs.internals[name] == (p[port] if event['kind'] == 'legal' else zero), (
                    f'Operand {name} not isolated: {obs.item.get_name()}')
        self.checked += 1
        self.coverage.record(obs, event)

    def check_phase(self):
        assert self.checked > 0, 'No actual floating-point observations'
