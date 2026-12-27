"""Opcode, feature, flag, saturation and bit-field coverage goals."""

from collections import Counter
from mosaic_uvm.components import CoverageCollector
from scalar_extension.model import COUNT, COMPARISON, Opcode, SATURABLE, field, legality
from scalar_extension.sequences import exhaustive_count


class ExtensionCoverage(CoverageCollector):
    def build_phase(self):
        super().build_phase()
        self.events = Counter()
        self.legal = set()
        self.predicates = set()
        self.saturation = set()
        self.fields = set()
        self.flags = set()
        self.random_transactions = 0
        self.exhaustive = 0

    def record(self, obs, event):
        if obs.stage != 'settled':
            return
        self.random_transactions += obs.item.random
        self.exhaustive += obs.item.exhaustive
        self.events[event['kind']] += 1
        if event['kind'] == 'illegal':
            self.events[event['cause']] += 1
        if event['kind'] != 'legal':
            return
        op = event['opcode']
        self.legal.add((op, event['signed']))
        if op in COMPARISON:
            self.predicates.add((op, event['o_predicate']))
        if event['o_saturated']:
            self.saturation.add((op, event['signed'], 'low' if event['raw'] < event['low']
                                 else 'high'))
        for flag in ('o_carry', 'o_borrow', 'o_overflow'):
            if event[flag]:
                self.flags.add((op, flag))
        if op in (Opcode.BIT_EXTRACT, Opcode.BIT_INSERT):
            position, length = field(self.config, event['c'])
            requested = (event['c'] >> self.config.position_bits) % (
                1 << self.config.length_bits)
            kind = 'empty' if length == 0 else 'clipped' if length < requested else 'whole'
            self.fields.add((op, kind))

    def report(self):
        c = self.config
        goals = {'disabled': self.events['disabled'] > 0, 'illegal': self.events['illegal'] > 0,
                 'reserved': self.events['reserved'] > 0,
                 'random': self.random_transactions == c.random_cycles,
                 'exhaustive': self.exhaustive == exhaustive_count(c)}
        for op in range(COUNT):
            if legality(c, op) is None:
                for signed in range(2):
                    goals[f'opcode_{op}_signed_{signed}'] = (op, signed) in self.legal or (
                        signed and op in (Opcode.CLZ, Opcode.POPCOUNT, Opcode.BIT_INSERT,
                                          Opcode.SHIFT_ADD))
                if op in COMPARISON:
                    for value in range(2):
                        goals[f'predicate_{op}_{value}'] = (op, value) in self.predicates
            else:
                goals[f'opcode_{op}_rejected'] = self.events[legality(c, op)] > 0
        if c.saturation:
            for op in SATURABLE:
                if legality(c, op) is None and c.width > 1:
                    goals[f'saturation_{op}'] = any(s[0] == op for s in self.saturation)
        else:
            goals['saturation_rejected'] = self.events['unsupported_saturation'] > 0
        if c.bitmanip and c.field_fits:
            for op in (Opcode.BIT_EXTRACT, Opcode.BIT_INSERT):
                for kind in ('empty', 'clipped', 'whole'):
                    goals[f'field_{op}_{kind}'] = (op, kind) in self.fields
        if legality(c, Opcode.NEG) is None:
            goals['neg_borrow'] = (Opcode.NEG, 'o_borrow') in self.flags
        if c.fused:
            goals['add_carry'] = (Opcode.ADD_LT, 'o_carry') in self.flags
            goals['shift_add_carry'] = (Opcode.SHIFT_ADD, 'o_carry') in self.flags
        return dict(status='PASS' if all(goals.values()) else 'FAIL', goals=goals,
                    parameters=c.parameters, seed=c.seed,
                    random_transactions=self.random_transactions, events=dict(self.events),
                    saturation=sorted(map(str, self.saturation)),
                    fields=sorted(map(str, self.fields)), exhaustive_vectors=self.exhaustive,
                    expected_exhaustive_vectors=exhaustive_count(c),
                    isolated_operand_checks='PASS' if c.check_internals else 'NOT_RUN',
                    latency_registered_cycles=0, initiation_interval=1,
                    architectural_state=False)
