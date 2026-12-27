"""Run the VCT kernel programs on the actual VCT tile RTL."""
import os
import cocotb
from cocotb.triggers import Event, Timer
from pyuvm import ConfigDB, test, uvm_test
from vct.config import VctConfig
from vct.coverage import VctCoverage
from vct.env import VctEnv
from vct.transaction import INPUTS
from kernels.vct_kernels import VctKernels, KernelVctScoreboard
from kernels.vct_kernels_ext import VctKernelsExt


class VctKernelCoverage(VctCoverage):
    def report(self):
        c = self.config
        return dict(status='PASS' if 'kernels' in self.hits else 'FAIL', framework='PyUVM',
                    parameters=c.parameters, seed=c.seed, goals=dict(kernels='kernels' in self.hits))


class VctKernelEnv(VctEnv):
    coverage_type = VctKernelCoverage
    scoreboard_type = KernelVctScoreboard


@test(timeout_time=900, timeout_unit='ms')
class VctKernelTest(uvm_test):
    def build_phase(self):
        c = self.c = VctConfig.from_environment()
        c.coverage_file.unlink(missing_ok=True)
        for name, width in c.widths.items():
            assert len(getattr(cocotb.top, name)) == width, f'Wrong port width: {name}'
        ConfigDB().set(self, 'env.*', 'config', c)
        ConfigDB().set(self, 'env.*', 'active', dict(item=None, sample=Event(), contexts={}))
        self.env = VctKernelEnv('env', self)

    async def run_phase(self):
        self.raise_objection()
        cocotb.top.i_clk.value = 0
        cocotb.top.i_cfg_clk.value = 0
        for name in INPUTS:
            getattr(cocotb.top, name).value = 0
        sequence = (VctKernelsExt if os.environ.get('KERNEL_SET') else VctKernels)(self.c)
        sequence.coverage = self.env.coverage
        sequence.active = ConfigDB().get(self, 'env.agent', 'active')
        await sequence.start(self.env.sequencer)
        await Timer(1, unit='ns')
        self.drop_objection()
