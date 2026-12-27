"""Independent exact-rational oracle for the FP16/BF16 dot product.

Every term is the exact product rounded once to binary32; the binary32 sum
starts at the accumulator (or -0) and adds the active terms by increasing index,
each step rounded to nearest, ties to even, with gradual underflow and tininess
before rounding. Every NaN result is the canonical quiet NaN 0x7fc00000.
"""

from fractions import Fraction
from fp_dot_product.transaction import OUTPUTS

QNAN, INF = 0x7fc00000, 0x7f800000
FORMATS = {0: (5, 10), 1: (8, 7), 'fp32': (8, 23)}


def known(word):
    return set(word) <= {'0', '1'}


def classify(x, e, f):
    exponent = (x >> f) & ((1 << e) - 1)
    fraction = x & ((1 << f) - 1)
    if exponent == (1 << e) - 1:
        if not fraction:
            return 'inf'
        return 'qnan' if fraction >> (f - 1) else 'snan'
    if exponent == 0:
        return 'zero' if not fraction else 'subnormal'
    return 'normal'


def value(x, e, f):
    bias = (1 << (e - 1)) - 1
    exponent = (x >> f) & ((1 << e) - 1)
    fraction = x & ((1 << f) - 1)
    sign = -1 if x >> (e + f) & 1 else 1
    if exponent == 0:
        return sign * Fraction(fraction, 1 << f) * Fraction(2) ** (1 - bias)
    return sign * Fraction((1 << f) | fraction, 1 << f) * Fraction(2) ** (exponent - bias)


def round32(exact, sign):
    """Round a nonzero-or-signed-zero rational to binary32; return word and flags."""
    flags = dict(invalid=0, overflow=0, underflow=0, inexact=0)
    if exact == 0:
        return sign << 31, flags
    sign = int(exact < 0)
    exact = abs(exact)
    k = exact.numerator.bit_length() - exact.denominator.bit_length()
    if Fraction(2) ** k > exact:
        k -= 1
    if Fraction(2) ** (k + 1) <= exact:
        k += 1
    tiny = k < -126
    ulp = max(k, -126) - 23
    scaled = exact / Fraction(2) ** ulp
    n = scaled.numerator // scaled.denominator
    remainder = scaled - n
    if remainder > Fraction(1, 2) or (remainder == Fraction(1, 2) and n & 1):
        n += 1
    inexact = int(remainder != 0)
    if n >= 1 << 24:
        n >>= 1
        ulp += 1
    if n >= 1 << 23:
        exponent, fraction = ulp + 23 + 127, n - (1 << 23)
    else:
        exponent, fraction = 0, n
    if exponent >= 255:
        return (sign << 31) | INF, flags | dict(overflow=1, inexact=1)
    return ((sign << 31) | (exponent << 23) | fraction,
            flags | dict(underflow=int(tiny and bool(inexact)), inexact=inexact))


def product(a, b, bf16):
    e, f = FORMATS[bf16]
    ka, kb = classify(a, e, f), classify(b, e, f)
    flags = dict(invalid=int('snan' in (ka, kb)), overflow=0, underflow=0, inexact=0)
    sign = ((a ^ b) >> (e + f)) & 1
    if ka in ('qnan', 'snan') or kb in ('qnan', 'snan'):
        return QNAN, flags
    if 'inf' in (ka, kb):
        if 'zero' in (ka, kb):
            return QNAN, flags | dict(invalid=1)
        return (sign << 31) | INF, flags
    word, rounded = round32(value(a, e, f) * value(b, e, f), sign)
    return word, flags | {k: v for k, v in rounded.items() if k != 'invalid'}


def add(x, y):
    flags = dict(invalid=0, overflow=0, underflow=0, inexact=0)
    kx, ky = classify(x, 8, 23), classify(y, 8, 23)
    if kx in ('qnan', 'snan') or ky in ('qnan', 'snan'):
        return QNAN, flags | dict(invalid=int('snan' in (kx, ky)))
    if 'inf' in (kx, ky):
        if kx == ky == 'inf' and (x ^ y) >> 31:
            return QNAN, flags | dict(invalid=1)
        return (x if kx == 'inf' else y), flags
    exact = value(x, 8, 23) + value(y, 8, 23)
    if exact == 0:
        # x + (-x) is +0; equal-signed zeros keep their sign.
        return (x & y) & 0x80000000 if kx == ky == 'zero' else 0, flags
    return round32(exact, 0)


def dot(terms, bf16, mask, accumulate, accumulator):
    total = accumulator if accumulate else 0x80000000
    flags = dict(invalid=0, overflow=0, underflow=0, inexact=0)
    for k, (a, b) in enumerate(terms):
        if not mask >> k & 1:
            continue
        p, pf = product(a, b, bf16)
        total, af = add(total, p)
        flags = {n: flags[n] | pf[n] | af[n] for n in flags}
    return total, flags


def predict(c, ports):
    from mosaic_uvm.logic import bits
    result = dict.fromkeys(OUTPUTS, 0)

    def response(event):
        return ({name: bits(v, c.widths[name]) for name, v in result.items()}, event)

    if ports['i_enable'] != '1':
        return response(dict(kind='disabled'))
    for name in ('i_bf16', 'i_term_mask', 'i_operand_a', 'i_operand_b', 'i_accumulate',
                 'i_accumulator'):
        assert known(ports[name]), f'FP_DOT_PRODUCT_PROTOCOL: {name}'
    n = c.num_terms
    a, b = int(ports['i_operand_a'], 2), int(ports['i_operand_b'], 2)
    terms = [((a >> 16 * k) & 0xffff, (b >> 16 * k) & 0xffff) for k in range(n)]
    bf16, mask = int(ports['i_bf16']), int(ports['i_term_mask'], 2)
    word, flags = dot(terms, bf16, mask, int(ports['i_accumulate']),
                      int(ports['i_accumulator'], 2))
    result.update(o_result=word, o_invalid=flags['invalid'], o_overflow=flags['overflow'],
                  o_underflow=flags['underflow'], o_inexact=flags['inexact'])
    return response(dict(kind='legal', bf16=bf16, active=bin(mask).count('1'),
                         result_class=classify(word, 8, 23), **flags))
