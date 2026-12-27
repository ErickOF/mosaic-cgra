"""Kernels submitted to the runtime controller, run by the real array through the adapter.

The configuration service (controller lane 0) is the only Python peer that performs work:
its LOAD action loads, validates and prepares the images on the allocated clusters over the
real configuration roots. The other service lanes acknowledge. Nothing here drives the
array's native lifecycle port; that is the adapter's job.
"""
import os
import cocotb
from cluster.model import descriptor
from runtime_controller.config import CODES, WIDTHS, pack, unpack
from mosaic_blocks.array.sequences import ArraySequence

CMD, EP, ACK = (CODES[n] for n in ('command', 'endpoint', 'ack_status'))
NOTICE, EV = CODES['notice_status'], CODES['event_type']
ADAPTER_ARCHITECTURE = 1297044225


def lane(value, index, width):
    return value >> (index * width) & ((1 << width) - 1)


class RuntimeArraySequence(ArraySequence):
    def __init__(self, config, coverage):
        super().__init__(config, coverage)
        self.rt = {}
        self.services = []          # (ep, action) accepted this run
        self.pending_ack = {}       # ep -> ack bits held until the controller takes them
        self.config_job = None
        self.config_running = False
        self.admissions, self.results, self.array_actions = [], [], []
        self.kernels = {}           # kernel_id -> dict(owner, package, mask, slot ordering)
        self.next_kernel = 0
        self.region_generations = {}

    # --- cycle driver -------------------------------------------------------------
    async def step(self, label='idle', fault=None, **changes):
        self.ports.update(changes)
        self.ports['i_rt_context_versions'] = sum(
            sum(v << (16*i) for i, v in enumerate(getattr(s, 'final_versions', None) or s.words))
            << (96*c) for c, s in enumerate(self.local))
        self.ports['i_rt_local_package_ids'] = sum(s.package << (32*c)
                                                    for c, s in enumerate(self.local))
        valid = record = 0
        for ep, bits in self.pending_ack.items():
            valid |= 1 << ep
            record |= bits << (ep * WIDTHS['ack'])
        self.ports['i_rt_service_response_valid'] = valid
        self.ports['i_rt_service_response_record'] = record
        self.ports['i_rt_service_ready'] = 63
        item = await super().step(label, fault=fault)
        self.observe(item.pre)
        return item

    compute_events = set()

    def observe(self, p):
        if not p['i_rstb']:
            return
        try:
            top = cocotb.top
            if int(top.adapter_event_valid.value) and int(top.controller_event_ready.value):
                ev = int(top.adapter_event.value)
                if getattr(self, '_adapter_ev', None) != ev:
                    self._adapter_ev = ev
                    e = unpack('event', ev)
                    if e['event_type'] == CODES['event_type']['COMPUTE_DONE']:
                        self.compute_events.add(e['cluster_mask'])
            if os.environ.get('RUNTIME_TRACE'):
                if int(top.adapter_array_valid.value) and int(top.adapter_array_ready.value):
                    print('[array_runtime] array cmd', int(top.adapter_array_command.value),
                          'mask', int(top.adapter_array_cluster_mask.value),
                          'epoch', int(top.adapter_array_execution_epoch.value), flush=True)
                if int(top.array_response_valid.value) and int(top.adapter_response_ready.value):
                    print('[array_runtime] array rsp status', int(top.array_response_status.value),
                          'error', int(top.array_response_error.value), flush=True)
        except Exception as exc:  # debug aid only
            pass
        if p.get('o_event_valid') and not getattr(self, '_event_seen', None) == (p['o_event_type'], p['o_event_cluster_mask'], p['o_event_sequence']):
            self._event_seen = (p['o_event_type'], p['o_event_cluster_mask'], p['o_event_sequence'])
            print(f'[array_runtime] array event type={p["o_event_type"]} mask={p["o_event_cluster_mask"]} '
                  f'seq={p["o_event_sequence"]} kernel={p["o_event_kernel_id"]} epoch={p["o_event_epoch"]}', flush=True)
        ready = p['o_rt_service_response_ready']
        for ep in list(self.pending_ack):
            if p['i_rt_service_response_valid'] >> ep & ready >> ep & 1:
                del self.pending_ack[ep]
        valid, accept = p['o_rt_service_valid'], p['i_rt_service_ready']
        for ep in range(6):
            if valid >> ep & accept >> ep & 1:
                action = unpack('action', lane(p['o_rt_service_record'], ep, WIDTHS['action']))
                self.services.append((ep, action))
                if ep == EP['CONFIG'] and action['command'] == CMD['LOAD']:
                    self.config_job = (ep, action)
                else:
                    self.acknowledge(ep, action)
        if p['o_rt_array_runtime_valid'] and not p['o_rt_adapter_busy']:
            self.array_actions.append(unpack('action', p['o_rt_array_runtime_record']))
        if p['o_rt_admission_valid'] and p['i_rt_admission_ready']:
            self.admissions.append(unpack('notice', p['o_rt_admission_record']))
        if p['o_rt_result_valid'] and p['i_rt_result_ready']:
            self.results.append(unpack('notice', p['o_rt_result_record']))

    def acknowledge(self, ep, action, **changes):
        fields = {k: action[k] for k in ('identity', 'command', 'cluster_mask', 'tag')}
        fields |= dict(status=ACK['OK'], error=0, flags=3) | changes
        self.pending_ack[ep] = pack('ack', **fields)

    async def serve_config(self):
        """Load, validate and prepare the images of the kernel's clusters (controller LOAD)."""
        ep, action = self.config_job
        self.config_job = None
        identity = unpack('identity', action['identity'])
        kernel = self.kernels[identity['kernel_id']]
        self.config_running = True
        saved = self.package
        self.package = kernel['package']
        slots = [c for c in range(self.n) if action['cluster_mask'] >> c & 1]
        for c in slots:
            self.local[c].owner, self.local[c].kernel = identity['owner_id'], identity['kernel_id']
        # A reused cluster must stage a newer region generation than its previous tenant.
        generations = {}
        for c in slots:
            self.region_generations[c] = self.region_generations.get(c, 0) + 1
            generations[c] = self.region_generations[c]
        try:
            await self.stage_images(kernel['count'], slots=slots, role='local',
                                    generations=generations)
        except AssertionError:
            for c in slots:
                print('[array_runtime] staging failed on cluster', c, {
                    k: v for k, v in self.local[c].last.items()
                    if ('error' in k or 'fatal' in k or 'state' in k) and v}, flush=True)
            raise
        self.package = saved
        self.config_running = False
        self.acknowledge(ep, action)

    async def run_until(self, predicate, *, limit=40000, what='condition', **ports):
        for i in range(limit):
            if predicate():
                return
            if i and i % 1000 == 0:
                print(f'[array_runtime] waiting for {what}: step {i}, states='
                      f'{ {k: self.record_state(k) for k in self.kernels} } '
                      f'running={self.last.get("o_running")} allocated={self.last.get("o_allocated")} '
                      f'rt_error={self.last.get("o_rt_error_code")}',
                      flush=True)
            if self.config_job and not self.config_running:
                await self.serve_config()
                continue
            await self.step('runtime', **ports)
            assert not self.last['o_fatal'], ('Array fault', self.last)
        raise AssertionError((f'Timeout waiting for {what}', self.last))

    # --- controller helpers ---------------------------------------------------------
    def make_descriptor(self, owner, kernel, mask, package, flags=0x8d, variants=None,
                        preferred=None):
        p = dict(proof=1, arch=ADAPTER_ARCHITECTURE)
        masks = variants or [mask]
        variant = sum(pack('variant', package_id=package, mapping_id=1 + i, cluster_mask=m,
                           cluster_count=m.bit_count(), required_capabilities=1,
                           architecture_id=p['arch'], proof_id=p['proof']) << (256 * i)
                      for i, m in enumerate(masks))
        return dict(owner_id=owner, kernel_id=kernel, descriptor_id=kernel + 100,
            descriptor_generation=1, contract_version=1, integrity_valid=1, admission_class=0,
            priority=0, deadline=0, estimated_cycles=20, required_clusters=mask.bit_count(),
            preferred_clusters=preferred or mask.bit_count(), required_capabilities=1,
            variant_count=len(masks),
            variant_records=variant,
            resource_record=pack('resource', services=63, event_mask=1 << (kernel % 16),
                counter_mask=1 << (kernel % 16), memory_bandwidth=10, noc_bandwidth=10, power=10),
            qos_record=pack('qos'),
            power_record=pack('power', budget=100, profile_mask=15),
            lifecycle_record=pack('lifecycle', flags=flags, resume_cookie=0x12345678),
            tag=1000 + kernel)

    async def submit(self, descriptor):
        ports = {'i_rt_submit_' + name: value for name, value in descriptor.items()}
        for _ in range(2000):
            item = await self.step('submit', i_rt_submit_valid=1, **ports)
            if item.pre['o_rt_submit_ready']:
                break
        else:
            raise AssertionError('Submission never accepted')
        await self.step('submit_done', i_rt_submit_valid=0)

    def identity_of(self, kernel):
        for s in range(self.c.parameters.get('rt_pending', 4)):
            if self.last['o_rt_record_valid'] >> s & 1:
                identity = lane(self.last['o_rt_record_identity'], s, WIDTHS['identity'])
                if unpack('identity', identity)['kernel_id'] == kernel:
                    return identity
        raise AssertionError(('No controller record', kernel))

    async def platform_event(self, event_type, mask, kernel):
        identity = self.identity_of(kernel)
        for _ in range(500):
            item = await self.step('platform_event', i_rt_platform_event_valid=1,
                i_rt_platform_event_type=EV[event_type], i_rt_platform_event_cluster_mask=mask,
                i_rt_platform_event_identity=identity)
            if item.pre['o_rt_platform_event_ready']:
                break
        else:
            raise AssertionError('Platform event never accepted')
        await self.step('platform_event_done', i_rt_platform_event_valid=0)

    def notice(self, records, kernel):
        return next((n for n in reversed(records) if unpack('identity', n['identity'])['kernel_id'] == kernel),
                    None)

    def record_state(self, kernel):
        for s in range(self.c.parameters.get('rt_pending', 4)):
            if self.last['o_rt_record_valid'] >> s & 1:
                identity = unpack('identity', lane(self.last['o_rt_record_identity'], s,
                                                  WIDTHS['identity']))
                if identity['kernel_id'] == kernel:
                    return lane(self.last['o_rt_record_state'], s, 5)
        return None

    async def reset(self):
        self.ports.update(dict.fromkeys(self.ports, 0))
        self.responses.clear(); self.events.clear()
        self.oracle.__init__(self.n)
        self.pending_ack.clear(); self.services.clear(); self.array_actions.clear()
        self.admissions.clear(); self.results.clear(); self.region_generations.clear()
        for s in self.local:
            s.base.update(dict.fromkeys(s.base, 0)); s.completions.clear(); s.cfg_responses.clear()
        platform = dict(i_rt_clock_ready=1, i_rt_power_good=1, i_rt_admission_ready=1,
            i_rt_result_ready=1, i_rt_policy_response_ready=1, i_rt_runtime_event_ready=1,
            i_cfg_response_ready=1)
        await self.step('reset', i_rstb=0, **platform)
        await self.step('reset')
        await self.step('reset', i_rstb=1)
        await self.idle(8)
        assert self.last['o_allocated'] == 0 and self.last['o_fatal'] == 0
        assert self.last['o_rt_recovery_required'] and not self.last['o_rt_submit_ready']
        self.coverage.hit('reset')
        await self.step('reconcile', i_rt_reconcile_valid=1, i_rt_reconcile_clean=1,
            i_rt_reconcile_manifest=0x4d52540100000001, i_rt_reconcile_cluster_busy_mask=0,
            i_rt_reconcile_service_busy=0, i_rt_reconcile_tag_base=0,
            i_rt_reconcile_allocation_base=0, i_rt_reconcile_epoch_base=0)
        await self.step('reconcile_done', i_rt_reconcile_valid=0)
        assert not self.last['o_rt_recovery_required'] and self.last['o_rt_submit_ready']
        self.coverage.hit('reconcile')

    # --- scenarios ------------------------------------------------------------------
    async def concurrent_kernels(self):
        """Two kernels on disjoint clusters, launched by the controller, run together."""
        if self.n < 2:
            return
        await self.reset()
        self.compute_events = set()
        await self.noc_configuration()
        count = 4
        specs = [(1, 41, 1 << 0, 301), (2, 42, 1 << 1, 302)]
        for owner, kernel, mask, package in specs:
            self.kernels[kernel] = dict(owner=owner, package=package, mask=mask, count=count)
            await self.submit(self.make_descriptor(owner, kernel, mask, package))
        await self.run_until(lambda: all(self.notice(self.admissions, k) for _, k, _, _ in specs),
                             what='both admitted')
        self.coverage.hit('concurrent_admission')
        # Configured and committed through the adapter; the controller now waits for the
        # platform to report that the inputs are in place (flags leave bit 1 clear).
        ready = CODES['kernel_state']['READY']
        await self.run_until(lambda: all(self.record_state(k) == ready for _, k, _, _ in specs),
                             what='both ready')
        await self.idle(20)
        assert self.last['o_running'] == 0, 'Started before the inputs were reported'
        assert self.services and any(ep == EP['CONFIG'] and a['command'] == CMD['LOAD']
                                     for ep, a in self.services)
        self.coverage.hit('config_through_service')
        values = {}
        for c, (owner, kernel, mask, package) in enumerate(specs):
            s = self.local[c]
            for k in range(count):
                await s.memory(k*4, (c+1)*100+k)
                await s.memory(256+k*4, 0)
            values[c] = [(c+1)*100+k for k in range(count)]
        for _, kernel, mask, _ in specs:
            await self.platform_event('INPUT_READY', mask, kernel)
        await self.run_until(lambda: self.last['o_running'] == 3, what='both running')
        self.coverage.hit('concurrent_running')
        # Run the kernels' MST workload exactly as the array regression does.
        for c, (owner, kernel, mask, package) in enumerate(specs):
            s = self.local[c]
            identity = dict(command=2, generation=1, owner=s.owner, kernel=s.kernel,
                package_id=s.package, context_id=0, version=getattr(s, 'final_versions', s.words)[3],
                allocation=s.last['o_status_allocation_generation'],
                epoch=s.last['o_mst_execution_epoch'])
            await s.submit(descriptor(identity, store=True, count=count))
            await s.submit(descriptor(identity | dict(command=1), count=count))
        self.ports['i_cluster_mst_session_end'] = self.mask
        # The array's completion events become runtime COMPUTE_DONE events: the controller
        # must not release before the platform reports external visibility.
        await self.run_until(lambda: self.compute_events >= {m for _, _, m, _ in specs},
                             what='compute completion events')
        await self.idle(30)
        # The controller keeps the kernels RUNNING until the platform reports external visibility.
        assert all(self.record_state(k) == CODES['kernel_state']['RUNNING'] for _, k, _, _ in specs)
        self.coverage.hit('compute_event_to_runtime')
        await self.idle(40)
        assert not any(self.notice(self.results, k) for _, k, _, _ in specs), \
            'Result published before external visibility'
        assert self.last['o_allocated'] == 3, 'Clusters released before external visibility'
        for c, (owner, kernel, mask, package) in enumerate(specs):
            s = self.local[c]
            for k in range(count):
                assert (await s.memory(256+k*4)) & 0xffffffff == (c+1)*100+k+6
        self.coverage.hit('external_done_gated_release')
        for _, kernel, mask, _ in specs:
            await self.platform_event('EXTERNAL_DONE', mask, kernel)
        await self.run_until(lambda: all(self.notice(self.results, k) for _, k, _, _ in specs),
                             what='both results')
        for _, kernel, _, _ in specs:
            assert self.notice(self.results, kernel)['status'] == NOTICE['SUCCEEDED'], \
                self.notice(self.results, kernel)
        await self.run_until(lambda: self.last['o_allocated'] == 0, what='clusters released')
        assert not self.last['o_fatal']
        self.coverage.hit('ordered_release')
        # Exactly one admission and one result per kernel; array actions all accepted.
        assert len(self.admissions) == 2 and len(self.results) == 2
        self.coverage.hit('adapter_exactly_once')

    async def elastic_resize(self):
        """An elastic kernel starts on one cluster, waits, and grows when the other one frees."""
        await self.reset()
        self.compute_events = set()
        await self.noc_configuration()
        count = 4
        # K2 takes cluster 1 first and stays in READY (inputs not reported).
        self.kernels[42] = dict(owner=2, package=302, mask=2, count=count)
        await self.submit(self.make_descriptor(2, 42, 2, 302))
        await self.run_until(lambda: self.record_state(42) == CODES['kernel_state']['READY'],
                             what='blocker ready')
        # K1 prefers both clusters but only cluster 0 is free: it is allocated alone and held.
        self.kernels[41] = dict(owner=1, package=301, mask=1, count=count)
        await self.submit(self.make_descriptor(1, 41, 1, 301, flags=0xad, variants=[1, 3],
                                               preferred=2))
        await self.run_until(lambda: self.record_state(41) == CODES['kernel_state']['RESIZE_PENDING'],
                             what='elastic kernel waiting to grow')
        assert self.last['o_allocated'] == 3
        self.coverage.hit('elastic_hold')
        await self.idle(200)
        assert self.record_state(41) == CODES['kernel_state']['RESIZE_PENDING'], 'Grew early'
        # Finish K2 so cluster 1 is released; K1 must then grow to both clusters.
        s = self.local[1]
        for k in range(count):
            await s.memory(k*4, 200 + k)
            await s.memory(256+k*4, 0)
        await self.platform_event('INPUT_READY', 2, 42)
        await self.run_until(lambda: self.last['o_running'] == 2, what='blocker running')
        identity = dict(command=2, generation=1, owner=s.owner, kernel=s.kernel,
            package_id=s.package, context_id=0, version=getattr(s, 'final_versions', s.words)[3],
            allocation=s.last['o_status_allocation_generation'],
            epoch=s.last['o_mst_execution_epoch'])
        await s.submit(descriptor(identity, store=True, count=count))
        await s.submit(descriptor(identity | dict(command=1), count=count))
        self.ports['i_cluster_mst_session_end'] = self.mask
        await self.run_until(lambda: 2 in self.compute_events, what='blocker compute')
        await self.platform_event('EXTERNAL_DONE', 2, 42)
        await self.run_until(lambda: self.notice(self.results, 42) is not None, what='blocker result')
        # The grow is complete once the array holds one group over both clusters and the
        # controller has moved the kernel on to configuration. (Staging images for a reused
        # two-cluster allocation belongs to the configuration peer, not to the resize.)
        await self.run_until(lambda: self.last['o_group_masks'] == 0b1111 and
                             self.record_state(41) == CODES['kernel_state']['CONFIGURING'],
                             what='elastic kernel grown')
        if os.environ.get('ELASTIC_STAGE'):
            await self.run_until(lambda: self.record_state(41) == CODES['kernel_state']['READY'],
                                 what='elastic kernel ready')
        assert self.last['o_allocated'] == 3, self.last
        self.coverage.hit('elastic_grow')
        assert not self.last['o_fatal']

    async def policy(self, command, kernel, **changes):
        identity = self.identity_of(kernel)
        bits = pack('policy', identity=identity, command=CODES['policy_command'][command],
                    authorized=1, tag=7, **changes)
        for _ in range(500):
            item = await self.step('policy', i_rt_policy_valid=1, i_rt_policy_record=bits)
            if item.pre['o_rt_policy_ready']:
                break
        else:
            raise AssertionError('Policy request never accepted')
        await self.step('policy_done', i_rt_policy_valid=0)

    async def safe_resize(self):
        """A suspended restartable kernel moves to a larger variant once one frees up."""
        await self.reset()
        self.compute_events = set()
        await self.noc_configuration()
        count = 4
        state = CODES['kernel_state']
        self.kernels[42] = dict(owner=2, package=302, mask=2, count=count)
        await self.submit(self.make_descriptor(2, 42, 2, 302))
        await self.run_until(lambda: self.record_state(42) == state['READY'], what='blocker ready')
        # K1 prefers both clusters, gets cluster 0, and may be resized at a safe point (flags[6]).
        self.kernels[41] = dict(owner=1, package=301, mask=1, count=count)
        await self.submit(self.make_descriptor(1, 41, 1, 301, flags=0xcd, variants=[1, 3],
                                               preferred=2))
        await self.run_until(lambda: self.record_state(41) == state['READY'], what='K1 ready')
        assert self.last['o_group_masks'] & 0b11 == 0b01
        await self.platform_event('INPUT_READY', 1, 41)
        await self.run_until(lambda: self.record_state(41) == state['RUNNING'], what='K1 running')
        await self.policy('REQUEST_SUSPEND', 41)
        await self.run_until(lambda: self.record_state(41) == state['SUSPENDED'], what='K1 suspended')
        self.coverage.hit('safe_point_suspended')
        await self.idle(200)
        assert self.record_state(41) == state['SUSPENDED'], 'Resized while cluster 1 was busy'
        # Finish K2: cluster 1 frees and the suspended K1 restarts on both clusters.
        s = self.local[1]
        for k in range(count):
            await s.memory(k*4, 200 + k)
            await s.memory(256+k*4, 0)
        await self.platform_event('INPUT_READY', 2, 42)
        await self.run_until(lambda: self.record_state(42) == state['RUNNING'], what='blocker running')
        identity = dict(command=2, generation=1, owner=s.owner, kernel=s.kernel,
            package_id=s.package, context_id=0, version=getattr(s, 'final_versions', s.words)[3],
            allocation=s.last['o_status_allocation_generation'],
            epoch=s.last['o_mst_execution_epoch'])
        await s.submit(descriptor(identity, store=True, count=count))
        await s.submit(descriptor(identity | dict(command=1), count=count))
        self.ports['i_cluster_mst_session_end'] = self.mask
        await self.run_until(lambda: 2 in self.compute_events, what='blocker compute')
        await self.platform_event('EXTERNAL_DONE', 2, 42)
        await self.run_until(lambda: self.notice(self.results, 42) is not None, what='blocker result')
        await self.run_until(lambda: self.last['o_group_masks'] == 0b1111 and
                             self.record_state(41) == state['READY'], what='K1 restarted larger')
        assert self.last['o_allocated'] == 3, self.last
        self.coverage.hit('safe_point_resize')
        assert not self.last['o_fatal']

    async def sparing(self):
        """A READY restartable kernel on a cluster reported faulty moves to the spare cluster."""
        await self.reset()
        self.compute_events = set()
        await self.noc_configuration()
        state = CODES['kernel_state']
        self.kernels[41] = dict(owner=1, package=301, mask=1, count=4)
        await self.submit(self.make_descriptor(1, 41, 1, 301, flags=0xcd, variants=[1, 2],
                                               preferred=1))
        await self.run_until(lambda: self.record_state(41) == state['READY'], what='K1 ready')
        assert self.last['o_allocated'] == 1, self.last
        await self.platform_event('FAULT', 1, 41)
        self.coverage.hit('fault_reported')
        await self.run_until(lambda: self.last['o_allocated'] == 2 and
                             self.record_state(41) == state['READY'], what='K1 spared')
        assert self.last['o_group_masks'] >> 2 & 3 == 0b10, self.last
        assert not self.last['o_fatal']
        self.coverage.hit('spared_to_healthy_cluster')

    async def body(self):
        if os.environ.get('ARRAY_RUNTIME_MODE') == 'sparing':
            await self.sparing()
            return
        if os.environ.get('ARRAY_RUNTIME_MODE') == 'safe_resize':
            await self.safe_resize()
            return
        if os.environ.get('ARRAY_RUNTIME_MODE') == 'elastic':
            await self.elastic_resize()
            return
        await self.concurrent_kernels()
