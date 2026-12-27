"""Bit-exact integer model of the SFT log, erf, tanh, sigmoid and atan2 function unit.

All internal values use TABLE_FRACTION = 24 fraction bits (tools/generate_sft_math.py).
Functions: 0 LOG, 1 ERF, 2 ATAN2, 3 SIGMOID, 4 TANH. Every step is plain integer
arithmetic with arithmetic (flooring) right shifts so the RTL can be matched bit by bit.
"""
from pathlib import Path
import json

TF = 24
IMAGE = json.loads((Path(__file__).resolve().parents[4] /
                    'src/rtl/building_blocks/generated/sft_math_tables.json').read_text())
T = IMAGE['tables']
LN2, LOG10_2, PI = (T['constants'][k] for k in ('ln2', 'log10_2', 'pi'))
LOG, ERF, ATAN2, SIGMOID, TANH = range(5)
NAMES = ('log', 'erf', 'atan2', 'sigmoid', 'tanh')
ITERATIONS = 22
FLAGS = ('saturated', 'invalid', 'zero', 'overflow')


def signed(value, width):
    value &= (1 << width) - 1
    return value - (1 << width) if value >> (width - 1) else value


def to_tf(raw, fraction):
    """Non-negative raw value with `fraction` bits to TABLE_FRACTION (exact left shift)."""
    return raw << (TF - fraction) if fraction <= TF else raw >> (fraction - TF)


def finish(value, out_width, out_fraction, flags=None, signed_output=True):
    """Round a TF value to the output grid (half up) and saturate."""
    flags = dict(flags or {})
    shifted = (value + (1 << (TF - out_fraction - 1))) >> (TF - out_fraction) \
        if out_fraction < TF else value << (out_fraction - TF)
    low, high = (-(1 << (out_width - 1)), (1 << (out_width - 1)) - 1) if signed_output \
        else (0, (1 << out_width) - 1)
    clipped = min(high, max(low, shifted))
    flags['saturated'] = int(clipped != shifted or flags.get('saturated', 0))
    return clipped & ((1 << out_width) - 1), flags


def table_function(kind, x, in_width, in_fraction, out_width, out_fraction):
    name = ('erf', 'tanh', 'sigmoid')[(ERF, TANH, SIGMOID).index(kind)]
    table, step = T[name], {'erf': 6, 'tanh': 6, 'sigmoid': 5}[name]
    negative = x < 0
    u = to_tf(-x if negative else x, in_fraction)
    index, remainder = u >> (TF - step), u & ((1 << (TF - step)) - 1)
    if index >= len(table) - 1:
        positive = 1 << TF
    else:
        positive = table[index] + (((table[index + 1] - table[index]) * remainder) >> (TF - step))
    if kind == SIGMOID:
        value = (1 << TF) - positive if negative else positive
    else:
        value = -positive if negative else positive
    return finish(value, out_width, out_fraction)


def log_function(x, base, in_width, in_fraction, out_width, out_fraction, signed_input):
    """base 0: natural, 1: log2, 2: log10. x is the raw (signed or unsigned) input."""
    flags = dict(invalid=0, zero=0)
    value = signed(x, in_width) if signed_input else x
    if value < 0:
        flags['invalid'] = 1
        return 0, {**flags, 'saturated': 0}
    if value == 0:
        flags['zero'] = 1
        return finish(-(1 << 62), out_width, out_fraction, flags)
    p = value.bit_length() - 1
    f32 = (value << (31 - p)) & 0x7fffffff
    index, remainder = f32 >> 25, f32 & ((1 << 25) - 1)
    table = T['log2']
    mantissa = table[index] + (((table[index + 1] - table[index]) * remainder) >> 25)
    log2 = ((p - in_fraction) << TF) + mantissa
    scale = {0: LN2, 1: 1 << TF, 2: LOG10_2}[base]
    return finish((log2 * scale) >> TF, out_width, out_fraction, flags)


def atan2_function(y, x, in_width, out_width, out_fraction):
    flags = dict(invalid=0, zero=0)
    y, x = signed(y, in_width), signed(x, in_width)
    if x == 0 and y == 0:
        flags['zero'] = 1
        return 0, {**flags, 'saturated': 0}
    magnitude = max(abs(x), abs(y))
    shift = 27 - (magnitude.bit_length() - 1)
    xs, ys = x << shift if shift >= 0 else x >> -shift, y << shift if shift >= 0 else y >> -shift
    offset = 0
    if xs < 0:
        offset = PI if ys >= 0 else -PI
        xs, ys = -xs, -ys
    z = 0
    for i in range(ITERATIONS):
        dx, dy = ys >> i, xs >> i
        if ys >= 0:
            xs, ys, z = xs + dx, ys - dy, z + T['atan'][i]
        else:
            xs, ys, z = xs - dx, ys + dy, z - T['atan'][i]
    return finish(z + offset, out_width, out_fraction, flags)


def evaluate(kind, a, b, in_width, in_fraction, out_width, out_fraction,
             base=0, signed_input=1):
    if kind == LOG:
        return log_function(a, base, in_width, in_fraction, out_width, out_fraction,
                            signed_input)
    if kind == ATAN2:
        return atan2_function(a, b, in_width, out_width, out_fraction)
    return table_function(kind, signed(a, in_width), in_width, in_fraction, out_width,
                          out_fraction)
