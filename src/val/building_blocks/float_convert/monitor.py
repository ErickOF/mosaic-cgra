"""Sample the actual four-state ports."""

import cocotb
from cocotb.triggers import ReadOnly
from pyuvm import ConfigDB, uvm_analysis_port, uvm_monitor
from mosaic_uvm.logic import logic
from float_convert.transaction import INPUTS, OUTPUTS, Observation


class ConvertMonitor(uvm_monitor):
    def build_phase(self):
        self.c = ConfigDB().get(self, '', 'config')
        self.active = ConfigDB().get(self, '', 'active')
        self.ap = uvm_analysis_port('ap', self)

    async def run_phase(self):
        while True:
            await self.active['sample'].wait()
            await ReadOnly()
            self.ap.write(Observation(
                {name: logic(getattr(cocotb.top, name)) for name in (*INPUTS, *OUTPUTS)},
                self.active['item'], self.active['stage']))
            self.active['sample'].clear()
