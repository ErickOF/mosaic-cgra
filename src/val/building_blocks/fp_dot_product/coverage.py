"""Formats, term counts, accumulation, result classes and every IEEE flag."""

from collections import Counter
from mosaic_uvm.components import CoverageCollector


class DotCoverage(CoverageCollector):
    def build_phase(self):
        super().build_phase()
        self.events = Counter()
        self.results = set()
        self.flags = Counter()
        self.seen = Counter()
        self.random_transactions = 0

    def record(self, obs, event):
        if obs.stage != 'settled':
            return
        self.random_transactions += obs.item.random
        self.events[event['kind']] += 1
        if event['kind'] != 'legal':
            return
        self.results.add(event['result_class'])
        for flag in ('invalid', 'overflow', 'underflow', 'inexact'):
            self.flags[(event['bf16'], flag)] += event[flag]
        self.seen[('format', event['bf16'])] += 1
        self.seen[('empty', event['active'] == 0)] += 1
        self.seen[('full', event['active'] == self.config.num_terms)] += 1
        self.seen[('accumulate', obs.ports['i_accumulate'])] += 1
        self.seen[obs.item.get_name()] += 1

    def report(self):
        c = self.config
        goals = {'disabled': self.events['disabled'] > 0,
                 'random': self.random_transactions == c.random_cycles,
                 'fp16': self.seen[('format', 0)] > 0, 'bf16': self.seen[('format', 1)] > 0,
                 'empty_mask': self.seen[('empty', True)] > 0,
                 'full_mask': self.seen[('full', True)] > 0,
                 'accumulate': self.seen[('accumulate', '1')] > 0,
                 'cancellation': self.seen['cancellation'] > 0,
                 'unknown_enable': self.events['disabled'] > 1}
        for kind in ('zero', 'subnormal', 'normal', 'inf', 'qnan'):
            goals[f'result_{kind}'] = kind in self.results
        # An FP16 product (at most 2^32) cannot overflow binary32, even added to
        # the largest finite accumulator, so overflow is a BF16-only goal.
        goals['flag_overflow_bf16'] = self.flags[(1, 'overflow')] > 0
        for flag in ('invalid', 'inexact'):
            for fmt in (0, 1):
                goals[f'flag_{flag}_{"bf16" if fmt else "fp16"}'] = self.flags[(fmt, flag)] > 0
        goals['flag_underflow'] = (self.flags[(0, 'underflow')] + self.flags[(1, 'underflow')]) > 0
        return dict(status='PASS' if all(goals.values()) else 'FAIL', goals=goals,
                    parameters=c.parameters, seed=c.seed,
                    random_transactions=self.random_transactions, events=dict(self.events),
                    latency_registered_cycles=0, initiation_interval=1,
                    rounding='round to nearest, ties to even, per product and per addition',
                    summation_order='accumulator or -0, then active terms by index',
                    architectural_state=False)
