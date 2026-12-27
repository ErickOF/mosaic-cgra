"""Bit-exact integer model of the SFT softmax unit (sft_softmax_unit.sv).

Uses the certified tables of tools/generate_sft_math.py (exp2neg table, log2 e constant).
"""
from pathlib import Path
import json

TF = 24
IMAGE = json.loads((Path(__file__).resolve().parents[4] /
                    'src/rtl/building_blocks/generated/sft_math_tables.json').read_text())
EXP2NEG = IMAGE['tables']['exp2neg']
LOG2E = IMAGE['tables']['constants']['log2e']
SUM_WIDTH = 40
EXPSUB, EXPSUM, NORM, CLEAR = range(4)


def signed(value, width):
    value &= (1 << width) - 1
    return value - (1 << width) if value >> (width - 1) else value


def exp_value(a, b, in_width, in_fraction):
    """exp(a - b) with TF fraction bits and whether a positive difference was clamped."""
    d = signed(a, in_width) - signed(b, in_width)
    clamped = d > 0
    t = 0 if clamped else -d
    u = t << (TF - in_fraction)
    if u >= 1 << 29:
        return 0, clamped
    z = (u * LOG2E) >> TF
    k, f = z >> TF, z & ((1 << TF) - 1)
    index, rem = f >> 18, f & ((1 << 18) - 1)
    low, high = EXP2NEG[index], EXP2NEG[index + 1]
    value = low + (((high - low) * rem) >> 18)
    return (0 if k >= 25 else value >> k), clamped


class Softmax:
    def __init__(self, in_width=16, in_fraction=8, out_width=16, out_fraction=12):
        self.iw, self.if_, self.ow, self.of = in_width, in_fraction, out_width, out_fraction
        self.sum = 0

    def request(self, mode, a, b):
        """Return (output word, flags dict) and update the running sum."""
        flags = dict(saturated=0, invalid=0, zero=0)
        if mode == CLEAR:
            self.sum = 0
            return 0, flags
        e, clamped = exp_value(a, b, self.iw, self.if_)
        rounded = 0
        if mode == NORM:
            if self.sum == 0:
                flags['invalid'] = 1
            else:
                rounded = ((e << (self.of + 1)) + self.sum) // (self.sum << 1)
        else:
            rounded = ((e + (1 << (TF - self.of - 1))) >> (TF - self.of)) if self.of < TF \
                else e << (self.of - TF)
            if mode == EXPSUM:
                self.sum = (self.sum + e) & ((1 << SUM_WIDTH) - 1)
        high = (1 << (self.ow - 1)) - 1
        clipped = min(high, rounded)
        flags['saturated'] = int(clamped or clipped != rounded)
        flags['zero'] = int(e == 0 and not flags['invalid'])
        return clipped & ((1 << self.ow) - 1), flags
