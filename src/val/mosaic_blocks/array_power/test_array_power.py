"""ARRAY_POWER_REQUEST through array_power_control and one cluster_power_domain per cluster.

The test plays the physical platform (switch, isolation, retention, SRAM and rail
acknowledgements) and drives runtime commands at the array root. The clusters are real.
"""
import os
import re
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

CP = dict(RUN=1, IDLE_ON=2, CLOCK_GATE=3, RETENTION=4, OFF=5, SET_POINT=6, RECOVER=8,
          TILE_ON=9, TILE_RETENTION=10, TILE_OFF=11)
TP = dict(ACTIVE=0, RETENTION=3, OFF=4)
ST = dict(ACTIVE=1, IDLE_ON=3, CLOCK_GATE=4, RETENTION=9, OFF=10)
OK, E_OWNER, E_RESOURCE, E_STATE, E_GENERATION, E_PACKAGE, E_UNSUPPORTED = 0, 2, 3, 4, 5, 6, 11


def array_inputs():
    text = Path(os.environ['ARRAY_RTL']).read_text()
    return re.findall(r'^\s*input wire\s*(?:\[[^\]]+\])?\s*(\w+)\s*,?\s*$', text, re.M)


class Bench:
    def __init__(self, dut, n):
        self.dut, self.n, self.tag = dut, n, 0
        self.settled, self.timer = [0]*n, [0]*n
        self.saved, self.restored = [0]*n, [0]*n
        self.states, self.busy_states = [[] for _ in range(n)], []
        self.owner, self.kernel, self.package, self.generation, self.epoch = 0x1111, 0x2222, 0x33445566, 0, 0

    def val(self, name):
        v = getattr(self.dut, name).value
        assert v.is_resolvable, f'{name} unresolved: {v}'
        return int(v)

    def field(self, name, c, w):
        return (self.val(name) >> (c*w)) & ((1 << w) - 1)

    async def platform(self):
        dut, n = self.dut, self.n
        while True:
            await RisingEdge(dut.i_clk)
            g = self.val
            dut.i_pg_power_good.value = g('o_pg_power_switch_enable')
            dut.i_pg_power_switch_ack.value = g('o_pg_power_switch_enable')
            dut.i_pg_isolation_ack.value = g('o_pg_isolation_enable')
            dut.i_pg_retention_save_ack.value = g('o_pg_retention_save')
            dut.i_pg_retention_restore_ack.value = g('o_pg_retention_restore')
            ready = 0
            for c in range(n):
                self.saved[c] |= self.field('o_pg_retention_save', c, 4)
                self.restored[c] |= self.field('o_pg_retention_restore', c, 4)
                point = self.field('o_pg_rail_point', c, 4)
                if point != self.settled[c]:
                    self.timer[c] += 1
                    if self.timer[c] >= 6:
                        self.settled[c], self.timer[c] = point, 0
                else:
                    self.timer[c] = 0
                    ready |= 1 << c
                state = self.field('o_pg_power_state', c, 5)
                if not self.states[c] or self.states[c][-1] != state:
                    self.states[c].append(state)
            dut.i_pg_voltage_ready.value = ready
            if g('o_busy'):
                self.busy_states.append(g('o_array_state'))

    async def tile_hooks(self):
        """Tile body hooks: acknowledgements follow the request within the same clock (a late ack is an error)."""
        dut = self.dut
        while True:
            await FallingEdge(dut.i_clk)
            dut.i_pg_tile_body_power_good.value = self.val('o_pg_tile_body_power_enable')
            dut.i_pg_tile_body_save_done.value = self.val('o_pg_tile_body_save')
            dut.i_pg_tile_body_restore_done.value = self.val('o_pg_tile_body_restore')
            dut.i_pg_tile_body_isolation_ack.value = self.val('o_pg_tile_body_isolate')

    async def boot(self):
        dut = self.dut
        for name in array_inputs():
            getattr(dut, name).value = 0
        dut.i_rstb.value = 0
        dut.i_runtime_response_ready.value = 1
        self.pg = hasattr(dut, 'i_pg_power_good')
        self.tiles = hasattr(dut, 'i_pg_tile_body_power_good')
        if self.pg:
            dut.i_pg_sram_power_ack.value = (1 << self.n) - 1
            dut.i_pg_clock_source_ready.value = (1 << self.n) - 1
            dut.i_pg_voltage_ready.value = (1 << self.n) - 1
            if self.tiles:
                dut.i_pg_tile_body_power_good.value = (1 << (4*self.n)) - 1
        cocotb.start_soon(Clock(dut.i_clk, 10, unit='ns').start())
        for _ in range(8):
            await RisingEdge(dut.i_clk)
        dut.i_rstb.value = 1
        if self.pg:
            cocotb.start_soon(self.platform())
            if self.tiles:
                cocotb.start_soon(self.tile_hooks())
        self.manifest = self.val('o_manifest_hash')

    async def until(self, predicate, limit=4000, what='condition'):
        for _ in range(limit):
            if predicate():
                return
            await RisingEdge(self.dut.i_clk)
        raise AssertionError(f'timeout waiting for {what}; states {self.states}')

    async def runtime(self, command, mask, power=0, **changes):
        dut = self.dut
        self.tag += 1
        fields = dict(i_runtime_valid=1, i_runtime_command=command, i_runtime_owner_id=self.owner,
                      i_runtime_kernel_id=self.kernel, i_runtime_array_package_id=self.package,
                      i_runtime_manifest_hash=self.manifest, i_runtime_cluster_mask=mask,
                      i_runtime_allocation_generation=self.generation, i_runtime_execution_epoch=self.epoch,
                      i_runtime_power_profile=power, i_runtime_flags=0, i_runtime_mapping_variant=0, i_runtime_qos_profile=0,
                      i_runtime_tag=self.tag, i_runtime_response_ready=1) | changes
        for name, value in fields.items():
            getattr(dut, name).value = value
        for _ in range(1000):
            await RisingEdge(dut.i_clk)
            if self.val('o_runtime_ready'):
                break
        else:
            raise AssertionError(('runtime blocked', command))
        dut.i_runtime_valid.value = 0
        for _ in range(8000):
            await RisingEdge(dut.i_clk)
            if self.val('o_runtime_response_valid'):
                assert self.val('o_runtime_response_tag') == self.tag
                assert self.val('o_runtime_response_command') == command
                return self.val('o_runtime_response_error_code')
        raise AssertionError(('runtime response missing', command))

    async def power(self, code, mask, point=0, **changes):
        return await self.runtime(15, mask, power=code | (point << 4), **changes)

    def state(self, c):
        return self.field('o_pg_power_state', c, 5)

    def tile(self, c, t):
        # ACTIVE, STALLED and IDLE all mean the tile is on.
        state = self.field('o_pg_tile_power_state', c*4 + t, 3)
        return 0 if state <= 2 else state

    def usable(self, c):
        return (self.val('o_cluster_usable') >> c) & 1


@cocotb.test()
async def array_power(dut):
    n = int(os.environ.get('ARRAY_CLUSTERS', '2'))
    b = Bench(dut, n)
    await b.boot()
    await b.until(lambda: b.val('o_cluster_usable') == (1 << n) - 1, what='all clusters usable after reset')
    dut._log.info('boot states %s', b.states)

    # Free cluster 1: retention, then run; the array reports POWER_TRANSITION while busy.
    last = n - 1
    mask = 1 << last
    assert await b.power(CP['RETENTION'], mask) == OK
    assert b.state(last) == ST['RETENTION'] and not b.usable(last)
    assert b.field('o_pg_sram_power_mode', last, 2) == 1 and b.field('o_pg_sram_array_enable', last, 1) == 1
    assert 7 in b.busy_states, 'array state must be POWER_TRANSITION while a request runs'
    assert await b.power(CP['RUN'], mask) == OK
    assert b.state(last) in (ST['ACTIVE'], ST['IDLE_ON']) and b.usable(last)

    # Free cluster: full power off and back.
    assert await b.power(CP['OFF'], mask) == OK
    assert b.state(last) == ST['OFF'] and b.field('o_pg_power_switch_enable', last, 1) == 0
    assert b.field('o_pg_sram_array_enable', last, 1) == 0 and not b.usable(last)
    assert await b.power(CP['RUN'], mask) == OK
    assert b.state(last) in (ST['ACTIVE'], ST['IDLE_ON']) and b.usable(last)

    # Both clusters in one request.
    full = (1 << n) - 1
    assert await b.power(CP['RETENTION'], full) == OK
    assert all(b.state(c) == ST['RETENTION'] for c in range(n))
    assert await b.power(CP['RUN'], full) == OK
    await b.until(lambda: b.val('o_cluster_usable') == full, what='usable again')

    if b.tiles:
        await tile_power_free(b, n)

    # Allocate cluster 0 and exercise the allocation checks.
    assert await b.runtime(1, 1) == OK
    b.generation = b.val('o_allocation_generations') & 0xffff
    assert await b.power(CP['OFF'], 1) == E_STATE, 'OFF on an allocated cluster loses its configuration'
    assert await b.power(CP['RETENTION'], 1, i_runtime_owner_id=b.owner + 1) == E_OWNER
    assert await b.power(CP['RETENTION'], 1, i_runtime_allocation_generation=b.generation + 1) == E_GENERATION
    assert await b.power(CP['RETENTION'], 1, i_runtime_array_package_id=b.package + 1) == E_PACKAGE
    assert await b.power(CP['RETENTION'], 1) == OK
    assert b.state(0) == ST['RETENTION'] and not b.usable(0)
    assert b.val('o_allocated') & 1, 'allocation survives retention'
    assert await b.power(CP['RUN'], 1) == OK
    assert b.state(0) in (ST['ACTIVE'], ST['IDLE_ON']) and b.usable(0)
    if b.tiles:
        await tile_power_allocated(b, n)

    # Operating point. Clusters that share a DVFS rail move together.
    rails = [int(x) for x in os.environ.get('ARRAY_RAILS', ','.join(str(i) for i in range(n))).split(',')]
    group = sum(1 << c for c in range(n) if rails[c] == rails[0])
    if group != 1:
        assert await b.power(CP['SET_POINT'], 1, point=2) == E_RESOURCE, 'a rail moves as a whole'
        assert b.field('o_pg_rail_point', 0, 4) == 0
    assert await b.power(CP['SET_POINT'], group, point=2) == OK
    for c in range(n):
        assert b.field('o_pg_rail_point', c, 4) == (2 if group >> c & 1 else 0)
    assert await b.power(CP['SET_POINT'], group, point=0) == OK
    assert b.field('o_pg_rail_point', 0, 4) == 0
    assert await b.power(CP['SET_POINT'], group, point=3) == E_UNSUPPORTED

    # Malformed requests leave every cluster untouched.
    before = [b.state(c) for c in range(n)]
    assert await b.power(CP['RUN'], 0) == E_RESOURCE
    assert await b.power(7, 1) == E_UNSUPPORTED
    assert await b.power(CP['RUN'], 1, i_runtime_flags=1) == E_UNSUPPORTED
    assert await b.power(CP['RUN'], 1, i_runtime_mapping_variant=1) == E_UNSUPPORTED
    assert await b.power(CP['RUN'], 1, i_runtime_manifest_hash=0) == E_PACKAGE
    assert await b.runtime(15, 1, power=0x11) == E_UNSUPPORTED
    assert [b.state(c) for c in range(n)] == before

    # Configuration is accepted only while the cluster clock and supply are on.
    last = n - 1
    assert await b.runtime(1, 1 << last, i_runtime_owner_id=0x77, i_runtime_kernel_id=0x88,
                           i_runtime_array_package_id=0x99) == OK
    gen = (b.val('o_allocation_generations') >> (16*last)) & 0xffff
    cfg = dict(i_cfg_cluster_slot=last, i_cfg_request_owner_id=0x77, i_cfg_request_kernel_id=0x88,
               i_cfg_array_package_id=0x99)
    for name, value in cfg.items():
        getattr(dut, name).value = value
    await b.until(lambda: b.usable(last) and b.val('o_cluster_usable') == (1 << n) - 1, what='usable after allocation')
    await b.until(lambda: int(dut.cfg_authorized.value) == 1, limit=300, what='configuration authorized while powered')
    assert await b.runtime(15, 1 << last, power=CP['RETENTION'], i_runtime_owner_id=0x77, i_runtime_kernel_id=0x88,
                           i_runtime_array_package_id=0x99, i_runtime_allocation_generation=gen) == OK
    await RisingEdge(dut.i_clk)
    assert int(dut.cfg_authorized.value) == 0, 'configuration closed while the cluster is retained'
    assert await b.runtime(15, 1 << last, power=CP['RUN'], i_runtime_owner_id=0x77, i_runtime_kernel_id=0x88,
                           i_runtime_array_package_id=0x99, i_runtime_allocation_generation=gen) == OK
    await b.until(lambda: int(dut.cfg_authorized.value) == 1, what='configuration reopens after RUN')

    dut._log.info('array power test passed; states %s', b.states)



async def tile_power_free(b, n):
    """Tile power commands and selective retention (command 15 codes 9-11, flags[3:0])."""
    dut = b.dut
    full = (1 << n) - 1
    await b.until(lambda: b.val('o_cluster_usable') == full, what='all clusters usable')
    last = n - 1
    mask = 1 << last
    tiles = lambda c: [b.tile(c, t) for t in range(4)]
    assert tiles(last) == [TP['ACTIVE']]*4

    # Gate two tiles of a free cluster; the others keep running.
    assert await b.power(CP['TILE_OFF'], mask, i_runtime_mapping_variant=0b0011) == OK
    assert tiles(last) == [TP['OFF'], TP['OFF'], 0, 0], tiles(last)
    assert b.usable(last), 'the cluster stays usable while tiles are off'
    # A cluster-wide retention or power-off needs every gateable tile on.
    assert await b.power(CP['RETENTION'], mask) == E_STATE
    assert await b.power(CP['OFF'], mask) == E_STATE
    assert await b.power(CP['TILE_ON'], mask, i_runtime_mapping_variant=0b0001) == OK
    assert tiles(last) == [TP['ACTIVE'], TP['OFF'], 0, 0]
    for t in (2, 3):
        code = await b.power(CP['TILE_RETENTION'], mask, i_runtime_mapping_variant=1 << t)
        assert code == OK, ('tile', t, code, tiles(last))
    assert tiles(last) == [TP['ACTIVE'], TP['OFF'], TP['RETENTION'], TP['RETENTION']]
    assert await b.power(CP['TILE_ON'], mask, i_runtime_mapping_variant=0b1111) == OK
    assert tiles(last) == [TP['ACTIVE']]*4
    # Another cluster is untouched.
    if n > 1:
        assert tiles(0) == [TP['ACTIVE']]*4

    # Malformed tile requests change nothing.
    before = [tiles(c) for c in range(n)]
    assert await b.power(CP['TILE_OFF'], mask) == E_UNSUPPORTED, 'a tile command needs a tile mask'
    assert await b.power(CP['TILE_OFF'], mask, i_runtime_mapping_variant=0x10) == E_UNSUPPORTED
    assert await b.power(CP['TILE_OFF'], mask, i_runtime_mapping_variant=1, i_runtime_flags=1) == E_UNSUPPORTED
    assert await b.power(CP['TILE_OFF'], mask, point=1, i_runtime_mapping_variant=1) == E_UNSUPPORTED
    assert await b.power(CP['RUN'], mask, i_runtime_mapping_variant=1) == E_UNSUPPORTED
    assert [tiles(c) for c in range(n)] == before


async def tile_power_allocated(b, n):
    """Allocated cluster 0: tiles may sleep with their context, groups 0 and 1 may be dropped."""
    tiles = lambda c: [b.tile(c, t) for t in range(4)]
    await b.until(lambda: b.usable(0), what='allocated cluster usable')
    # An allocated cluster keeps its configuration: tiles may sleep with their context, not power off.
    assert await b.power(CP['TILE_OFF'], 1, i_runtime_mapping_variant=1) == E_STATE
    assert await b.power(CP['TILE_RETENTION'], 1, i_runtime_mapping_variant=0b0110) == OK
    assert tiles(0) == [TP['ACTIVE'], TP['RETENTION'], TP['RETENTION'], TP['ACTIVE']]
    assert await b.power(CP['TILE_ON'], 1, i_runtime_mapping_variant=0b0110) == OK
    assert tiles(0) == [TP['ACTIVE']]*4

    # Selective retention: groups 0 and 1 may be dropped, groups 2 and 3 (fabric, control) must stay.
    assert await b.power(CP['RETENTION'], 1, i_runtime_flags=0b0100) == E_UNSUPPORTED
    assert await b.power(CP['RETENTION'], 1, i_runtime_flags=0b1000) == E_UNSUPPORTED
    assert await b.power(CP['RETENTION'], 1, i_runtime_flags=0b1_1111) == E_UNSUPPORTED
    assert await b.power(CP['RUN'], 1, i_runtime_flags=0b1100) == E_UNSUPPORTED, 'a mask belongs to RETENTION only'
    assert await b.power(CP['OFF'], 1, i_runtime_flags=0b1100) == E_UNSUPPORTED
    for flags, expect in ((0b1100, 0b1100), (0b1110, 0b1110), (0b1101, 0b1101), (0, 0b1111), (0b1111, 0b1111)):
        b.saved[0] = b.restored[0] = 0
        assert await b.power(CP['RETENTION'], 1, i_runtime_flags=flags) == OK, flags
        assert b.state(0) == ST['RETENTION'] and b.val('o_allocated') & 1
        assert b.saved[0] == expect, (flags, b.saved[0])
        assert await b.power(CP['RUN'], 1) == OK
        assert b.restored[0] == expect, (flags, b.restored[0])
        assert b.usable(0)
