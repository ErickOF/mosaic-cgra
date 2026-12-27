"""Operand-class crosses, result classes and every IEEE exception flag."""

from collections import Counter
from itertools import product
from mosaic_uvm.components import CoverageCollector

CLASSES = ('zero', 'subnormal', 'normal', 'inf', 'qnan', 'snan')


class FpCoverage(CoverageCollector):
    def build_phase(self):
        super().build_phase()
        self.events = Counter()
        self.crosses = set()
        self.results = set()
        self.flags = Counter()
        self.ties = 0
        self.random_transactions = 0

    def record(self, obs, event):
        if obs.stage != 'settled':
            return
        self.random_transactions += obs.item.random
        self.events[event['kind']] += 1
        if event['kind'] != 'legal':
            return
        self.crosses.add(event['classes'])
        self.results.add(event['result_class'])
        for flag in ('invalid', 'overflow', 'underflow', 'inexact'):
            self.flags[flag] += event[flag]
        if obs.item.get_name() == 'tie':
            self.ties += 1

    def report(self):
        c = self.config
        goals = {'disabled': self.events['disabled'] > 0,
                 'random': self.random_transactions == c.random_cycles,
                 'ties': self.ties > 0}
        classes = CLASSES if c.mantissa_width > 1 else CLASSES[:-1]  # no sNaN encoding
        for pair in product(classes, repeat=2):
            goals[f'cross_{pair[0]}_{pair[1]}'] = pair in self.crosses
        for kind in ('zero', 'subnormal', 'normal', 'inf', 'qnan'):
            goals[f'result_{kind}'] = kind in self.results
        for flag in ('invalid', 'overflow', 'underflow', 'inexact'):
            goals[f'flag_{flag}'] = self.flags[flag] > 0
        return dict(status='PASS' if all(goals.values()) else 'FAIL', goals=goals,
                    parameters=c.parameters, seed=c.seed,
                    random_transactions=self.random_transactions, events=dict(self.events),
                    flags=dict(self.flags),
                    isolated_operand_checks='PASS' if c.check_internals else 'NOT_RUN',
                    latency_registered_cycles=0, initiation_interval=1,
                    rounding='round to nearest, ties to even', tininess='before rounding',
                    architectural_state=False)
