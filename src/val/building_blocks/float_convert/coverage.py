"""Source classes, result classes, rounding modes and every flag."""

from collections import Counter
from fractions import Fraction
from mosaic_uvm.components import CoverageCollector


class ConvertCoverage(CoverageCollector):
    def build_phase(self):
        super().build_phase()
        self.events = Counter()
        self.hits = set()
        self.random_transactions = 0

    def record(self, obs, event):
        if obs.stage != 'settled':
            return
        self.random_transactions += obs.item.random
        self.events[event['kind']] += 1
        if event['kind'] != 'legal':
            return
        self.hits.add(f"source_{event['source_class']}")
        self.hits.add(f"result_{event['result_class']}")
        for flag in ('inexact', 'fixed_inexact', 'saturated'):
            if event[flag]:
                self.hits.add(flag)
        for knob in ('round', 'saturate', 'signed'):
            self.hits.add(f'{knob}_{event[knob]}')

    def report(self):
        c = self.config
        goals = {'disabled': self.events['disabled'] > 0, 'unknown': self.events['unknown'] > 0,
                 'random': self.random_transactions == c.random_cycles}
        names = [f'source_{k}' for k in ('zero', 'subnormal', 'normal', 'inf', 'nan')]
        names += [f'result_{k}' for k in ('zero', 'normal')]
        # Overflow is reachable only when the fixed range exceeds the float range.
        bias = (1 << (c.exp_width - 1)) - 1
        largest = Fraction(1 << (c.fixed_width - 1), 1 << c.fraction_width)
        if largest >= Fraction(2) ** (bias + 1) - Fraction(2) ** (bias - c.mantissa_width - 1):
            names.append('result_overflow')
        names += ['fixed_inexact', 'saturated']
        # Fixed to float loses bits only past the mantissa or below the subnormal grid.
        bias = (1 << (c.exp_width - 1)) - 1
        if c.fixed_width > c.mantissa_width + 2 or 1 - bias + c.fraction_width > c.mantissa_width:
            names.append('inexact')
        names += [f'{knob}_{v}' for knob in ('round', 'saturate', 'signed') for v in (0, 1)]
        goals |= {name: name in self.hits for name in names}
        return dict(status='PASS' if all(goals.values()) else 'FAIL', goals=goals,
                    parameters=c.parameters, seed=c.seed,
                    random_transactions=self.random_transactions, events=dict(self.events),
                    latency_registered_cycles=0, initiation_interval=1,
                    rounding='nearest even (i_round) or toward zero',
                    architectural_state=False)
