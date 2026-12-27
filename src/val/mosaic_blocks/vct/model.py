"""Independent integer oracle, slice-valid architectural storage and context codec."""
from collections import deque
from pathlib import Path
import sys
from bct.model import arithmetic as alu, signed

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'building_blocks'))
from fp_dot_product.model import dot as fp_dot  # noqa: E402
from vector_fp32.model import evaluate as fp32_evaluate  # noqa: E402
from vector_complex.model import evaluate as complex_evaluate  # noqa: E402
from vector_mx.model import dot as mx_dot  # noqa: E402
from vct.layout import FIELDS


def dimensions(p):
    return p | dict(LN=p['NUM_LANES'], EL=p['ELEMENT_WIDTH'], A=p['ACC_WIDTH'],
        D=p['NUM_LANES'] * p['ACC_WIDTH'], NI=p['DATA_INPUT_PORTS'], NO=p['DATA_OUTPUT_PORTS'],
        CI=max(1, (p['CONTEXT_DEPTH'] - 1).bit_length()),
        RA=max(1, (p['VRF_DEPTH'] - 1).bit_length()),
        PA=max(1, (p['PREDICATE_DEPTH'] - 1).bit_length()),
        VA=max(1, (p['VECTOR_ACC_DEPTH'] - 1).bit_length()),
        CA=max(1, (p['SCALAR_ACC_DEPTH'] - 1).bit_length()),
        SP=p['ACC_WIDTH'] // p['WRITE_SLICE_WIDTH'],
        SM=p['NUM_LANES'] * (p['ACC_WIDTH'] // p['WRITE_SLICE_WIDTH']),
        SA=max(1, (p['ACC_WIDTH'] // p['WRITE_SLICE_WIDTH'] - 1).bit_length()),
        LI=(p['NUM_LANES'] - 1).bit_length(),
        DW=max(1, p['RDU_TOTAL_DELAY_ENTRIES'].bit_length()),
        SW=(p['DATA_INPUT_PORTS'] + 7).bit_length(),
        PW=0 if p.get('SUPPORTED_PRECISIONS', 1) == 1 else 2,
        BRW=1 if p.get('REGISTER_BYPASS', 0) == 2 else 0,
        RFM=p['VRF_DEPTH'] if p.get('RF_MASK_PER_REGISTER', 0) else
            p['VRF_DEPTH'] * p['NUM_LANES'] * (p['ACC_WIDTH'] // p['WRITE_SLICE_WIDTH']))


def layout(p):
    offset = 0
    result = {}
    for name, expression in FIELDS:
        width = eval(expression, {'__builtins__': {}}, dimensions(p))
        result[name] = offset, width
        offset += width
    return result


def pack(p, context):
    value = 0
    for name, (offset, width) in layout(p).items():
        field = context.get(name, 0)
        if not 0 <= field < 1 << width:
            raise ValueError(f'{name} does not fit {width} bits')
        value |= field << offset
    return value


def unpack(p, value):
    return {n: value >> o & ((1 << w) - 1) for n, (o, w) in layout(p).items()}


def sources(p):
    n = p['DATA_INPUT_PORTS']
    return dict(rf=n, immediate=n + 2, zero=n + 3, vacc=n + 4, sacc=n + 5,
                bypass=n + 6, previous=n + 7)


def lane_width(p, fmt):
    return (p['ELEMENT_WIDTH'], 2 * p['ELEMENT_WIDTH'], p['ACC_WIDTH'],
            p['ELEMENT_WIDTH'], p['ACC_WIDTH'])[fmt]


def payload(values, width):
    return sum((value & ((1 << width) - 1)) << (lane * width)
               for lane, value in enumerate(values))


def operands_used(ctx):
    return (not (ctx['fu'] == 0 and ctx['opcode'] == 17) and not (ctx['fu'] == 0 and ctx['opcode'] == 15 and not ctx['select_mask'] & ctx['lane_mask']),
            ctx['fu'] in (2, 7) or ctx['fu'] == 6 and (ctx['opcode'] == 5 or 16 <= ctx['opcode'] <= 21 or ctx['opcode'] == 27 or 9 <= ctx['opcode'] <= 13) or ctx['fu'] == 0 and ctx['opcode'] not in (5, 16) and (ctx['opcode'] != 15 or ctx['lane_mask'] & ~ctx['select_mask']),
            ctx['fu'] == 0 and ctx['opcode'] == 21 or ctx['accumulate'] or ctx['fu'] == 6 and (ctx['opcode'] == 19 or ctx['opcode'] == 13))


PRECISION_NAMES = ('native', 'half', 'quarter')


def precision_bits(p, mode):
    """Element bits of precision mode 0 (native), 1 (half) or 2 (quarter)."""
    return p['ELEMENT_WIDTH'] // (1, 2, 4)[mode]


def precision_legal(p, ctx):
    """Spec 6.5.2 datatype check for the optional precision field."""
    mode = ctx.get('precision', 0)
    if mode == 0:
        return True
    if mode > 2 or not p.get('SUPPORTED_PRECISIONS', 1) >> mode & 1:
        return False
    if ctx['fu'] == 0:
        return ctx['opcode'] not in (6, 7, 8)
    return ctx['fu'] in (1, 2)


def extend(value, bits, sign, width):
    """Keep the low bits and extend them to width (two's complement pattern)."""
    value &= (1 << bits) - 1
    if sign and value >> (bits - 1) & 1:
        value |= ((1 << width) - 1) ^ ((1 << bits) - 1)
    return value


def compute(p, ctx, a, b, acc, mask):
    """Return formatted data, comparison mask and arithmetic flags using integers."""
    ln, e, aw = p['NUM_LANES'], p['ELEMENT_WIDTH'], p['ACC_WIDTH']
    em, am = (1 << e) - 1, (1 << aw) - 1
    sign, sat, fu, op = ctx['signed_mode'], ctx['saturate'], ctx['fu'], ctx['opcode']
    k = precision_bits(p, ctx.get('precision', 0))
    preds = overflows = saturated = value = 0
    def clip(raw, width):
        low, high = (-(1 << (width - 1)), (1 << (width - 1)) - 1) if sign else (0, (1 << width) - 1)
        output = min(high, max(low, raw)) if sat else raw
        return output & ((1 << width) - 1), int(not low <= raw <= high), int(sat and output != raw)
    av = [a >> (l * e) & em for l in range(ln)]
    bv = [b >> (l * e) & em for l in range(ln)]
    if k < e:
        # Reduced precision: the upper element slices carry only the extension.
        av = [extend(v, k, sign, e) for v in av]
        bv = [extend(v, k, sign, e) for v in bv]
    aa = [signed(v, e) if sign else v for v in av]
    bb = [signed(v, e) if sign else v for v in bv]
    active = [l for l in range(ln) if mask >> l & 1]
    if fu == 0:
        values = [0] * ln
        for l in active:
            if op < 20:
                # Element operations execute exactly at k bits, then re-extend.
                v, flags = alu(p | dict(DATA_WIDTH=k), dict(opcode=op, signed_a=sign,
                    saturate=sat, select_condition=ctx['select_mask'] >> l & 1),
                    av[l] & ((1 << k) - 1), bv[l] & ((1 << k) - 1))
                v = extend(v, k, sign, e)
                pred, ov, ss = flags[0], flags[5], flags[6]
            else:
                raw = aa[l] * bb[l]
                if op == 21:
                    cv = acc >> (l * aw) & am
                    raw += signed(cv, aw) if sign else cv
                    v, ov, ss = clip(raw, aw)
                else:
                    v, ov, ss = raw & ((1 << (2 * e)) - 1), 0, 0
                pred = 0
            values[l] = v
            preds |= pred << l
            overflows |= ov << l
            saturated |= ss << l
        value = payload(values, lane_width(p, ctx['result_format']))
    elif fu == 7:
        # Spec 12.14 requantization: (acc * scale + 2^(shift-1)) >> shift + zero
        # point (immediate element lane), rounded half up, then saturated or
        # wrapped to the element width.
        values = [0] * ln
        low, high = (-(1 << (e - 1)), (1 << (e - 1)) - 1) if sign else (0, em)
        for l in active:
            accv = a >> (l * aw) & am
            accv = signed(accv, aw) if sign else accv
            zero = ctx['immediate'] >> (l * e) & em
            zero = signed(zero, e) if sign else zero
            prod = accv * bv[l]
            rounded = prod if op == 0 else (prod + (1 << (op - 1))) >> op
            y = rounded + zero
            out = not low <= y <= high
            overflows |= int(out) << l
            if sat:
                saturated |= int(out) << l
                y = max(low, min(high, y))
            values[l] = y & em
        value = payload(values, e)
    elif fu == 2 and p.get('SUPPORT_MX') and 3 <= op <= 8:
        # Microscaling dot product (vector_mx): 8-bit elements, E8M0 scales in the immediate,
        # binary32 in the low accumulator bits; invalid is reported with overflow.
        terms = [(av[l] & 0xff, bv[l] & 0xff) for l in range(ln)]
        value, flags = mx_dot(terms, op - 3, ctx['immediate'] & 0xff,
                              ctx['immediate'] >> 8 & 0xff, mask, ctx['accumulate'],
                              acc & 0xffffffff)
        overflows = mask if flags['overflow'] or flags['invalid'] else 0
    elif fu == 2 and op in (1, 2):
        # FP16 (1) / BF16 (2) dot product, binary32 in the low accumulator bits;
        # invalid is reported with overflow and nothing saturates.
        terms = [(av[l], bv[l]) for l in range(ln)]
        value, flags = fp_dot(terms, op - 1, mask, ctx['accumulate'], acc & 0xffffffff)
        overflows = mask if flags['overflow'] or flags['invalid'] else 0
    elif fu in (1, 2):
        if fu == 2: raw = sum(aa[l] * bb[l] for l in active)
        elif op == 0: raw = sum(aa[l] for l in active)
        elif op == 1: raw = min(aa[l] for l in active)
        elif op == 2: raw = max(aa[l] for l in active)
        elif op == 3:
            raw = em
            for l in active: raw &= av[l]
        elif op == 4:
            raw = 0
            for l in active: raw |= av[l]
        else: raise ValueError('Illegal reduction')
        if ctx['accumulate']: raw += signed(acc & am, aw) if sign else acc & am
        if ctx['accumulate'] or fu == 2:
            value, ov, ss = clip(raw, aw)
            overflows, saturated = mask if ov else 0, mask if ss else 0
        else: value = raw & (am if ctx['result_format'] == 4 else em)
    elif fu == 3:
        width = lane_width(p, ctx['result_format'])
        value = payload([a & ((1 << width) - 1) if l in active else 0 for l in range(ln)], width)
    elif fu == 4:
        width = lane_width(p, ctx['format_a'])
        raw = a >> (ctx['extract_lane'] * width) & ((1 << width) - 1)
        if ctx['format_a'] == 1 and sign: raw = signed(raw, width)
        value = raw & ((1 << lane_width(p, ctx['result_format'])) - 1)
    elif fu == 5:
        width = lane_width(p, ctx['result_format'])
        value = a & ((1 << width) - 1) if ctx['result_format'] >= 3 else payload(
            [a >> (l * width) & ((1 << width) - 1) if l in active else 0 for l in range(ln)], width)
    elif fu == 6 and p.get('SUPPORT_COMPLEX') and 9 <= op <= 15:
        # Complex elements ({imaginary, real} halves); the product shift is immediate[4:0].
        lanes = lambda x: [x >> (l * e) & em for l in range(ln)]
        words, overflows, saturated = complex_evaluate(op, ln, e, lanes(a), lanes(b),
            lanes(acc), mask, ctx['immediate'] & 31, ctx['saturate'])
        value = payload(words, e)
    elif fu == 6 and op >= 16:
        # binary32 operations (vector_fp32); operand C is the element vector in acc.
        vector, scalar, invalid, overflow, _ = fp32_evaluate(
            ln, op, mask, a, b, acc, sign)
        value = scalar if op >= 26 else vector
        overflows = invalid | overflow
    elif fu == 6:
        value = extension(p, ctx, av, bv, aa, acc, mask, clip)
        if isinstance(value, tuple):
            value, overflows, saturated = value
    return (value if mask else 0), preds, overflows, saturated


def output_mask(ctx, mask):
    """Lanes that carry a result: COMPRESS packs them into the lowest lanes."""
    if ctx['fu'] == 6 and ctx['opcode'] == 6:
        return (1 << bin(mask).count('1')) - 1
    return mask


def extension_legal(p, ctx, a, b, mask):
    """Data-dependent legality of the spec 7.4 optional operations."""
    op, ln, e = ctx['opcode'], p['NUM_LANES'], p['ELEMENT_WIDTH']
    if op in (1, 2):
        return mask != 0
    if op == 5:
        return all(b >> (l * e) & ((1 << e) - 1) < ln for l in range(ln) if mask >> l & 1)
    return True


def extension(p, ctx, av, bv, aa, acc, mask, clip):
    """Spec 7.4.2 rearrangement and 7.4.4 extended reductions (FU 6)."""
    ln, e, aw = p['NUM_LANES'], p['ELEMENT_WIDTH'], p['ACC_WIDTH']
    sign, sat, op = ctx['signed_mode'], ctx['saturate'], ctx['opcode']
    active = [l for l in range(ln) if mask >> l & 1]
    # Inactive source lanes read as zero, also for PERMUTE and EXPAND.
    av = [v if mask >> l & 1 else 0 for l, v in enumerate(av)]
    aa = [v if mask >> l & 1 else 0 for l, v in enumerate(aa)]
    if op <= 3:
        if op == 0: raw = sum(aa[l] * aa[l] for l in active)
        elif op == 3: raw = sum(bin(av[l]).count('1') for l in active)
        else:
            # An empty mask is illegal: it issues, commits nothing and stops the tile.
            if not active: return 0
            pick = max if op == 1 else min
            best = pick(aa[l] for l in active)
            return min(l for l in active if aa[l] == best)
        if ctx['accumulate']:
            cv = acc & ((1 << aw) - 1)
            raw += signed(cv, aw) if sign else cv
            v, ov, ss = clip(raw, aw)
            return v, mask if ov else 0, mask if ss else 0
        return raw & ((1 << aw) - 1)
    values = [0] * ln
    overflows = saturated = 0
    def fit(raw, width, lane):
        nonlocal overflows, saturated
        low, high = (-(1 << (width - 1)), (1 << (width - 1)) - 1) if sign else (0, (1 << width) - 1)
        if not low <= raw <= high:
            overflows |= 1 << lane
            if sat:
                saturated |= 1 << lane
                raw = min(high, max(low, raw))
        return raw
    if op == 4:
        total = 0
        for l in active:
            total += aa[l]
            values[l] = fit(total, e, l) & ((1 << e) - 1)
    elif op == 5:
        for l in active: values[l] = av[bv[l]] if bv[l] < ln else 0  # illegal index: issues and stops
    elif op == 6:
        for j, l in enumerate(active): values[j] = av[l]
    elif op == 7:
        for j, l in enumerate(active): values[l] = av[j]
    elif op == 8:
        h = e // 2
        for l in active:
            values[l] = extend(fit(aa[l], h, l), h, sign, e)
    else:
        raise ValueError('Illegal extension operation')
    return payload(values, e), overflows, saturated


class Architecture:
    """Public ingress queues and independent masked storage at architectural commit."""
    def __init__(self, p):
        self.p = p
        self.reset()

    def reset(self):
        self.inputs = [deque() for _ in range(self.p['DATA_INPUT_PORTS'])]
        self.predicates = deque()
        self.operations = deque()
        self.outputs = [deque() for _ in range(self.p['DATA_OUTPUT_PORTS'])]
        self.predicate_outputs = deque()
        self.rf = [0] * self.p['VRF_DEPTH']
        self.rf_valid = [0] * self.p['VRF_DEPTH']
        self.vacc = [dict() for _ in range(self.p['VECTOR_ACC_DEPTH'])]
        self.sacc = {}
        self.pred = [dict() for _ in range(self.p['PREDICATE_DEPTH'])]
        self.bypass = self.previous = None
        self.bypass_format = None
        self.context = None
        self.mask_value = self.mask_valid = 0

    def activate(self, c):
        d = dimensions(self.p)
        self.mask_valid &= ~c['invalidate_mask']
        for address in range(self.p['VRF_DEPTH']):
            if self.p.get('RF_MASK_PER_REGISTER', 0):
                if c['invalidate_rf'] >> address & 1: self.rf_valid[address] = 0
            else:
                self.rf_valid[address] &= ~(c['invalidate_rf'] >> (address * d['SM']))
        for name, storage, lanes in (('vacc', self.vacc, d['LN']), ('predicate', self.pred, d['LN'])):
            for address, state in enumerate(storage):
                for lane in list(state):
                    if c[f'invalidate_{name}'] >> (address * lanes + lane) & 1: del state[lane]
        for address, state in enumerate(self.vacc):
            for lane in range(d['LN']):
                if c['clear_vacc'] >> (address * d['LN'] + lane) & 1: state[lane] = 0
        for address in range(self.p['SCALAR_ACC_DEPTH']):
            if c['invalidate_sacc'] >> address & 1: self.sacc.pop(address, None)
            if c['clear_sacc'] >> address & 1: self.sacc[address] = 0
        if c['invalidate_bypass']:
            self.bypass = None
            self.previous = None
        self.context = c

    def source(self, index, c, mask):
        p, s = self.p, sources(self.p)
        if index < p['DATA_INPUT_PORTS']:
            assert self.inputs[index], f'Issue without input {index}'
            return self.inputs[index][0][0]
        if index in (s['rf'], s['rf'] + 1):
            side = 'a' if index == s['rf'] else 'b'
            address, offset = c[f'rf_read_{side}'], c[f'read_slice_{side}'] * p['WRITE_SLICE_WIDTH']
            width = lane_width(p, c[f'format_{side}'])
            values = []
            for lane in range(p['NUM_LANES']):
                group = ((1 << (width // p['WRITE_SLICE_WIDTH'])) - 1) << (
                    lane * (p['ACC_WIDTH'] // p['WRITE_SLICE_WIDTH']) + c[f'read_slice_{side}'])
                if mask >> lane & 1:
                    assert self.rf_valid[address] & group == group, 'Invalid VRF slice issued'
                values.append(self.rf[address] >> (lane * p['ACC_WIDTH'] + offset) & ((1 << width) - 1))
            return payload(values, width)
        if index == s['immediate']: return c['immediate']
        if index == s['zero']: return 0
        if index == s['vacc']:
            state = self.vacc[c['vacc_write']]
            assert all(l in state for l in range(p['NUM_LANES']) if mask >> l & 1)
            return payload([state.get(l, 0) for l in range(p['NUM_LANES'])], p['ACC_WIDTH'])
        if index == s['sacc']:
            assert c['sacc_write'] in self.sacc
            return self.sacc[c['sacc_write']]
        if index in (s['bypass'], s['previous']):
            state = self.bypass if index == s['bypass'] else self.previous
            assert state is not None
            return state
        raise AssertionError(f'Unknown source {index}')
