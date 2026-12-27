"""Four-cluster array_control checks of cold migration and pre-configuration resizing.

Tagged Python responders play the native clusters, as in test_array_control. They qualify
the compound command sequencing (destination allocated before the source is released),
identity/stage/capacity rejection and rollback. The array integration tests instantiate the
actual clusters; this file only qualifies array_control with ENABLE_RESIZING/ENABLE_MIGRATION.
"""
import copy
import os
import sys
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[2]),
               str(Path(__file__).resolve().parents[3]/'gen/array')]
import cocotb
from cocotb.triggers import Event
from pyuvm import ConfigDB, test, uvm_test, uvm_sequence
from cluster.transaction import ClusterItem
from mosaic_uvm.components import VerificationEnv
from mosaic_blocks.array.agent import ArrayAgent
from mosaic_blocks.array.scoreboard import ArrayScoreboard
from mosaic_blocks.array.coverage import ArrayCoverage
from mosaic_blocks.array.config import ArrayConfig
from generate import cluster

N = 4
ALLOCATE, CONFIGURE, VALIDATE, COMMIT, START, SUSPEND, RESIZE, MIGRATE, RELEASE = 1, 2, 3, 4, 5, 6, 9, 10, 12
ERR_OWNER, ERR_RESOURCE, ERR_STATE, ERR_GENERATION, ERR_PACKAGE, ERR_CLUSTER, ERR_UNSUPPORTED, ERR_EPOCH = (
    2, 3, 4, 5, 6, 7, 11, 13)


class AdaptiveCoverage(ArrayCoverage):
    def build_phase(self):
        super().build_phase()
        if os.getenv('ARRAY_ADAPTIVE_MODE') == 'disabled':
            self.goals = dict.fromkeys(('runtime_exact_once', 'runtime_held', 'disabled_rejected'), False)
        else:
            self.goals = dict.fromkeys(('runtime_exact_once', 'runtime_held', 'migrate', 'migrate_order',
                'migrate_rollback', 'migrate_rejections', 'grow', 'shrink', 'resize_rejections',
                'running_rejected'), False)


class AdaptiveEnv(VerificationEnv):
    agent_type = ArrayAgent
    scoreboard_type = ArrayScoreboard
    coverage_type = AdaptiveCoverage


class AdaptiveSequence(uvm_sequence):
    def __init__(self, c, coverage):
        super().__init__('array_adaptive_cases')
        self.c, self.coverage = c, coverage
        self.p = {n: 0 for n, (direction, _) in c.ports.items() if direction == 'input' and n != 'i_clk'}
        self.pending, self.calls = {}, []
        self.reject = set()
        self.tag = self.index = 0
        self.generation = 0
        self.last = {}

    async def step(self, **changes):
        self.p.update(changes)
        self.p.update(i_cluster_response_valid=sum(1 << c for c in self.pending),
            i_cluster_response_command=sum(r[0] << (c*4) for c, r in self.pending.items()),
            i_cluster_response_tag=sum(r[1] << (c*16) for c, r in self.pending.items()),
            i_cluster_response_error=sum(r[2] << (c*8) for c, r in self.pending.items()))
        item = ClusterItem(f'adaptive_{self.index}', self.p)
        self.index += 1
        await self.start_item(item)
        await self.finish_item(item)
        pre = item.pre
        for c in tuple(self.pending):
            if pre['o_cluster_response_ready'] >> c & 1: del self.pending[c]
        if pre['i_rstb']:
            for c in range(N):
                if pre['o_cluster_valid'] >> c & 1 and pre['i_cluster_ready'] >> c & 1:
                    command = pre['o_cluster_command']
                    self.calls.append((c, command))
                    self.pending[c] = (command, pre['o_command_tag'], int(command == 1 and c in self.reject))
        self.last = item.post
        return item

    async def reset(self):
        self.p.update(dict.fromkeys(self.p, 0)); self.pending.clear(); self.calls.clear(); self.reject.clear()
        self.generation = 0
        for _ in range(3): await self.step()
        for _ in range(4): await self.step(i_rstb=1, i_cluster_ready=15, i_cluster_commit_ready=15,
            i_cluster_prepared=15, i_cluster_commit_complete=15, i_cluster_quiescent=15, i_network_idle=1, i_network_configured=1,
            i_events_empty=1, i_runtime_response_ready=1)

    async def command(self, command, mask, *, owner=1, kernel=2, package=3, generation=None, epoch=0, error=0):
        self.tag += 1
        generation = self.generation if generation is None else generation
        item = await self.step(i_runtime_valid=1, i_runtime_command=command, i_runtime_owner_id=owner,
            i_runtime_kernel_id=kernel, i_runtime_array_package_id=package, i_runtime_cluster_mask=mask,
            i_runtime_allocation_generation=generation, i_runtime_execution_epoch=epoch,
            i_runtime_context_id=0, i_runtime_local_package_ids=sum((11+c) << (32*c) for c in range(N)),
            i_runtime_context_versions=(1 << (96*N))-1, i_runtime_mapping_variant=0, i_runtime_qos_profile=0,
            i_runtime_power_profile=0, i_runtime_flags=0, i_runtime_tag=self.tag, i_runtime_response_ready=0)
        assert item.pre['o_runtime_ready']
        self.p['i_runtime_valid'] = 0
        for _ in range(200):
            if item.post['o_runtime_response_valid']: break
            item = await self.step()
        else: raise AssertionError('Control response timeout')
        assert item.post['o_runtime_response_error_code'] == error, (command, error, item.post)
        assert item.post['o_runtime_response_cluster_mask'] == mask
        await self.step()
        await self.step(i_runtime_response_ready=1)
        await self.step()

    def field(self, name, c, width):
        return self.last[name] >> (c*width) & ((1 << width)-1)

    async def allocate(self, mask, owner=1, kernel=2, package=3):
        await self.command(ALLOCATE, mask, owner=owner, kernel=kernel, package=package, generation=self.serial)
        self.serial += 1

    async def body(self):
        # Disabled profile first would need a second elaboration; the regression covers it separately.
        await self.reset()
        self.serial = 0
        if os.getenv('ARRAY_ADAPTIVE_MODE') == 'disabled':
            await self.allocate(0b0011)
            gen = self.field('o_allocation_generations', 0, 16)
            await self.command(MIGRATE, 0b1100, generation=gen, error=ERR_UNSUPPORTED)
            await self.command(RESIZE, 0b0111, generation=gen, error=ERR_UNSUPPORTED)
            assert self.last['o_allocated'] == 0b0011 and self.last['o_fatal'] == 0
            self.coverage.hit('disabled_rejected')
            return
        await self.allocate(0b0011)
        gen = self.field('o_allocation_generations', 0, 16)
        assert gen == 1 and self.field('o_allocation_generations', 1, 16) == 1
        # --- cold migration 0,1 -> 2,3 -----------------------------------------------------
        self.calls.clear()
        await self.command(MIGRATE, 0b1100, generation=gen)
        assert self.calls == [(2, 1), (3, 1), (0, 9), (1, 9)], self.calls
        self.coverage.hit('migrate_order')
        assert self.last['o_allocated'] == 0b1100, self.last['o_allocated']
        assert self.field('o_group_masks', 2, N) == 0b1100 and self.field('o_group_masks', 3, N) == 0b1100
        assert self.field('o_group_masks', 0, N) == 0
        assert self.field('o_owner_ids', 2, 16) == 1 and self.field('o_kernel_ids', 3, 16) == 2
        assert self.field('o_array_package_ids', 2, 32) == 3 and self.field('o_owner_ids', 0, 16) == 0
        gen = self.field('o_allocation_generations', 2, 16)
        assert gen == 2 and self.field('o_allocation_generations', 3, 16) == 2
        assert self.last['o_fatal'] == 0 and not self.last['o_running']
        self.generation = gen
        self.serial = 2
        self.coverage.hit('migrate')
        # The migrated allocation proceeds through the ordinary lifecycle.
        await self.command(CONFIGURE, 0b1100, generation=gen)
        await self.command(VALIDATE, 0b1100, generation=gen)
        await self.command(COMMIT, 0b1100, generation=gen)
        await self.command(START, 0b1100, generation=gen, epoch=1)
        assert self.last['o_running'] == 0b1100
        # --- migration rejections ----------------------------------------------------------
        await self.command(MIGRATE, 0b0011, generation=gen, epoch=1, error=ERR_STATE)       # running
        self.coverage.hit('running_rejected')
        await self.command(SUSPEND, 0b1100, generation=gen, epoch=1)
        await self.command(MIGRATE, 0b0011, generation=gen, epoch=1)                          # suspended: legal
        gen = self.field('o_allocation_generations', 0, 16)
        assert gen == 3 and self.last['o_allocated'] == 0b0011
        assert self.field('o_execution_epochs', 0, 8) == 1
        self.generation = gen
        self.serial = 3
        await self.command(MIGRATE, 0b0011, generation=gen, epoch=1, error=ERR_RESOURCE)    # not free
        await self.command(MIGRATE, 0b0100, generation=gen, epoch=1, error=ERR_RESOURCE)     # size mismatch
        await self.command(MIGRATE, 0b1100, generation=gen + 1, epoch=1, error=ERR_GENERATION)
        await self.command(MIGRATE, 0b1100, generation=gen, epoch=0, error=ERR_EPOCH)
        await self.command(MIGRATE, 0b1100, generation=gen, epoch=1, package=9, error=ERR_PACKAGE)
        await self.command(MIGRATE, 0b1100, generation=gen, epoch=1, owner=7, error=ERR_OWNER)
        self.coverage.hit('migrate_rejections')
        await self.command(RELEASE, 0b0011, generation=gen, epoch=1)
        assert self.last['o_allocated'] == 0
        # --- migration rollback: destination allocation partly rejected -----------------------
        await self.reset(); self.serial = 0
        await self.allocate(0b0001)
        gen = self.field('o_allocation_generations', 0, 16)
        self.reject = {3}
        self.calls.clear()
        await self.command(MIGRATE, 0b1000, generation=gen, error=ERR_CLUSTER)
        assert self.last['o_allocated'] == 0b0001 and self.last['o_fatal'] == 0, self.last
        assert self.calls == [(3, 1)], self.calls
        self.coverage.hit('migrate_rollback')
        # --- resizing -------------------------------------------------------------------------
        await self.reset(); self.serial = 0
        await self.allocate(0b0011)
        gen = self.field('o_allocation_generations', 0, 16)
        self.calls.clear()
        await self.command(RESIZE, 0b0111, generation=gen)                                   # grow by cluster 2
        assert self.calls == [(2, 1)], self.calls
        assert self.last['o_allocated'] == 0b0111
        assert all(self.field('o_group_masks', c, N) == 0b0111 for c in range(3))
        assert all(self.field('o_allocation_generations', c, 16) == gen for c in range(3))
        assert all(self.field('o_owner_ids', c, 16) == 1 for c in range(3))
        self.coverage.hit('grow')
        self.calls.clear()
        await self.command(RESIZE, 0b0101, generation=gen)                                   # shrink: drop cluster 1
        assert self.calls == [(1, 9)], self.calls
        assert self.last['o_allocated'] == 0b0101
        assert self.field('o_group_masks', 0, N) == 0b0101 and self.field('o_group_masks', 2, N) == 0b0101
        assert self.field('o_group_masks', 1, N) == 0 and self.field('o_owner_ids', 1, 16) == 0
        self.coverage.hit('shrink')
        await self.command(RESIZE, 0b0101, generation=gen, error=ERR_RESOURCE)              # unchanged
        await self.command(RESIZE, 0b1010, generation=gen, error=ERR_RESOURCE)              # neither superset nor subset
        await self.allocate(0b1000, owner=5, kernel=6, package=8)
        await self.command(RESIZE, 0b1101, generation=gen, error=ERR_RESOURCE)              # needs an allocated cluster
        await self.command(CONFIGURE, 0b0101, generation=gen)
        await self.command(RESIZE, 0b0111, generation=gen, error=ERR_STATE)                 # already configured
        self.coverage.hit('resize_rejections')
        await self.reset()


@test(timeout_time=100, timeout_unit='ms')
class ArrayAdaptiveTest(uvm_test):
    def build_phase(self):
        c = ArrayConfig.from_environment()
        manifest = copy.deepcopy(c.manifest)
        manifest['descriptor']['clusters'] = [dict(id=i) for i in range(N)]
        self.c = ArrayConfig(c.artifacts, manifest, cluster.ports('array_control', dict(N=N)),
                             c.seed, c.random_cycles, c.coverage_file)
        active = dict(pre=Event(), post=Event(), reset_count=0, fault_mode=False)
        ConfigDB().set(self, 'env.*', 'config', self.c)
        ConfigDB().set(self, 'env.*', 'active', active)
        self.env = AdaptiveEnv('env', self)

    async def run_phase(self):
        self.raise_objection()
        cocotb.top.i_clk.value = 0
        for n, (direction, _) in self.c.ports.items():
            if direction == 'input' and n != 'i_clk': getattr(cocotb.top, n).value = 0
        await AdaptiveSequence(self.c, self.env.coverage).start(self.env.sequencer)
        self.drop_objection()
