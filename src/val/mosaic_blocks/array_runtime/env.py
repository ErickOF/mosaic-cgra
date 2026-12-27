import os
"""Reuses the array agent and monitor; the scoreboard and coverage are runtime specific."""
from mosaic_uvm.components import VerificationEnv, CoverageCollector
from mosaic_blocks.array.agent import ArrayAgent
from pyuvm import ConfigDB, uvm_subscriber


class ArrayRuntimeScoreboard(uvm_subscriber):
    """Passive ledger: the controller offers each array action once, and the array lane,
    admissions and results follow the controller's exactly-once contracts."""
    def build_phase(self):
        self.c = ConfigDB().get(self, '', 'config')
        self.coverage = ConfigDB().get(self, '', 'coverage')
        self.actions, self.admissions, self.results = [], [], []
        self.held = None

    def write(self, observation):
        if observation.phase != 'pre':
            return
        p = observation.ports
        self.coverage.cycles += 1
        if not p['i_rstb']:
            self.held = None
            return
        for name in ('o_rt_submit_ready', 'o_rt_array_runtime_valid', 'o_rt_admission_valid',
                     'o_rt_result_valid', 'o_allocated', 'o_running', 'o_fatal'):
            assert p[name] is not None, ('Unknown control', name)
        if p['o_rt_array_runtime_valid'] and not p['o_rt_adapter_busy']:
            self.actions.append(p['o_rt_array_runtime_record'])
        if p['o_rt_admission_valid'] and p['i_rt_admission_ready']:
            self.admissions.append(p['o_rt_admission_record'])
        if p['o_rt_result_valid'] and p['i_rt_result_ready']:
            self.results.append(p['o_rt_result_record'])

    def check_phase(self):
        assert len(self.results) <= len(self.admissions), 'Result before admission'


class ArrayRuntimeCoverage(CoverageCollector):
    def build_phase(self):
        super().build_phase()
        from collections import Counter
        self.cycles = 0
        self.bins = Counter()
        self.goals = dict.fromkeys(['reset', 'reconcile', 'elastic_hold', 'elastic_grow']
            if os.environ.get('ARRAY_RUNTIME_MODE') == 'elastic' else
            ['reset', 'reconcile', 'safe_point_suspended', 'safe_point_resize']
            if os.environ.get('ARRAY_RUNTIME_MODE') == 'safe_resize' else
            ['reset', 'reconcile', 'fault_reported', 'spared_to_healthy_cluster']
            if os.environ.get('ARRAY_RUNTIME_MODE') == 'sparing' else
            ['reset', 'reconcile', 'concurrent_admission',
            'config_through_service', 'concurrent_running', 'compute_event_to_runtime',
            'external_done_gated_release', 'ordered_release', 'adapter_exactly_once'], False)

    def hit(self, name):
        if name in self.goals:
            self.goals[name] = True
        self.bins[name] += 1

    def report(self):
        return dict(status='PASS' if all(self.goals.values()) else 'FAIL', goals=self.goals,
            bins=dict(self.bins), cycles=self.cycles, parameters=self.config.parameters,
            seed=self.config.seed, random_cycles=self.config.random_cycles,
            manifest_sha256=self.config.manifest['manifest_sha256'], hdl_assertions='NOT_RUN',
            lint='NOT_RUN', synthesis='Design Compiler (deferred)')


class ArrayRuntimeEnv(VerificationEnv):
    agent_type = ArrayAgent
    scoreboard_type = ArrayRuntimeScoreboard
    coverage_type = ArrayRuntimeCoverage
