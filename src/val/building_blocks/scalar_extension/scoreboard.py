"""Check every result/status bit against independently computed integer results."""

from pyuvm import ConfigDB, uvm_analysis_export, uvm_scoreboard
from scalar_extension.model import USES_B, USES_C, predict
from scalar_extension.transaction import INPUTS, OUTPUTS


class ExtensionScoreboard(uvm_scoreboard):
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
            legal = event['kind'] == 'legal'
            op = event.get('opcode')
            zero = '0' * c.width
            for name, port, used in (('a', 'i_operand_a', legal),
                                     ('b', 'i_operand_b', legal and op in USES_B),
                                     ('c', 'i_operand_c', legal and op in USES_C)):
                assert obs.internals[name] == (p[port] if used else zero), (
                    f'Operand {name} not isolated: {obs.item.get_name()}')
        self.checked += 1
        self.coverage.record(obs, event)

    def check_phase(self):
        assert self.checked > 0, 'No actual extension observations'
