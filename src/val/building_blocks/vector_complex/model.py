"""Exact integer oracle of the complex vector unit (vector_complex.sv)."""


def signed(value, width):
    value &= (1 << width) - 1
    return value - (1 << width) if value >> (width - 1) else value


def shifted(value, amount):
    return value if amount == 0 else (value + (1 << (amount - 1))) >> amount


def split(word, element_width):
    half = element_width // 2
    return signed(word, half), signed(word >> half, half)


def lane(opcode, a, b, c, shift, saturate, element_width):
    """Return (packed result, overflow, saturated) for one active lane."""
    half = element_width // 2
    ar, ai = split(a, element_width)
    br, bi = split(b, element_width)
    cr, ci = split(c, element_width)
    if opcode == 9:
        rr, ri = ar + br, ai + bi
    elif opcode == 10:
        rr, ri = ar - br, ai - bi
    elif opcode == 11:
        rr, ri = shifted(ar * br - ai * bi, shift), shifted(ar * bi + ai * br, shift)
    elif opcode == 12:
        rr, ri = shifted(ar * br + ai * bi, shift), shifted(ai * br - ar * bi, shift)
    elif opcode == 13:
        rr = shifted(ar * br - ai * bi, shift) + cr
        ri = shifted(ar * bi + ai * br, shift) + ci
    elif opcode == 14:
        rr, ri = shifted(ar * ar + ai * ai, shift), 0
    elif opcode == 15:
        rr, ri = ar, -ai
    else:
        raise ValueError(opcode)
    low, high = -(1 << (half - 1)), (1 << (half - 1)) - 1
    overflow = not (low <= rr <= high and low <= ri <= high)
    if saturate:
        rr, ri = min(high, max(low, rr)), min(high, max(low, ri))
    mask = (1 << half) - 1
    return (ri & mask) << half | (rr & mask), overflow, overflow and bool(saturate)


def evaluate(opcode, lanes, element_width, a, b, c, mask, shift, saturate):
    """a, b, c are lists of packed words; returns (vector words, overflow mask, saturated mask)."""
    out, overflow, saturated = [], 0, 0
    for index in range(lanes):
        if not mask >> index & 1:
            out.append(0)
            continue
        word, o, s = lane(opcode, a[index], b[index], c[index], shift, saturate, element_width)
        out.append(word)
        overflow |= int(o) << index
        saturated |= int(s) << index
    return out, overflow, saturated
