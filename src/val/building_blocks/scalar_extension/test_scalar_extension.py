"""Run the decorated PyUVM test against the unclocked extension FU top."""

import cocotb
from cocotb.triggers import Event, Timer
from pyuvm import ConfigDB, test, uvm_test
from scalar_extension.config import ExtensionConfig
from scalar_extension.env import ExtensionEnv
from scalar_extension.sequences import ExtensionSequence
from scalar_extension.transaction import INPUTS


@test(timeout_time=5, timeout_unit='ms')
class ScalarExtensionTest(uvm_test):
    def build_phase(self):
        c = self.config = ExtensionConfig.from_environment()
        c.coverage_file.unlink(missing_ok=True)
        for name, width in c.widths.items():
            assert len(getattr(cocotb.top, name)) == width, f'Wrong port width: {name}'
        for name, value in c.parameters.items():
            assert int(getattr(cocotb.top, name).value) == value, f'Wrong parameter: {name}'
        assert int(cocotb.top.P.value) == c.position_bits
        assert int(cocotb.top.L.value) == c.length_bits
        assert hasattr(cocotb.top.g_datapath, 'g_saturation') == bool(c.saturation)
        ConfigDB().set(self, 'env.*', 'config', c)
        ConfigDB().set(self, 'env.*', 'active', dict(item=None, sample=Event()))
        self.env = ExtensionEnv('env', self)

    async def run_phase(self):
        self.raise_objection()
        for name in INPUTS:
            getattr(cocotb.top, name).value = 0
        await ExtensionSequence(self.config).start(self.env.sequencer)
        await Timer(1, unit='ps')
        self.drop_objection()
