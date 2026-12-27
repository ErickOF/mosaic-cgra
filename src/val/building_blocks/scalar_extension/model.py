"""Independent integer oracle for the scalar extension FU, computed on Python integers."""

from enum import IntEnum
from mosaic_uvm.logic import bits
from scalar_extension.transaction import OUTPUTS


class Opcode(IntEnum):
    ABS = 0
    NEG = 1
    CLZ = 2
    POPCOUNT = 3
    BIT_EXTRACT = 4
    BIT_INSERT = 5
    CLAMP = 6
    SELECT_LT = 7
    SHIFT_ADD = 8
    ADD_LT = 9
    ADD_NE = 10
    ROUND_SHIFT = 11


COUNT = len(Opcode)
BITMANIP = (Opcode.CLZ, Opcode.POPCOUNT, Opcode.BIT_EXTRACT, Opcode.BIT_INSERT)
FIELD = (Opcode.BIT_EXTRACT, Opcode.BIT_INSERT)
FUSED = (Opcode.CLAMP, Opcode.SELECT_LT, Opcode.SHIFT_ADD, Opcode.ADD_LT, Opcode.ADD_NE,
         Opcode.ROUND_SHIFT)
SIGNED = (Opcode.ABS, Opcode.NEG, Opcode.BIT_EXTRACT, Opcode.CLAMP, Opcode.SELECT_LT,
          Opcode.ADD_LT, Opcode.ADD_NE, Opcode.ROUND_SHIFT)
USES_B = (Opcode.BIT_INSERT, Opcode.CLAMP, Opcode.SELECT_LT, Opcode.SHIFT_ADD, Opcode.ADD_LT,
          Opcode.ADD_NE, Opcode.ROUND_SHIFT)
USES_C = (Opcode.BIT_EXTRACT, Opcode.BIT_INSERT, Opcode.CLAMP, Opcode.SELECT_LT,
          Opcode.SHIFT_ADD, Opcode.ADD_LT, Opcode.ADD_NE)
SATURABLE = (Opcode.ABS, Opcode.NEG, Opcode.ADD_LT, Opcode.ADD_NE)
COMPARISON = (Opcode.CLAMP, Opcode.SELECT_LT, Opcode.ADD_LT, Opcode.ADD_NE)


def known(word):
    return set(word) <= {'0', '1'}


def signed_value(value, width):
    return value - (1 << width) if value & (1 << (width - 1)) else value


def legality(c, op):
    """Return the reason an opcode is unavailable in this profile, or None."""
    if op >= COUNT:
        return 'reserved'
    if op in BITMANIP and not c.bitmanip:
        return 'bitmanip_disabled'
    if op in FIELD and not c.field_fits:
        return 'field_too_narrow'
    if op in FUSED and not c.fused:
        return 'fused_disabled'
    return None


def field(c, control):
    position = control % (1 << c.position_bits)
    length = (control >> c.position_bits) % (1 << c.length_bits)
    if position >= c.width:
        return position, 0
    return position, min(length, c.width - position)


def evaluate(c, op, a, b, cv, signed, saturate):
    """Mathematical result of one legal operation; returns (value, flags, raw)."""
    w, mask = c.width, c.mask
    low = -(1 << (w - 1)) if signed else 0
    high = (1 << (w - 1)) - 1 if signed else mask
    sa, sb, sc = ((signed_value(v, w) if signed else v) for v in (a, b, cv))
    flags = dict(o_predicate=0, o_carry=0, o_borrow=0, o_overflow=0, o_saturated=0)
    raw = None

    def saturating(value):
        if saturate and not low <= value <= high:
            flags['o_saturated'] = 1
            return min(high, max(low, value))
        return value

    if op == Opcode.ABS:
        raw = abs(sa)
        flags['o_overflow'] = int(signed and raw > high)
        value = saturating(raw)
    elif op == Opcode.NEG:
        raw = -sa
        flags['o_borrow'] = int(a != 0)
        flags['o_overflow'] = int(signed and not low <= raw <= high)
        value = saturating(raw)
    elif op == Opcode.CLZ:
        value = w - a.bit_length()
    elif op == Opcode.POPCOUNT:
        value = bin(a).count('1')
    elif op == Opcode.BIT_EXTRACT:
        position, length = field(c, cv)
        value = (a >> position) % (1 << length)
        if signed and length and value >> (length - 1) & 1:
            value -= 1 << length
    elif op == Opcode.BIT_INSERT:
        position, length = field(c, cv)
        placed = ((1 << length) - 1) << position
        value = (a & ~placed) | ((b % (1 << length)) << position)
    elif op == Opcode.CLAMP:
        value = min(max(sa, sb), sc)
        flags['o_predicate'] = int(value != sa)
    elif op == Opcode.SELECT_LT:
        flags['o_predicate'] = int(sa < sb)
        value = sc if sa < sb else sa
    elif op == Opcode.SHIFT_ADD:
        shifted = 0 if b >= w else (a << b) & mask
        raw = shifted + cv
        flags['o_carry'] = int(raw > mask)
        value = raw
    elif op in (Opcode.ADD_LT, Opcode.ADD_NE):
        raw = sa + sb
        flags['o_carry'] = int(a + b > mask)
        flags['o_overflow'] = int(signed and not low <= raw <= high)
        value = saturating(raw)
        final = signed_value(value & mask, w) if signed else value & mask
        compare = final < sc if op == Opcode.ADD_LT else final != sc
        flags['o_predicate'] = int(compare)
    elif op == Opcode.ROUND_SHIFT:
        # Round half toward positive infinity: floor((x + 2^(b-1)) / 2^b).
        # Amounts beyond W + 1 only add a larger half-weight; the result stays zero.
        amount = min(b, w + 1)
        value = sa if amount == 0 else (sa + (1 << (amount - 1))) >> amount
    else:
        raise ValueError(f'Illegal extension opcode {op}')
    return value, flags, raw, (low, high)


def predict(c, ports):
    result = dict.fromkeys(OUTPUTS, 0)

    def response(event):
        return ({name: bits(value, c.widths[name]) for name, value in result.items()}, event)

    if ports['i_enable'] == '0':
        return response(dict(kind='disabled'))
    reason = None
    op = int(ports['i_opcode'], 2) if known(ports['i_opcode']) else None
    if ports['i_enable'] != '1':
        reason = 'unknown_enable'
    elif op is None:
        reason = 'unknown_opcode'
    else:
        reason = legality(c, op)
    if reason is None:
        if not known(ports['i_saturate']):
            reason = 'unknown_saturate'
        elif ports['i_saturate'] == '1' and (op not in SATURABLE or not c.saturation):
            reason = 'unsupported_saturation'
        elif op in SIGNED and not known(ports['i_signed']):
            reason = 'unknown_signed'
    if reason:
        result['o_illegal_operation'] = 1
        return response(dict(kind='illegal', cause=reason, opcode=op))
    operands = {}
    for name, required in (('i_operand_a', True), ('i_operand_b', op in USES_B),
                           ('i_operand_c', op in USES_C)):
        assert not required or known(ports[name]), f'SCALAR_EXTENSION_PROTOCOL: {name}'
        operands[name] = int(ports[name], 2) if required else 0
    a, b, cv = operands.values()
    signed = op in SIGNED and ports['i_signed'] == '1'
    saturate = ports['i_saturate'] == '1'
    value, flags, raw, (low, high) = evaluate(c, op, a, b, cv, signed, saturate)
    value &= c.mask
    result.update(flags, o_result=value, o_zero=int(value == 0),
                  o_negative=(value >> (c.width - 1)) & 1)
    event = dict(kind='legal', opcode=op, signed=int(signed), saturate=int(saturate), a=a, b=b,
                 c=cv, raw=raw, low=low, high=high, value=value, **flags)
    return response(event)
