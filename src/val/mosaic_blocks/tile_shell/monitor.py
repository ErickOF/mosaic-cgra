"""Observe actual pre-NBA transfers in both domains and settled public outputs."""
import cocotb
from cocotb.triggers import Timer, RisingEdge, ReadOnly
from pyuvm import ConfigDB, uvm_analysis_port, uvm_monitor
from mosaic_uvm.logic import logic
from tile_shell.transaction import INPUTS, OUTPUTS, Observation

class TileShellMonitor(uvm_monitor):
    def build_phase(self):
        self.active = ConfigDB().get(self, '', 'active')
        self.c = ConfigDB().get(self, '', 'config')
        self.ap = uvm_analysis_port('ap', self)

    def observe(self, domain):
        item = self.active['item']
        obs = Observation({n: logic(getattr(cocotb.top, n)) for n in (*INPUTS, *OUTPUTS)}, domain, item)
        # Registered runtime port: the shell takes the command from its one-entry
        # register, so the model has to see that handshake. Sequences keep the port's.
        seen = obs
        if domain == 'core':
            b = cocotb.top.g_shell
            seen = Observation(obs.ports | {'o_runtime_request_ready': logic(b.rq_ready_int),
                'i_runtime_request_valid': logic(b.rq_valid)} | {'i_runtime_request_' + n: logic(getattr(b, 'rq_' + n))
                for n in ('command', 'owner_id', 'kernel_id', 'context_id', 'tag')}, domain, item)
        self.ap.write(seen)
        if domain == 'post':
            item.post = obs.ports
        else:
            item.edges[domain] = obs.ports

    async def edges(self, clock, domain):
        while True:
            await RisingEdge(clock)
            self.observe(domain)

    async def run_phase(self):
        await Timer(1, unit='ns')
        tasks = [cocotb.start_soon(self.edges(cocotb.top.i_clk, 'core'))]
        if self.c.CONFIG_ASYNC:
            tasks.append(cocotb.start_soon(self.edges(cocotb.top.i_cfg_clk, 'cfg')))
        try:
            while True:
                await self.active['sample'].wait()
                await ReadOnly()
                self.observe('post')
                self.active['sample'].clear()
        finally:
            for task in tasks:
                task.cancel()
