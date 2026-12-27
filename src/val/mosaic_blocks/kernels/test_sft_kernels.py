"""Run the SFT kernel programs on the actual SFT tile RTL."""
import cocotb
from cocotb.triggers import Event, Timer
from pyuvm import ConfigDB, test, uvm_test
from sft.config import SftConfig
from sft.coverage import SftCoverage
from sft.env import SftEnv
from sft.transaction import INPUTS
from kernels.sft_kernels import SftKernels


class SftKernelCoverage(SftCoverage):
    def report(self):
        c = self.config
        return dict(status='PASS' if 'kernels' in self.hits else 'FAIL', framework='PyUVM',
                    parameters=c.parameters, seed=c.seed, goals=dict(kernels='kernels' in self.hits),
                    cycles=self.cycles)


class SftKernelEnv(SftEnv):
    coverage_type = SftKernelCoverage


@test(timeout_time=400, timeout_unit='ms')
class SftKernelTest(uvm_test):
    def build_phase(self):
        c = self.c = SftConfig.from_environment()
        c.coverage_file.unlink(missing_ok=True)
        for name, width in c.widths.items():
            assert len(getattr(cocotb.top, name)) == width, f'Wrong port width: {name}'
        ConfigDB().set(self, 'env.*', 'config', c)
        ConfigDB().set(self, 'env.*', 'active', dict(item=None, sample=Event(), contexts={}))
        self.env = SftKernelEnv('env', self)

    async def run_phase(self):
        self.raise_objection()
        cocotb.top.i_clk.value = 0
        cocotb.top.i_cfg_clk.value = 0
        for name in INPUTS:
            getattr(cocotb.top, name).value = 0
        sequence = SftKernels(self.c)
        sequence.coverage = self.env.coverage
        sequence.active = ConfigDB().get(self, 'env.agent', 'active')
        await sequence.start(self.env.sequencer)
        await Timer(1, unit='ns')
        self.drop_objection()
