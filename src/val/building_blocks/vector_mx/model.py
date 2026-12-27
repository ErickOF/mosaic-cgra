"""Exact-rational oracle of the microscaling (OCP MX) dot product (vector_mx.sv)."""
from fractions import Fraction
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fp_dot_product.model import QNAN, INF, add, round32  # noqa: E402

# format -> (exponent bits, mantissa bits, bias); format 5 is MXINT8.
FORMATS = {0: (4, 3, 7), 1: (5, 2, 15), 2: (3, 2, 3), 3: (2, 3, 1), 4: (2, 1, 1)}
NAMES = ('mxfp8_e4m3', 'mxfp8_e5m2', 'mxfp6_e3m2', 'mxfp6_e2m3', 'mxfp4_e2m1', 'mxint8')


def decode(word, fmt):
    """Return (kind, value): kind is 'nan', 'inf', 'zero' or 'num'; value is a Fraction."""
    word &= 0xff
    if fmt == 5:
        v = word - 256 if word >> 7 else word
        return ('zero' if v == 0 else 'num'), Fraction(v, 64)
    e_bits, m_bits, bias = FORMATS[fmt]
    sign = -1 if word >> (e_bits + m_bits) & 1 else 1
    e_field = word >> m_bits & ((1 << e_bits) - 1)
    m_field = word & ((1 << m_bits) - 1)
    if fmt == 0 and e_field == 15 and m_field == 7:
        return 'nan', Fraction(0)
    if fmt == 1 and e_field == 31:
        return ('nan' if m_field else 'inf'), Fraction(sign)
    if e_field == 0:
        v = Fraction(m_field, 1 << m_bits) * Fraction(2) ** (1 - bias)
    else:
        v = Fraction((1 << m_bits) | m_field, 1 << m_bits) * Fraction(2) ** (e_field - bias)
    return ('zero' if v == 0 else 'num'), sign * v


def sign_bit(word, fmt):
    word &= 0xff
    if fmt == 5:
        return word >> 7
    e_bits, m_bits, _ = FORMATS[fmt]
    return word >> (e_bits + m_bits) & 1


def product(a, b, fmt, scale_a, scale_b):
    flags = dict(invalid=0, overflow=0, underflow=0, inexact=0)
    ka, va = decode(a, fmt)
    kb, vb = decode(b, fmt)
    sign = sign_bit(a, fmt) ^ sign_bit(b, fmt)
    if 'nan' in (ka, kb) or 255 in (scale_a, scale_b):
        return QNAN, flags
    if 'inf' in (ka, kb):
        if 'zero' in (ka, kb):
            return QNAN, flags | dict(invalid=1)
        return sign << 31 | INF, flags
    exact = va * vb * Fraction(2) ** (scale_a + scale_b - 254)
    word, rounded = round32(exact, sign)
    return word, flags | {k: v for k, v in rounded.items() if k != 'invalid'}


def dot(terms, fmt, scale_a, scale_b, mask, accumulate, accumulator):
    total = accumulator if accumulate else 0x80000000
    flags = dict(invalid=0, overflow=0, underflow=0, inexact=0)
    for k, (a, b) in enumerate(terms):
        if not mask >> k & 1:
            continue
        p, pf = product(a, b, fmt, scale_a, scale_b)
        total, af = add(total, p)
        flags = {n: flags[n] | pf[n] | af[n] for n in flags}
    return total, flags
