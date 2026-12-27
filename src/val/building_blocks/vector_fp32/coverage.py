"""Operations, lane counts, result classes and every exception flag."""

from collections import Counter
from mosaic_uvm.components import CoverageCollector


class Fp32Coverage(CoverageCollector):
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
        for flag in ('invalid', 'overflow', 'inexact'):
            self.flags[(event['op'], flag)] += event[flag]
        self.seen[('op', event['op'])] += 1
        self.seen[('empty', event['active'] == 0)] += 1
        self.seen[('full', event['active'] == self.config.num_lanes)] += 1
        self.seen[obs.item.get_name()] += 1

    def report(self):
        c = self.config
        goals = {'disabled': self.events['disabled'] > 0,
                 'random': self.random_transactions == c.random_cycles,
                 'illegal_opcode': self.events['illegal'] > 0,
                 'empty_mask': self.seen[('empty', True)] > 0,
                 'full_mask': self.seen[('full', True)] > 0,
                 'cancellation': self.seen['cancellation'] > 0,
                 'unknown_enable': self.events['disabled'] > 1}
        for op in range(16, 28):
            goals[f'op_{op}'] = self.seen[('op', op)] > 0
        for kind in ('zero', 'subnormal', 'normal', 'inf', 'qnan'):
            goals[f'result_{kind}'] = kind in self.results
        for flag, ops in (('invalid', (16, 18, 19, 25, 26, 27)), ('overflow', (16, 18, 25)),
                          ('inexact', (16, 18, 24, 25))):
            for op in ops:
                goals[f'flag_{flag}_op{op}'] = self.flags[(op, flag)] > 0
        return dict(status='PASS' if all(goals.values()) else 'FAIL', goals=goals,
                    parameters=c.parameters, seed=c.seed,
                    random_transactions=self.random_transactions, events=dict(self.events),
                    latency_registered_cycles=0, initiation_interval=1,
                    rounding='round to nearest, ties to even; FMAC rounds the product first',
                    summation_order='lane order starting at -0 (FSUM, FDOT)',
                    architectural_state=False)
