"""Run the decorated PyUVM test against the unclocked FP16/BF16 dot product."""

import cocotb
from cocotb.triggers import Event, Timer
from pyuvm import ConfigDB, test, uvm_test
from fp_dot_product.config import DotConfig
from fp_dot_product.env import DotEnv
from fp_dot_product.sequences import DotSequence
from fp_dot_product.transaction import INPUTS


@test(timeout_time=10, timeout_unit='ms')
class FpDotProductTest(uvm_test):
    def build_phase(self):
        c = self.config = DotConfig.from_environment()
        c.coverage_file.unlink(missing_ok=True)
        for name, width in c.widths.items():
            assert len(getattr(cocotb.top, name)) == width, f'Wrong port width: {name}'
        for name, value in c.parameters.items():
            assert int(getattr(cocotb.top, name).value) == value, f'Wrong parameter: {name}'
        ConfigDB().set(self, 'env.*', 'config', c)
        ConfigDB().set(self, 'env.*', 'active', dict(item=None, sample=Event()))
        self.env = DotEnv('env', self)

    async def run_phase(self):
        self.raise_objection()
        for name in INPUTS:
            getattr(cocotb.top, name).value = 0
        await DotSequence(self.config).start(self.env.sequencer)
        await Timer(1, unit='ps')
        self.drop_objection()
