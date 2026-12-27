"""Architectural integer/floating-point oracle and context codec, independent of RTL values."""
from collections import deque
from fractions import Fraction
from bct.layout import FIELDS


def signed(value, width):
    return value - (1 << width) if value & (1 << (width - 1)) else value


def dimensions(p):
    ni = p['DATA_INPUT_PORTS']
    ac = max(1, p['ACCUMULATOR_COUNT'])
    return p | dict(D=p['DATA_WIDTH'], NI=ni, NO=p['DATA_OUTPUT_PORTS'], AC=ac,
        CI=max(1, (p['CONTEXT_DEPTH'] - 1).bit_length()),
        RA=max(1, (p['RF_DEPTH'] - 1).bit_length()),
        PA=max(1, (p['PREDICATE_DEPTH'] - 1).bit_length()),
        AA=max(1, (ac - 1).bit_length()),
        DW=max(1, p['RDU_TOTAL_DELAY_ENTRIES'].bit_length()),
        FW=3 if p.get('SUPPORTED_FORMATS', 1) != 1 else 0,
        BRW=1 if p.get('REGISTER_BYPASS', 0) == 2 else 0,
        SW=(ni + 2 + p['IMMEDIATE_COUNT'] + 2 + ac + 2).bit_length())


def layout(p):
    offset = 0
    result = {}
    for name, expression in FIELDS:
        width = eval(expression, {'__builtins__': {}}, dimensions(p))
        result[name] = offset, width
        offset += width
    return result


def pack(p, context):
    result = 0
    for name, (offset, width) in layout(p).items():
        value = context.get(name, 0)
        if not 0 <= value < 1 << width:
            raise ValueError(f'{name} does not fit {width} bits: {value}')
        result |= value << offset
    return result


def unpack(p, image):
    return {n: (image >> offset) % (1 << width) for n, (offset, width) in layout(p).items()}


def sources(p):
    rf = p['DATA_INPUT_PORTS']
    immediate = rf + 2
    zero = immediate + p['IMMEDIATE_COUNT']
    acc = zero + 2
    bypass = acc + max(1, p['ACCUMULATOR_COUNT'])
    return dict(rf=rf, immediate=immediate, zero=zero, one=zero + 1,
                accumulator=acc, bypass=bypass, previous=bypass + 1, predicate=bypass + 2)


EXTENSION_SATURABLE = (0, 1, 9, 10)


def extension_legal(p, op):
    """Opcode availability of the optional scalar extension FU (fu 3)."""
    profile = p.get('EXTENSION_PROFILE', 0)
    return bool(profile) and (op in (0, 1) or (op in (2, 3, 4, 5) and profile & 1) or
                              (6 <= op <= 11 and profile & 2))


def extension_operands(op):
    """Operand positions read by an extension opcode: (A, B, C)."""
    return True, 5 <= op <= 11, 4 <= op <= 10


def operand_use(c):
    """Operand positions (A, B, C) that an issued context reads."""
    fu, op = c.get('fu', 0), c.get('opcode', 0)
    if fu == 3:
        return extension_operands(op)
    if fu:
        return True, True, fu == 2
    select = c.get('select_condition', 0)
    return op != 17 and (op != 15 or select), op not in (5, 16) and (op != 15 or not select), False


def extension(p, c, a, b, cv):
    """Extension FU result and flags, from the integer definitions in the BCT README."""
    width = p['DATA_WIDTH']
    mask = (1 << width) - 1
    op, sat = c.get('opcode', 0), c.get('saturate', 0)
    is_signed = bool(c.get('signed_a', 0)) and op not in (2, 3, 5, 8)
    low, high = (-(1 << (width - 1)), (1 << (width - 1)) - 1) if is_signed else (0, mask)
    sa, sb, sc = ((signed(v, width) if is_signed else v) for v in (a, b, cv))
    comparison = carry = borrow = overflow = saturated = 0
    position_bits = max(1, (width - 1).bit_length())
    position = cv % (1 << position_bits)
    length = (cv >> position_bits) % (1 << width.bit_length())
    length = 0 if position >= width else min(length, width - position)
    if op == 0:
        value = abs(sa)
        overflow = int(is_signed and value > high)
    elif op == 1:
        value = -sa
        borrow = int(a != 0)
        overflow = int(is_signed and value > high)
    elif op == 2: value = width - a.bit_length()
    elif op == 3: value = bin(a).count('1')
    elif op == 4:
        value = (a >> position) % (1 << length)
        if is_signed and length and value >> (length - 1) & 1:
            value -= 1 << length
    elif op == 5:
        placed = ((1 << length) - 1) << position
        value = (a & ~placed) | ((b % (1 << length)) << position)
    elif op == 6:
        value = min(max(sa, sb), sc)
        comparison = int(value != sa)
    elif op == 7:
        comparison = int(sa < sb)
        value = sc if comparison else sa
    elif op == 8:
        value = (0 if b >= width else (a << b) & mask) + cv
        carry = int(value > mask)
    elif op in (9, 10):
        value = sa + sb
        carry = int(a + b > mask)
        overflow = int(is_signed and not low <= value <= high)
    elif op == 11:
        amount = min(b, width + 1)
        value = sa if amount == 0 else (sa + (1 << (amount - 1))) >> amount
    else:
        raise ValueError('Illegal extension opcode')
    if sat and op in EXTENSION_SATURABLE:
        clipped = min(high, max(low, value))
        saturated = int(clipped != value)
        value = clipped
    if op in (9, 10):
        final = signed(value & mask, width) if is_signed else value & mask
        comparison = int(final < sc if op == 9 else final != sc)
    result = value & mask
    return result, [comparison, int(result == 0), int(bool(result >> (width - 1) & 1)),
                    carry, borrow, overflow, saturated]


NATIVE, INT8, INT16, INT32, INT4X, FP16, BF16 = range(7)
FORMAT_NAMES = ('native', 'int8', 'int16', 'int32', 'int4x', 'fp16', 'bf16')
SUBWORD_BITS = {INT8: 8, INT16: 16, INT32: 32}
FLOAT_GEOMETRY = {FP16: (5, 10), BF16: (8, 7)}


def format_legal(p, c):
    """Datatype legality of a context: tile support and FU implementation."""
    fmt, fu = c.get('format', 0), c.get('fu', 0)
    if fmt > BF16 or not p.get('SUPPORTED_FORMATS', 1) >> fmt & 1:
        return False
    if fmt in SUBWORD_BITS:
        return fu in (0, 3) or SUBWORD_BITS[fmt] <= p['MULTIPLY_OPERAND_WIDTH']
    if fmt == INT4X:
        return fu in (1, 2) and c.get('signed_a', 0) == c.get('signed_b', 0)
    if fmt in FLOAT_GEOMETRY:
        return fu == 1 and not c.get('signed_a', 0) and not c.get('signed_b', 0)
    return True


def format_cases(p):
    """Representative contexts for every supported format and FU that implements it."""
    sat = p['SUPPORT_SATURATION']
    alu = [(0, 0, 0), (0, 1, sat), (1, 0, sat), (8, 1, 0), (11, 1, 0), (12, 0, 0)]
    alu += [(18, 1, 0)] if p['SUPPORT_MINMAX'] else []
    extension = [(op, sa, st) for op, sa, st in ((0, 1, sat), (2, 0, 0), (4, 1, 0), (9, 1, sat),
                                                  (11, 1, 0)) if extension_legal(p, op)]
    cases = []
    for fmt in range(1, 7):
        if not p.get('SUPPORTED_FORMATS', 1) >> fmt & 1:
            continue
        if fmt in FLOAT_GEOMETRY:
            candidates = [dict(fu=1, flag_select=n) for n in range(7)]
        else:
            candidates = [dict(fu=0, opcode=op, signed_a=sa, saturate=st) for op, sa, st in alu]
            candidates += [dict(fu=3, opcode=op, signed_a=sa, saturate=st)
                           for op, sa, st in extension]
            if fmt in SUBWORD_BITS and SUBWORD_BITS[fmt] >= p['DATA_WIDTH']:
                candidates = candidates[:2]  # INTk with k == D is the native datapath
            candidates += [dict(fu=1, signed_a=sa, signed_b=sb)
                           for sa, sb in ((0, 0), (1, 1), (1, 0))]
            candidates += [dict(fu=2, signed_a=sa, signed_b=sb, saturate=st)
                           for sa, sb, st in ((0, 0, 0), (1, 1, sat), (0, 0, sat), (1, 0, 0))]
        for c in candidates:
            c = dict(format=fmt) | c
            if c['fu'] <= p['FU_PROFILE'] or (c['fu'] == 3 and p['EXTENSION_PROFILE']):
                if format_legal(p, c) and c not in cases:
                    cases.append(c)
    return cases


format_cases_for = format_cases


def extend(value, bits, is_signed, width):
    """Low `bits` of value, sign- or zero-extended to `width` bits."""
    value %= 1 << bits
    return (signed(value, bits) if is_signed else value) % (1 << width)


def float_multiply(a, b, e, f):
    """IEEE binary multiply with RNE, gradual underflow and tininess before rounding.

    Returns the word and flags [nan, zero, negative, inexact, underflow, overflow, invalid].
    """
    emax, bias = (1 << e) - 1, (1 << (e - 1)) - 1
    qnan, infinity, top = (emax << f) | (1 << (f - 1)), emax << f, 1 << (e + f)
    sign = ((a ^ b) >> (e + f)) & 1

    def kind(x):
        exponent, fraction = (x >> f) & emax, x & ((1 << f) - 1)
        if exponent == emax:
            return 'inf' if not fraction else 'qnan' if fraction >> (f - 1) else 'snan'
        return 'zero' if not exponent and not fraction else 'finite'

    def value(x):
        exponent, fraction = (x >> f) & emax, x & ((1 << f) - 1)
        if not exponent:
            return Fraction(fraction, 1 << f) * Fraction(2) ** (1 - bias)
        return Fraction((1 << f) | fraction, 1 << f) * Fraction(2) ** (exponent - bias)

    ka, kb = kind(a), kind(b)
    invalid = int('snan' in (ka, kb) or {ka, kb} == {'inf', 'zero'})
    inexact = underflow = overflow = 0
    if {ka, kb} & {'qnan', 'snan'} or {ka, kb} == {'inf', 'zero'}:
        word = qnan
    elif 'inf' in (ka, kb):
        word = (sign * top) | infinity
    elif 'zero' in (ka, kb):
        word = sign * top
    else:
        exact = value(a) * value(b)
        k = exact.numerator.bit_length() - exact.denominator.bit_length()
        k -= Fraction(2) ** k > exact
        ulp = max(k, 1 - bias) - f
        scaled = exact / Fraction(2) ** ulp
        n = scaled.numerator // scaled.denominator
        rest = scaled - n
        n += rest > Fraction(1, 2) or (rest == Fraction(1, 2) and n & 1)
        inexact = int(rest != 0)
        if n >> (f + 1):
            n, ulp = n >> 1, ulp + 1
        exponent = ulp + f + bias if n >> f else 0
        if exponent >= emax:
            word, overflow, inexact = (sign * top) | infinity, 1, 1
        else:
            word = (sign * top) | (exponent << f) | (n % (1 << f))
            underflow = int(k < 1 - bias and bool(inexact))
    nan = int((word >> f) & emax == emax and word % (1 << f) != 0)
    return word, [nan, int(word % top == 0), word >> (e + f), inexact, underflow, overflow,
                  invalid]


def packed_dot(p, c, a, b, acc):
    """Packed INT4 dot product, with optional accumulation (dot_product semantics)."""
    width = p['DATA_WIDTH']
    mask = (1 << width) - 1
    is_signed = bool(c.get('signed_a', 0))
    lane = (lambda v, i: signed(v >> (4 * i) & 15, 4) if is_signed else v >> (4 * i) & 15)
    dot = sum(lane(a, i) * lane(b, i) for i in range(width // 4))
    carry = overflow = saturated = 0
    value = dot
    if c.get('fu', 0) == 2:
        value = dot + (signed(acc, width) if is_signed else acc)
        carry = int(not is_signed and value > mask)
        overflow = int(is_signed and not -(1 << (width - 1)) <= value < 1 << (width - 1))
        if c.get('saturate', 0) and (carry or overflow):
            value = mask if carry else (1 << (width - 1)) - 1 if value > 0 else -(1 << (width - 1))
            saturated = 1
    result = value & mask
    if c.get('fu', 0) == 1:
        return result, [0, int(result == 0), result >> (width - 1), 0, 0, 0, 0]
    return result, [0, int(result == 0), int(is_signed and result >> (width - 1)), carry, 0,
                    overflow, saturated]


def arithmetic(p, c, a, b, acc=0, predicate=1):
    """Return result and compare/zero/negative/carry/borrow/overflow/saturation flags."""
    fmt, fu, width = c.get('format', 0), c.get('fu', 0), p['DATA_WIDTH']
    if fmt in SUBWORD_BITS:
        bits = SUBWORD_BITS[fmt]
        native = dict(c, format=0)
        if fu in (0, 3) and bits < width:
            # Exact k-bit execution, then canonicalization by signed_a.
            small = p | dict(DATA_WIDTH=bits)
            low = (1 << bits) - 1
            value, flags = arithmetic(small, native, a & low, b & low, acc & low, predicate)
            return extend(value, bits, c.get('signed_a', 0), width), flags
        if fu in (1, 2):
            a = extend(a, bits, c.get('signed_a', 0), width)
            b = extend(b, bits, c.get('signed_b', 0), width)
        return arithmetic(p, native, a, b, acc, predicate)
    if fmt == INT4X:
        return packed_dot(p, c, a, b, acc)
    if fmt in FLOAT_GEOMETRY:
        e, f = FLOAT_GEOMETRY[fmt]
        return float_multiply(a % (1 << 16), b % (1 << 16), e, f)
    if fu == 3:
        return extension(p, c, a, b, acc)
    width = p['DATA_WIDTH']
    mask = (1 << width) - 1
    sa, sb, sat = c.get('signed_a', 0), c.get('signed_b', 0), c.get('saturate', 0)
    fu, op = c.get('fu', 0), c.get('opcode', 0)
    carry = borrow = overflow = saturated = comparison = 0
    if fu:
        narrow = p['MULTIPLY_OPERAND_WIDTH']
        left = signed(a % (1 << narrow), narrow) if sa else a % (1 << narrow)
        right = signed(b % (1 << narrow), narrow) if sb else b % (1 << narrow)
        product = left * right
        value = product
        if fu == 2:
            accumulator = signed(acc, width) if sa or sb else acc
            value += accumulator
            carry = int((product & mask) + acc > mask)
            overflow = int(bool(sa or sb) and not -(1 << (width - 1)) <= value < 1 << (width - 1))
    else:
        left, right = (signed(a, width), signed(b, width)) if sa else (a, b)
        if op == 0:
            value = left + right
            carry = int(a + b > mask)
        elif op == 1:
            value = left - right
            borrow = int(a < b)
        elif op == 2: value = a & b
        elif op == 3: value = a | b
        elif op == 4: value = a ^ b
        elif op == 5: value = mask ^ a
        elif op == 6: value = 0 if b >= width else a * 2 ** b
        elif op == 7: value = 0 if b >= width else a // 2 ** b
        elif op == 8: value = -int(bool(a & (1 << (width - 1)))) if b >= width else signed(a, width) // 2 ** b
        elif 9 <= op <= 14:
            comparison = int((left == right, left != right, left < right,
                              left <= right, left > right, left >= right)[op - 9])
            value = comparison
        elif op == 15: value = a if c.get('select_condition', 0) else b
        elif op == 16: value = a
        elif op == 17: value = b
        elif op == 18: value = min(left, right)
        elif op == 19: value = max(left, right)
        else: raise ValueError('Illegal ALU opcode')
        if op < 2:
            overflow = int(bool(sa) and not -(1 << (width - 1)) <= value < 1 << (width - 1))
    if sat:
        is_signed = bool(sa or sb) if fu else bool(sa)
        low, high = (-(1 << (width - 1)), (1 << (width - 1)) - 1) if is_signed else (0, mask)
        clipped = min(high, max(low, value))
        saturated = int(clipped != value)
        value = clipped
    result = value & mask
    negative = int(bool(result & (1 << (width - 1))))
    # Scalar ALU negative is raw sign; multiplier/MAC signed result behavior is
    # checked through the data and selected architectural comparison flag.
    flags = [comparison, int(result == 0), negative, carry, borrow, overflow, saturated]
    return result, flags


class Architecture:
    """Accepted operand queues and ordered operation/commit/output ownership."""
    def __init__(self, p):
        self.p = p
        self.reset()

    def reset(self):
        self.inputs = [deque() for _ in range(self.p['DATA_INPUT_PORTS'])]
        self.predicates = deque()
        self.operations = deque()
        self.outputs = [deque() for _ in range(self.p['DATA_OUTPUT_PORTS'])]
        self.predicate_outputs = deque()
        self.rf = {}
        self.pred = {}
        self.acc = {}
        self.bypass = self.previous = None
        self.context = None

    def activate(self, context):
        for mask_name, storage in (('invalidate_rf', self.rf), ('invalidate_predicate', self.pred),
                                   ('invalidate_accumulator', self.acc)):
            for address in list(storage):
                if context[mask_name] >> address & 1:
                    del storage[address]
        if context['invalidate_bypass']:
            self.bypass = None
        if context['invalidate_bypass']:
            self.previous = None
        for address in range(max(1, self.p['ACCUMULATOR_COUNT'])):
            if context['clear_accumulator'] >> address & 1:
                self.acc[address] = 0
        self.context = context

    def source(self, index, c):
        s = sources(self.p)
        if index < self.p['DATA_INPUT_PORTS']:
            assert self.inputs[index], f'Issue without accepted input {index}'
            return self.inputs[index][0][0]
        if index in (s['rf'], s['rf'] + 1):
            address = c['rf_read_a' if index == s['rf'] else 'rf_read_b']
            assert address in self.rf, f'Invalid RF source: {address}'
            return self.rf[address]
        if s['immediate'] <= index < s['zero']:
            return c['immediates'] >> ((index - s['immediate']) * self.p['DATA_WIDTH']) & ((1 << self.p['DATA_WIDTH']) - 1)
        if index == s['zero']: return 0
        if index == s['one']: return 1
        if s['accumulator'] <= index < s['bypass']:
            assert index - s['accumulator'] in self.acc
            return self.acc[index - s['accumulator']]
        if index == s['bypass']:
            assert self.bypass is not None
            return self.bypass
        if index == s['previous']:
            assert self.previous is not None
            return self.previous
        if index == s['predicate']:
            assert c['predicate_read'] in self.pred
            return self.pred[c['predicate_read']]
        raise AssertionError(f'Unknown source {index}')
