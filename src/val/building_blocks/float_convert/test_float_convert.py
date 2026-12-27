"""Run the decorated PyUVM test against the unclocked FP16/BF16 converter."""

import cocotb
from cocotb.triggers import Event, Timer
from pyuvm import ConfigDB, test, uvm_test
from float_convert.config import ConvertConfig
from float_convert.env import ConvertEnv
from float_convert.sequences import ConvertSequence
from float_convert.transaction import INPUTS


@test(timeout_time=20, timeout_unit='ms')
class FloatConvertTest(uvm_test):
    def build_phase(self):
        c = self.config = ConvertConfig.from_environment()
        c.coverage_file.unlink(missing_ok=True)
        for name, width in c.widths.items():
            assert len(getattr(cocotb.top, name)) == width, f'Wrong port width: {name}'
        for name, value in c.parameters.items():
            assert int(getattr(cocotb.top, name).value) == value, f'Wrong parameter: {name}'
        ConfigDB().set(self, 'env.*', 'config', c)
        ConfigDB().set(self, 'env.*', 'active', dict(item=None, sample=Event()))
        self.env = ConvertEnv('env', self)

    async def run_phase(self):
        self.raise_objection()
        for name in INPUTS:
            getattr(cocotb.top, name).value = 0
        await ConvertSequence(self.config).start(self.env.sequencer)
        await Timer(1, unit='ps')
        self.drop_objection()
