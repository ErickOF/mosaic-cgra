"""Independent exact-rational oracle for IEEE 754 binary multiplication.

The exact product is formed with Python fractions and rounded once to the
target format (round to nearest, ties to even) with gradual underflow. Tininess
is detected before rounding. NaN results are the canonical quiet NaN.
"""

from fractions import Fraction
from mosaic_uvm.logic import bits
from fp_multiplier.transaction import OUTPUTS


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
    if exponent == 0:
        return Fraction(fraction, 1 << f) * Fraction(2) ** (1 - bias)
    return Fraction((1 << f) | fraction, 1 << f) * Fraction(2) ** (exponent - bias)


def multiply(a, b, e, f):
    """Return the result word and its invalid/overflow/underflow/inexact flags."""
    emax = (1 << e) - 1
    bias = (1 << (e - 1)) - 1
    qnan = (emax << f) | (1 << (f - 1))
    infinity = emax << f
    sign = ((a ^ b) >> (e + f)) & 1
    ka, kb = classify(a, e, f), classify(b, e, f)
    flags = dict(invalid=0, overflow=0, underflow=0, inexact=0)
    if 'snan' in (ka, kb):
        flags['invalid'] = 1
    if {ka, kb} == {'inf', 'zero'}:
        return qnan, flags | dict(invalid=1)
    if ka in ('qnan', 'snan') or kb in ('qnan', 'snan'):
        return qnan, flags
    if 'inf' in (ka, kb):
        return (sign << (e + f)) | infinity, flags
    if 'zero' in (ka, kb):
        return sign << (e + f), flags
    exact = value(a, e, f) * value(b, e, f)
    k = exact.numerator.bit_length() - exact.denominator.bit_length()
    if Fraction(2) ** k > exact:
        k -= 1
    tiny = k < 1 - bias
    ulp = max(k, 1 - bias) - f
    scaled = exact / Fraction(2) ** ulp
    n = scaled.numerator // scaled.denominator
    remainder = scaled - n
    if remainder > Fraction(1, 2) or (remainder == Fraction(1, 2) and n & 1):
        n += 1
    inexact = int(remainder != 0)
    if n >= 1 << (f + 1):
        n >>= 1
        ulp += 1
    if n >= 1 << f:
        exponent, fraction = ulp + f + bias, n - (1 << f)
    else:
        exponent, fraction = 0, n
    if exponent >= emax:
        return (sign << (e + f)) | infinity, flags | dict(overflow=1, inexact=1)
    word = (sign << (e + f)) | (exponent << f) | fraction
    return word, flags | dict(underflow=int(tiny and bool(inexact)), inexact=inexact)


def predict(c, ports):
    result = dict.fromkeys(OUTPUTS, 0)

    def response(event):
        return ({name: bits(v, c.widths[name]) for name, v in result.items()}, event)

    if ports['i_enable'] != '1':
        return response(dict(kind='disabled'))
    for name in ('i_operand_a', 'i_operand_b'):
        assert known(ports[name]), f'FP_MULTIPLIER_PROTOCOL: {name}'
    e, f = c.exp_width, c.mantissa_width
    a, b = int(ports['i_operand_a'], 2), int(ports['i_operand_b'], 2)
    word, flags = multiply(a, b, e, f)
    result.update(o_result=word, o_invalid=flags['invalid'], o_overflow=flags['overflow'],
                  o_underflow=flags['underflow'], o_inexact=flags['inexact'],
                  o_zero=int(word & ((1 << (e + f)) - 1) == 0), o_negative=word >> (e + f),
                  o_nan=int(classify(word, e, f) in ('qnan', 'snan')))
    return response(dict(kind='legal', classes=(classify(a, e, f), classify(b, e, f)),
                         result_class=classify(word, e, f), **flags))
