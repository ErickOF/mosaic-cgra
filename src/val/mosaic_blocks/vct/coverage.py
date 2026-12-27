"""Coverage is credited by checked issues, commits and directed outcomes."""
from collections import Counter
from mosaic_uvm.components import CoverageCollector

class VctCoverage(CoverageCollector):
    def build_phase(self):
        super().build_phase()
        self.hits = set()
        self.counts = Counter()
        self.random_cycles = 0

    def hit(self, name):
        self.hits.add(name)

    def report(self):
        from mosaic_uvm.tile_selection import selection_report
        if (selected := selection_report(self)) is not None:
            return selected
        c = self.config
        goals = ['activation', 'backpressure', 'false_suppress', 'write_rf', 'write_predicate',
                 'write_bypass', 'validation_rejection', 'ownership_rejection', 'ordered_completion',
                 'exact_latency', 'partial_slices', 'invalid_slice',
                 'reset_pending', 'suspend_resume', 'drain', 'counters', 'terminate', 'unknown_reset', 'runtime_context_rejection',
                 'atomic_destinations', 'local_mask', 'inactive_x', 'write_vacc', 'accumulator_feedback']
        if c.REGISTER_BYPASS == 2:
            goals += ['bypass_timing_0', 'bypass_timing_1']
        goals += [f'opcode_{op}' for op in range(20) if op not in (18,19) or c.SUPPORT_MINMAX]
        if c.SUPPORT_MUL: goals.append('opcode_20')
        if c.SUPPORT_MAC: goals.append('opcode_21')
        goals += [f'mask_{m}' for m in range(1 << c.NUM_LANES)]
        goals += [f'format_{m}' for m in range(5)]
        goals += [f'predicate_{m}' for m in range(4)]
        if c.REQUIRE_CANONICAL_FORMAT: goals.append('format_rejection')
        else: goals.append('format_padding_allowed')
        if c.SUPPORT_PREDICATED_TOKEN: goals.append('false_token')
        if c.SUPPORT_SATURATION: goals.append('saturation')
        if c.BYPASS_PROFILE: goals.append('counter_slice_count')
        if c.FU_PROFILE:
            goals += ['write_sacc'] + [f'crossop_1_{op}' for op in range(5) if op not in (1,2) or c.SUPPORT_MINMAX]
        if c.FU_PROFILE == 2: goals.append('fu_2')
        if c.SUPPORT_BROADCAST: goals.append('fu_3')
        if c.SUPPORT_LANE_SELECT: goals.append('fu_4')
        if c.SYNC_PROFILE == 1: goals.append('rdu_delay')
        if c.SYNC_PROFILE == 1 and c.parameters.get('RDU_ALLOCATION', 0): goals.append('rdu_allocation')
        if c.SUPPORT_SPATIAL_TEMPORAL and c.CONTEXT_DEPTH > 1: goals.append('temporal')
        if c.CONTROL_PROTECTION or c.VRF_PROTECTION: goals.append('fault_containment')
        if c.SUPPORT_RETENTION: goals += ['retention', 'power_off']
        for mode in (1, 2):
            if c.SUPPORTED_PRECISIONS >> mode & 1:
                goals += [f'precision_{mode}_fu_0', f'precision_{mode}_boundaries',
                          f'precision_{mode}_flags']
                if c.FU_PROFILE: goals.append(f'precision_{mode}_fu_1')
                if c.FU_PROFILE == 2: goals.append(f'precision_{mode}_fu_2')
        if c.SUPPORTED_PRECISIONS != 1: goals.append('precision_rejection')
        if c.SUPPORT_REQUANT: goals.append('requant')
        goals.append('requant_rejection')
        if c.SUPPORT_FP32: goals.append('fp32')
        if c.SUPPORT_COMPLEX: goals.append('complex')
        if c.SUPPORT_MX: goals += ['mx'] + [f'mx_{n}' for n in range(6)]
        goals += ['fp32_rejection', 'complex_rejection', 'mx_rejection']
        if c.FU_PROFILE == 2:
            goals.append('fp_dot_rejection')
            goals += [f'fp_dot_{name}' for bit, name in ((1, 'fp16'), (2, 'bf16'))
                      if c.SUPPORT_FP_DOT & bit]
        if c.VECTOR_EXTENSION_PROFILE:
            goals += ['fu_6', 'extension_operations', 'extension_illegal', 'extension_rejection']
            goals += [f'crossop_6_{op}' for op in range(9)
                      if c.VECTOR_EXTENSION_PROFILE >> (0 if op <= 3 else 1) & 1]
        checks = {name: name in self.hits for name in goals}
        return dict(status='PASS' if all(checks.values()) else 'FAIL', framework='PyUVM',
            parameters=c.parameters, seed=c.seed, goals=checks, counts=dict(self.counts),
            random_transactions=self.random_cycles, hdl_assertions='NOT_RUN',
            synthesis='Design Compiler (deferred)')
