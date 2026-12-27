"""Run the MST kernel programs on the actual MST tile RTL."""
import cocotb
from cocotb.triggers import Event, Timer
from pyuvm import ConfigDB, test, uvm_test
from mst.config import MstConfig
from mst.coverage import MstCoverage
from mst.env import MstEnv
from mst.transaction import INPUTS
from kernels.mst_kernels import MstKernels


class MstKernelCoverage(MstCoverage):
    def report(self):
        c = self.config
        return dict(status='PASS' if self.bins['kernels'] else 'FAIL', framework='PyUVM',
                    parameters=c.parameters, seed=c.seed, goals=dict(kernels=bool(self.bins['kernels'])))


class MstKernelEnv(MstEnv):
    coverage_type = MstKernelCoverage


@test(timeout_time=900, timeout_unit='ms')
class MstKernelTest(uvm_test):
    def build_phase(self):
        c = self.c = MstConfig.from_environment()
        c.coverage_file.unlink(missing_ok=True)
        for name, width in c.widths.items():
            assert len(getattr(cocotb.top, name)) == width, f'Wrong port width: {name}'
        ConfigDB().set(self, 'env.*', 'config', c)
        ConfigDB().set(self, 'env.*', 'active', dict(item=None, sample=Event(), contexts={}))
        self.env = MstKernelEnv('env', self)

    async def run_phase(self):
        self.raise_objection()
        cocotb.top.i_clk.value = 0
        cocotb.top.i_cfg_clk.value = 0
        for name in INPUTS:
            getattr(cocotb.top, name).value = 0
        sequence = MstKernels(self.c)
        sequence.coverage = self.env.coverage
        sequence.active = ConfigDB().get(self, 'env.agent', 'active')
        await sequence.start(self.env.sequencer)
        await Timer(1, unit='ns')
        self.drop_objection()
