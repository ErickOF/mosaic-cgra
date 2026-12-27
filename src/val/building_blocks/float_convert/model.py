"""Exact rational oracle for float_convert (spec 7.8.1 FP16/BF16 conversion)."""
from fractions import Fraction
from math import floor

FORMATS = {'fp16': (5, 10), 'bf16': (8, 7)}


def _round(value, nearest):
    """Round a non-negative Fraction to an integer: nearest-even or toward zero."""
    whole = floor(value)
    rest = value - whole
    if nearest and (rest > Fraction(1, 2) or rest == Fraction(1, 2) and whole % 2):
        whole += 1
    return whole, rest != 0


def to_float(fixed, *, exp_width, mantissa_width, fixed_width, fraction_width,
             signed=True, nearest=True, saturate=False):
    """Return (bits, inexact, overflow) of the fixed-point pattern as a float."""
    e_w, m_w = exp_width, mantissa_width
    bias, top = (1 << (e_w - 1)) - 1, (1 << e_w) - 1
    fixed &= (1 << fixed_width) - 1
    if signed and fixed >> (fixed_width - 1):
        fixed -= 1 << fixed_width
    value = Fraction(fixed, 1 << fraction_width)
    sign = int(value < 0)
    magnitude = abs(value)
    if magnitude == 0:
        return 0, False, False
    exponent = magnitude.numerator.bit_length() - magnitude.denominator.bit_length()
    if Fraction(2) ** exponent > magnitude:
        exponent -= 1
    exponent = max(exponent, 1 - bias)
    q, inexact = _round(magnitude / Fraction(2) ** (exponent - m_w), nearest)
    if q == 1 << (m_w + 1):
        q >>= 1
        exponent += 1
    field = exponent + bias if q >> m_w else 0
    if field >= top:
        bits = (top - 1) << m_w | ((1 << m_w) - 1) if saturate else top << m_w
        return sign << (e_w + m_w) | bits, True, True
    return sign << (e_w + m_w) | field << m_w | q & ((1 << m_w) - 1), inexact, False


def to_fixed(bits, *, exp_width, mantissa_width, fixed_width, fraction_width, nearest=True):
    """Return (fixed pattern, inexact, saturated, nan) of the float pattern."""
    e_w, m_w = exp_width, mantissa_width
    bias, top = (1 << (e_w - 1)) - 1, (1 << e_w) - 1
    sign = bits >> (e_w + m_w) & 1
    field = bits >> m_w & top
    fraction = bits & ((1 << m_w) - 1)
    low, high = -(1 << (fixed_width - 1)), (1 << (fixed_width - 1)) - 1
    mask = (1 << fixed_width) - 1
    if field == top and fraction:
        return 0, False, False, True
    if field == top:
        return (low if sign else high) & mask, True, True, False
    significand = fraction if field == 0 else fraction | 1 << m_w
    exponent = (1 - bias if field == 0 else field - bias) - m_w
    q, inexact = _round(significand * Fraction(2) ** (exponent + fraction_width), nearest)
    value = -q if sign else q
    if not low <= value <= high:
        return (low if sign else high) & mask, True, True, False
    return value & mask, inexact, False, False
