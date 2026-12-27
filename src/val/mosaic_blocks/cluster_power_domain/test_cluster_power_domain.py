"""Cluster power sequencing through cluster_power_domain (spec 11.12, 11.7, 11.23).

The test plays the physical platform: switches, isolation cells, retention
cells, SRAM macros and the DVFS regulator acknowledge after one clock, and the
array validates the allocation after the manager asks. With the power-aware
emulation (mosaic_cluster_upf_pa, instantiated as dut.u_upf_pa) the same run
checks the UPF intent: clamps, X on supply loss, retention and the rail.
"""
import os
import re
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'src/gen/cluster_power_manager'))
from cluster_power_manager_contract import CODES, pack, unpack  # noqa: E402

STATE, CMD, STATUS = CODES['state'], CODES['command'], CODES['status']
PA = os.getenv('MOSAIC_UPF_PA', '0') == '1'
RETAIN_EXPECTED = os.getenv('MOSAIC_UPF_EXPECT_RETENTION', '1') == '1'


def wrapper_inputs():
    text = (ROOT / 'src/rtl/mosaic_blocks/cluster_power_domain.sv').read_text()
    return re.findall(r'^\s*input wire\s*(?:\[[^\]]+\])?\s*(\w+)\s*,?\s*$', text, re.M)


class Platform:
    """Level-sensitive physical acknowledgements and the validation authority."""

    def __init__(self, dut):
        self.dut = dut
        self.settled = 0
        self.timer = 0
        self.pending = []
        self.responses = []
        self.states = []
        self.cycle = 0
        self.clear_groups()

    def value(self, name):
        v = getattr(self.dut, name).value
        return int(v) if v.is_resolvable else None

    def raw(self, name):
        """Unclamped cluster output (the physical platform sees the tile hooks before isolation)."""
        v = getattr(self.dut.u_cluster, name).value
        return int(v) if v.is_resolvable else None

    def sample_groups(self):
        """Retention and reset activity per group, for the selective-retention checks."""
        save = self.value('o_pm_retention_save') or 0
        restore = self.value('o_pm_retention_restore') or 0
        request = self.value('o_pm_cluster_reset_request')
        running = self.value('o_pm_cluster_clock_enable') or 0
        self.saved_seen |= save
        self.restored_seen |= restore
        if restore:
            self.after_restore = True
        if request is None or not self.after_restore:
            return
        if running and self.request_at_clock is None:
            # Reset requests when the cluster clock restarts: a kept group is already released.
            self.request_at_clock = request & 15
        if self.request_at_clock is not None:
            # A group still held at clock start that is released later was reinitialized by reset.
            self.released_later |= self.request_at_clock & ~request & 15
            if self.prev_request is not None:
                self.rerequested |= ~self.prev_request & request & 15
        self.prev_request = request

    def clear_groups(self):
        self.saved_seen = self.restored_seen = self.released_later = self.rerequested = 0
        self.request_at_clock = None
        self.after_restore = False
        self.prev_request = None

    def tile_hooks(self):
        """Per-tile body power domain acknowledgements: the platform mirrors each hook after a clock."""
        dut = self.dut
        if not hasattr(dut.u_cluster, 'o_tile_body_power_enable'):
            return
        enable, save = self.raw('o_tile_body_power_enable'), self.raw('o_tile_body_save')
        restore, isolate = self.raw('o_tile_body_restore'), self.raw('o_tile_body_isolate')
        full = (1 << len(dut.u_cluster.o_tile_body_power_enable)) - 1
        # Body supply follows the enable; an unresolved enable (cluster supply lost) is not a body fault.
        dut.i_tile_body_power_good.value = full if enable is None else enable
        dut.i_tile_body_save_done.value = save or 0
        dut.i_tile_body_restore_done.value = restore or 0
        dut.i_tile_body_isolation_ack.value = isolate or 0
        self.body_enable = enable

    async def run(self):
        dut = self.dut
        while True:
            await RisingEdge(dut.i_aon_clk)
            self.cycle += 1
            g = self.value
            dut.i_pm_isolation_ack.value = g('o_pm_isolation_enable') or 0
            dut.i_pm_reset_ack.value = g('o_pm_cluster_reset_request') or 0
            dut.i_pm_boundary_endpoint_ack.value = g('o_pm_boundary_endpoint_enable') or 0
            dut.i_pm_clock_stopped.value = int(not (g('o_pm_cluster_clock_enable') or 0))
            on = g('o_pm_power_switch_enable') or 0
            dut.i_pm_power_good.value = on
            dut.i_pm_power_switch_ack.value = on
            dut.i_pm_retention_save_ack.value = g('o_pm_retention_save') or 0
            dut.i_pm_retention_restore_ack.value = g('o_pm_retention_restore') or 0
            self.tile_hooks()
            requested = g('o_pm_rail_point') or 0
            if requested != self.settled:
                self.timer += 1
                dut.i_pm_voltage_ready.value = 0
                if self.timer >= 6:
                    self.settled, self.timer = requested, 0
            else:
                self.timer = 0
                dut.i_pm_voltage_ready.value = 1
            self.sample_groups()
            state = g('o_pm_power_state')
            if not self.states or self.states[-1] != state:
                self.states.append(state)
                if os.getenv('MOSAIC_UPF_TRACE') == '1':
                    dut._log.info('state %s clk=%s iso=%s point_req=%s active=%s sw=%s', state,
                                  g('o_pm_cluster_clock_enable'), g('o_pm_isolation_enable'),
                                  g('o_pm_rail_point'), g('o_pm_active_operating_point'),
                                  g('o_pm_power_switch_enable'))
            if g('o_pm_response_valid') and int(dut.i_pm_response_ready.value):
                self.responses.append(unpack('response', int(dut.o_pm_response_record.value)))
            if g('o_pm_revalidate_valid') and int(dut.i_pm_revalidate_ready.value):
                request = unpack('validation', int(dut.o_pm_revalidate_record.value))
                response = {n: request[n] for n in ('identity', 'boot_generation', 'serial', 'tag')}
                response |= dict(status=0, validity=15)
                self.pending.append((self.cycle + 2, pack('validation_response', **response)))
            ready = [p for p in self.pending if p[0] <= self.cycle]
            if ready and not int(dut.i_pm_revalidate_response_valid.value):
                self.pending.remove(ready[0])
                dut.i_pm_revalidate_response_record.value = ready[0][1]
                dut.i_pm_revalidate_response_valid.value = 1
            elif int(dut.i_pm_revalidate_response_valid.value) and g('o_pm_revalidate_response_ready'):
                dut.i_pm_revalidate_response_valid.value = 0


class Bench:
    def __init__(self, dut):
        self.dut, self.tag = dut, 0
        self.p = Platform(dut)

    async def step(self, n=1):
        for _ in range(n):
            await RisingEdge(self.dut.i_aon_clk)

    async def wait(self, predicate, limit=4000, what='condition'):
        for _ in range(limit):
            if predicate():
                return
            await self.step()
        raise AssertionError(f'timeout waiting for {what}; states {self.p.states[-6:]}')

    def state(self):
        return self.p.value('o_pm_power_state')

    async def boot(self):
        dut = self.dut
        for name in wrapper_inputs():
            getattr(dut, name).value = 0
        dut.i_aon_rstb.value = 0
        dut.i_rstb.value = 1
        dut.i_pm_response_ready.value = 1
        dut.i_pm_event_ready.value = 1
        dut.i_pm_command_authorized.value = 1
        dut.i_pm_system_privileged.value = 1
        dut.i_pm_cluster_allocated.value = 1
        dut.i_pm_allocation_owner_id.value = 0x1234
        dut.i_pm_allocation_kernel_id.value = 0x5678
        dut.i_pm_allocation_package_id.value = 0x11223344
        dut.i_pm_allocation_generation.value = 2
        dut.i_pm_execution_epoch.value = 7
        dut.i_pm_system_reset_generation.value = 1
        dut.i_pm_array_transition_authorized.value = 1
        dut.i_pm_system_transition_authorized.value = 1
        dut.i_pm_global_endpoint_drained.value = 1
        dut.i_pm_counter_snapshot_idle.value = 1
        dut.i_pm_debug_idle.value = 1
        dut.i_pm_voltage_ready.value = 1
        dut.i_pm_clock_source_ready.value = 1
        dut.i_pm_sram_power_ack.value = 1
        dut.i_pm_boundary_drained.value = 15
        dut.i_pm_boundary_source_valid.value = 15
        dut.i_pm_boundary_source_ready.value = 15
        dut.i_pm_revalidate_ready.value = 1
        dut.i_pm_power_good.value = 1
        dut.i_pm_power_switch_ack.value = 1
        if hasattr(dut, 'i_tile_body_power_good'):
            dut.i_tile_body_power_good.value = (1 << len(dut.i_tile_body_power_good)) - 1
            dut.i_tile_power_response_ready.value = (1 << len(dut.i_tile_power_response_ready)) - 1
        cocotb.start_soon(Clock(dut.i_aon_clk, 10, unit='ns').start(start_high=False))
        cocotb.start_soon(Clock(dut.i_functional_clk, 10, unit='ns').start(start_high=False))
        await Timer(1, unit='ns')
        cocotb.start_soon(self.p.run())
        await self.step(4)
        dut.i_aon_rstb.value = 1
        await self.wait(lambda: self.state() == STATE['IDLE_ON'] and
                        not self.p.value('o_pm_transition_active'), 6000, 'boot reconciliation')
        assert not self.p.value('o_pm_fatal_error'), 'fatal error after boot'

    def identity(self):
        return pack('identity', cluster_id=0, owner_id=0x1234, kernel_id=0x5678, package_id=0x11223344,
                    allocation_generation=2, epoch=7)

    async def config(self):
        d = self.dut
        await self.wait(lambda: self.p.value('o_pm_config_ready'), what='config_ready')
        d.i_pm_config_auto_clock_gate.value = 0
        d.i_pm_config_owner_check.value = 1
        d.i_pm_config_break_even.value = 1
        d.i_pm_config_idle_entry_cycles.value = 32
        d.i_pm_config_min_gated_residency.value = 8
        d.i_pm_config_wake_enable.value = 0xFFFF
        d.i_pm_config_allowed_states.value = 0x1E | 1 << STATE['RETENTION'] | 1 << STATE['OFF']
        d.i_pm_config_allowed_points.value = 1
        d.i_pm_config_valid.value = 1
        await self.step()
        d.i_pm_config_valid.value = 0
        await self.step()

    async def command(self, name, target, **fields):
        d = self.dut
        self.tag += 1
        ident = unpack('identity', self.identity())
        d.i_pm_command.value = CMD[name]
        d.i_pm_command_cluster_id.value = ident['cluster_id']
        d.i_pm_command_owner_id.value = ident['owner_id']
        d.i_pm_command_kernel_id.value = ident['kernel_id']
        d.i_pm_command_package_id.value = ident['package_id']
        d.i_pm_command_allocation_generation.value = ident['allocation_generation']
        d.i_pm_command_execution_epoch.value = ident['epoch']
        d.i_pm_command_operating_point.value = fields.get('point', 0)
        d.i_pm_command_expected_idle_cycles.value = fields.get('idle', 10000)
        d.i_pm_command_state_policy_id.value = fields.get('policy', 0)
        d.i_pm_command_flags.value = fields.get('flags', 0)
        d.i_pm_command_tag.value = self.tag
        d.i_pm_command_target_state.value = target
        d.i_pm_command_valid.value = 1
        for _ in range(3000):
            await self.step()
            if self.p.value('o_pm_command_ready'):
                break
        else:
            raise AssertionError('command never accepted')
        await self.step()
        d.i_pm_command_valid.value = 0
        tag = self.tag
        await self.wait(lambda: any(r['tag'] == tag for r in self.p.responses), 8000, f'response to {name}')
        response = next(r for r in reversed(self.p.responses) if r['tag'] == tag)
        if fields.get('reject'):
            assert response['status'] != STATUS['OK'], (name, response)
        else:
            assert response['status'] == STATUS['OK'], (name, response, self.p.states[-8:])
        return response

    def pa(self, name):
        return int(getattr(self.dut.u_upf_pa, name).value) if PA else 0

    async def wake(self):
        d = self.dut
        d.i_pm_wakeup_event.value = 1
        d.i_pm_wakeup_identity.value = self.identity()
        await self.step()
        d.i_pm_wakeup_event.value = 0
        await self.wait(lambda: not self.p.value('o_pm_transition_active') and
                        self.p.value('o_pm_cluster_clock_enable'), 8000, 'wake up')
        assert not self.p.value('o_pm_fatal_error') and self.p.value('o_pm_state_valid')


def outputs_known(dut, names):
    return [n for n in names if not getattr(dut, n).value.is_resolvable]


@cocotb.test()
async def power_gating_retention_and_dvfs(dut):
    b = Bench(dut)
    await b.boot()
    await b.config()
    response = await b.command('RUN', STATE['ACTIVE'])
    assert response['state'] == STATE['ACTIVE'], response
    assert b.p.value('o_pm_power_switch_enable') == 1 and b.p.value('o_pm_cluster_clock_enable') == 1
    dut._log.info('cluster ACTIVE after %d cycles', b.p.cycle)

    if PA:
        dut.u_upf_pa.arm_sram.value = 1
        await b.step()
        dut.u_upf_pa.arm_sram.value = 0
        await b.step()

    # DVFS: point 2 then back to point 0, each with the clock stopped and clamps held.
    for point in (2, 0):
        response = await b.command('SET_POINT', STATE['ACTIVE'], point=point)
        assert b.p.value('o_pm_active_operating_point') == point, response
        assert b.p.value('o_pm_cluster_clock_enable') == 1
    dut._log.info('DVFS points exercised: %s', [s for s in b.p.states if s is not None and 16 <= s <= 19][:4])

    # Retention: the cluster loses its supply, the scratchpad array keeps its rail.
    response = await b.command('RETENTION', STATE['RETENTION'], idle=64)
    assert response['state'] == STATE['RETENTION'], response
    assert b.p.value('o_pm_power_switch_enable') == 0 and b.p.value('o_pm_isolation_enable') == 0xF
    assert b.p.value('o_pm_sram_array_enable') == 1 and b.p.value('o_pm_sram_periph_enable') == 0
    unknown = outputs_known(dut, ['o_status_quiescent', 'o_runtime_response_valid', 'o_cfg_request_ready',
                                  'o_boundary_valid', 'o_memory_req_ready', 'o_mst_idle'])
    assert not unknown, f'clamped outputs unknown during retention: {unknown}'
    await b.step(80)
    await b.wake()
    assert b.p.value('o_pm_power_switch_enable') == 1 and b.p.value('o_pm_isolation_enable') == 0
    await b.command('RUN', STATE['ACTIVE'], flags=1)
    if PA:
        dut.u_upf_pa.check_sram.value = 1
        await b.step()
        dut.u_upf_pa.check_sram.value = 0
        await b.step()
        assert b.pa('sram_mismatch') == 0, 'scratchpad array lost its contents across retention'
        assert b.pa('restores') >= (4 if RETAIN_EXPECTED else 0), 'retention groups were not restored'

    # OFF: the array rail goes away with the cluster, the state is reinitialized by reset.
    response = await b.command('OFF', STATE['OFF'], idle=128)
    assert response['state'] == STATE['OFF'], response
    assert b.p.value('o_pm_power_switch_enable') == 0
    await b.step(150)
    await b.wake()
    assert not outputs_known(dut, ['o_status_quiescent', 'o_runtime_response_valid', 'o_cfg_request_ready'])
    await b.command('RUN', STATE['ACTIVE'], flags=1)
    await b.step(20)
    assert not b.p.value('o_pm_fatal_error')
    if PA:
        dut._log.info('PA off=%d on=%d saves=%d restores=%d periph_off=%d array_off=%d dvfs=%d violations=%d',
                      b.pa('power_off_events'), b.pa('power_on_events'), b.pa('saves'), b.pa('restores'),
                      b.pa('periph_off_events'), b.pa('sram_array_off_events'), b.pa('dvfs_changes'),
                      b.pa('violations'))


@cocotb.test()
async def selective_retention(dut):
    """RETENTION with a group mask: kept groups are saved and restored and never reset after the
    restore; the other groups lose their state and are reinitialized by reset on wake (spec 11.5)."""
    b = Bench(dut)
    await b.boot()
    await b.config()
    await b.command('RUN', STATE['ACTIVE'])
    # Reserved policy bits and a policy on OFF are rejected without any physical effect.
    for command, target, policy in (('RETENTION', STATE['RETENTION'], 0x10), ('OFF', STATE['OFF'], 0x3),
                                    ('RUN', STATE['ACTIVE'], 0x1)):
        before = (b.p.value('o_pm_power_switch_enable'), b.p.value('o_pm_isolation_enable'))
        await b.command(command, target, policy=policy, reject=True, idle=128)
        assert (b.p.value('o_pm_power_switch_enable'), b.p.value('o_pm_isolation_enable')) == before
    pa_before = [b.pa(f'restores_g{g}') for g in range(4)]
    for mask in (0b1100, 0b0101, 0b1011, 0b1111):
        b.p.clear_groups()
        response = await b.command('RETENTION', STATE['RETENTION'], idle=64, policy=mask)
        assert response['state'] == STATE['RETENTION'], response
        assert b.p.saved_seen == mask, (bin(mask), bin(b.p.saved_seen))
        await b.step(60)
        await b.wake()
        await b.command('RUN', STATE['ACTIVE'], flags=1)
        assert b.p.restored_seen == mask, (bin(mask), bin(b.p.restored_seen))
        lost = ~mask & 15
        # Lost groups are still in reset when the clock restarts and are released afterwards.
        assert b.p.request_at_clock == lost, ('reset requests at clock start', bin(mask), bin(b.p.request_at_clock))
        assert b.p.released_later == lost, ('reinitialization', bin(mask), bin(b.p.released_later))
        # No reset is requested again after the wake: kept groups are never reset once restored.
        assert b.p.rerequested == 0, ('reset requested after the restore', bin(b.p.rerequested))
        assert not outputs_known(dut, ['o_status_quiescent', 'o_runtime_response_valid', 'o_cfg_request_ready',
                                       'o_status_tile_versions', 'o_status_tile_idle_mask'])
        assert b.p.value('o_pm_functional_rstb') == 15, 'every group reset is released after wake'
        assert not b.p.value('o_pm_fatal_error')
    if PA:
        per_group = [b.pa(f'restores_g{g}') - pa_before[g] for g in range(4)]
        # masks 1100, 0101, 1011, 1111: groups restored 3, 2, 3, 4 times.
        expected = [sum(1 for m in (0b1100, 0b0101, 0b1011, 0b1111) if m >> g & 1) for g in range(4)]
        assert per_group == expected, (per_group, expected)
