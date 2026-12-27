"""Independent exact-rational oracle for the binary32 vector unit.

It reuses the exact-rational binary32 rounding and addition of the FP16/BF16
dot-product oracle and adds the multiplication, the unfused multiply-add,
minNum/maxNum, sign operations, integer conversions and the lane-order
reductions. Every NaN result is the canonical quiet NaN 0x7fc00000.
"""

from fractions import Fraction
from vector_fp32.transaction import OUTPUTS
from fp_dot_product.model import QNAN, INF, add, classify, round32, value

NEG_ZERO = 0x80000000
FLAGS = ('invalid', 'overflow', 'inexact')


def merge(*flags):
    return {k: int(any(f[k] for f in flags)) for k in FLAGS}


def nan_in(*kinds):
    return any(k in ('qnan', 'snan') for k in kinds)


def clean(flags):
    return {k: flags[k] for k in FLAGS}


def fadd(x, y):
    word, f = add(x, y)
    return word, clean(f)


def mul(x, y):
    kx, ky = classify(x, 8, 23), classify(y, 8, 23)
    flags = dict(invalid=int('snan' in (kx, ky)), overflow=0, inexact=0)
    sign = ((x ^ y) >> 31) & 1
    if nan_in(kx, ky):
        return QNAN, flags
    if 'inf' in (kx, ky):
        if 'zero' in (kx, ky):
            return QNAN, flags | dict(invalid=1)
        return (sign << 31) | INF, flags
    word, f = round32(value(x, 8, 23) * value(y, 8, 23), sign)
    return word, clean(f)


def fmac(a, b, c):
    p, pf = mul(a, b)
    s, sf = fadd(p, c)
    return s, merge(pf, sf)


def key(x):
    return (~x & 0xffffffff) if x >> 31 else x | 0x80000000


def minmax(x, y, want_max):
    kx, ky = classify(x, 8, 23), classify(y, 8, 23)
    flags = dict(invalid=int('snan' in (kx, ky)), overflow=0, inexact=0)
    if nan_in(kx) and nan_in(ky):
        return QNAN, flags
    if nan_in(kx):
        return y, flags
    if nan_in(ky):
        return x, flags
    less = key(x) < key(y)
    return (y if less else x) if want_max else (x if less else y), flags


def from_int(v, signed):
    if signed and v >> 31:
        v -= 1 << 32
    word, f = round32(Fraction(v), 0)
    return word, clean(f)


def to_int(x, signed):
    kind = classify(x, 8, 23)
    flags = dict(invalid=0, overflow=0, inexact=0)
    sign = x >> 31
    if kind in ('qnan', 'snan'):
        return 0, flags | dict(invalid=1)
    low, high = (-(1 << 31), (1 << 31) - 1) if signed else (0, (1 << 32) - 1)
    if kind == 'inf':
        return (low if sign else high) & 0xffffffff, flags | dict(overflow=1)
    exact = value(x, 8, 23)
    n = exact.numerator // exact.denominator
    remainder = exact - n
    if remainder > Fraction(1, 2) or (remainder == Fraction(1, 2) and n & 1):
        n += 1
    flags['inexact'] = int(exact != n)
    if n < low or n > high:
        if not signed and n < 0 and n > -1:
            return 0, flags
        return (low if n < low else high) & 0xffffffff, flags | dict(overflow=1, inexact=1)
    return n & 0xffffffff, flags


def lane(op, a, b, c, signed):
    if op == 16:
        return fadd(a, b)
    if op == 17:
        return fadd(a, b ^ 0x80000000)
    if op == 18:
        return mul(a, b)
    if op == 19:
        return fmac(a, b, c)
    if op in (20, 21):
        return minmax(a, b, op == 21)
    nan = classify(a, 8, 23) in ('qnan', 'snan')
    if op == 22:
        return (a if nan else a ^ 0x80000000), dict(invalid=0, overflow=0, inexact=0)
    if op == 23:
        return a & 0x7fffffff, dict(invalid=0, overflow=0, inexact=0)
    if op == 24:
        return from_int(a, signed)
    return to_int(a, signed)


def evaluate(n, op, mask, a, b, c, signed):
    """Return (vector, scalar, invalid, overflow, inexact) as integers."""
    vector = scalar = invalid = overflow = inexact = 0
    if op in (26, 27):
        total, flags = NEG_ZERO, dict(invalid=0, overflow=0, inexact=0)
        for l in range(n):
            if not mask >> l & 1:
                continue
            x, y = a >> 32 * l & 0xffffffff, b >> 32 * l & 0xffffffff
            if op == 26:
                term, tf = x, dict(invalid=0, overflow=0, inexact=0)
            else:
                term, tf = mul(x, y)
            total, sf = fadd(total, term)
            flags = merge(flags, tf, sf)
        return (0, total if mask else NEG_ZERO, mask if flags['invalid'] else 0,
                mask if flags['overflow'] else 0, mask if flags['inexact'] else 0)
    for l in range(n):
        if not mask >> l & 1:
            continue
        x, y, z = (v >> 32 * l & 0xffffffff for v in (a, b, c))
        word, f = lane(op, x, y, z, signed)
        vector |= word << 32 * l
        invalid |= f['invalid'] << l
        overflow |= f['overflow'] << l
        inexact |= f['inexact'] << l
    return vector, scalar, invalid, overflow, inexact


def predict(c, ports):
    from mosaic_uvm.logic import bits
    result = dict.fromkeys(OUTPUTS, 0)

    def response(event):
        return ({name: bits(v, c.widths[name]) for name, v in result.items()}, event)

    if ports['i_enable'] != '1':
        return response(dict(kind='disabled'))
    for name in ('i_opcode', 'i_mask', 'i_operand_a', 'i_operand_b', 'i_operand_c',
                 'i_signed'):
        assert set(ports[name]) <= {'0', '1'}, f'VECTOR_FP32_PROTOCOL: {name}'
    n = c.num_lanes
    op = int(ports['i_opcode'], 2)
    mask = int(ports['i_mask'], 2)
    if not 16 <= op <= 27:
        result['o_illegal_operation'] = 1
        return response(dict(kind='illegal', op=op))
    vector, scalar, invalid, overflow, inexact = evaluate(
        n, op, mask, int(ports['i_operand_a'], 2), int(ports['i_operand_b'], 2),
        int(ports['i_operand_c'], 2), int(ports['i_signed']))
    result.update(o_vector=vector, o_scalar=scalar, o_invalid=invalid, o_overflow=overflow,
                  o_inexact=inexact)
    return response(dict(kind='legal', op=op, active=bin(mask).count('1'),
                         invalid=int(bool(invalid)), overflow=int(bool(overflow)),
                         inexact=int(bool(inexact)),
                         result_class=classify(scalar if op in (26, 27) else
                                               vector & 0xffffffff, 8, 23)))
