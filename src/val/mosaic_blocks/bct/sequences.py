"""External shell programming and directed/random scalar tile mappings."""
from bct.model import (BF16, FLOAT_GEOMETRY, FP16, INT4X, INT8, SUBWORD_BITS, arithmetic,
    extension_legal, format_legal, format_cases_for, operand_use, pack, sources)
from bct.transaction import BctItem, INPUTS
from bct.scoreboard import number
from tile_shell.sequences import TileShellSequence



def rdu_capacity(c, port):
    """RDU entries of one operand: explicit RDU_ALLOCATION byte or equal split."""
    allocation = c.parameters.get('RDU_ALLOCATION', 0)
    if allocation:
        return allocation >> (8 * port) & 255 if port < 8 else 0
    return (c.RDU_TOTAL_DELAY_ENTRIES // c.DATA_INPUT_PORTS +
            int(port < c.RDU_TOTAL_DELAY_ENTRIES % c.DATA_INPUT_PORTS))

class BctSequence(TileShellSequence):
    def __init__(self, config):
        super().__init__(config)
        self.base = {n: self.base.get(n, 0) for n in INPUTS}
        self.base.update(i_rstb=1, i_cfg_rstb=1, i_body_power_good=1)
        self.active = None

    async def cycle(self, label='idle', *, core_edge=True, cfg_edge=None, fault=None, **ports):
        self.index += 1
        import os
        if os.getenv('BCT_DEBUG_CYCLES'):
            print(self.index, label, flush=True)
        auto = dict(i_body_save_done=number(self.last.get('o_body_save', '0')) or 0,
                    i_body_restore_done=number(self.last.get('o_body_restore', '0')) or 0,
                    i_body_isolation_ack=number(self.last.get('o_body_isolate', '0')) or 0)
        if 'o_body_power_enable' in self.last:
            auto['i_body_power_good'] = number(self.last['o_body_power_enable'])
        item = BctItem(f'{label}_{self.index}', self.base | auto | ports,
            cfg_edge=(self.index % 3 != 0) if cfg_edge is None else cfg_edge,
            core_edge=core_edge, phase=self.index % 2, fault=fault)
        await self.start_item(item)
        await self.finish_item(item)
        self.last = item.post
        for domain, raw in item.edges.items():
            p = {n: number(v) for n, v in raw.items()}
            if domain == 'cfg' or domain == 'core' and not self.c.CONFIG_ASYNC:
                if p['o_cfg_response_valid'] and p['i_cfg_response_ready']:
                    self.responses[p['o_cfg_response_tag']] = p
            if domain == 'core' and p['o_runtime_response_valid'] and p['i_runtime_response_ready']:
                self.runtime_responses[p['o_runtime_response_tag']] = p
        return item

    async def reset(self, cfg_only=False, fault=None):
        self.base['i_data_in_valid'] = 0
        self.base['i_predicate_in_valid'] = 0
        await super().reset(cfg_only, fault)
        if self.active:
            self.active['contexts'].clear()

    def context(self, **changes):
        s = sources(self.c.parameters)
        if 'immediates' in changes:
            bits = self.c.DATA_WIDTH * self.c.IMMEDIATE_COUNT
            changes['immediates'] &= (1 << bits) - 1
        return self.fit_sources(dict(schema=1, source_a=0, source_b=s['one'], source_c=s['zero'],
            output_mask=1, iterations=4, terminal=1, monitor=1) | changes)

    # Operand source cut: rewrite a context into an equivalent one that only uses the
    # sources the configured masks keep. Contexts that cannot be rewritten stay as
    # they are (they are then illegal on purpose or the test is skipped by its guard).
    MIRROR = {0: 0, 2: 2, 3: 3, 4: 4, 9: 9, 10: 10, 11: 13, 12: 14, 13: 11, 14: 12,
              15: 15, 16: 17, 17: 16, 18: 18, 19: 19}

    def source_allowed(self, source, operand):
        p = self.c.parameters
        s = sources(p)
        mask = p.get(('OPERAND_A_SOURCES', 'OPERAND_B_SOURCES')[operand], 31)
        if source < s['rf']: return bool(mask & 1)
        if source == s['rf']: return bool(mask & 2)
        if source == s['rf'] + 1: return bool(mask & 4)
        if source < s['zero']: return bool(mask & 8)
        if source < s['accumulator']: return bool(mask & 16)
        return True

    def op_allowed(self, ctx):
        mask = self.c.parameters.get('ALU_OPCODE_MASK', (1 << 20) - 1)
        return ctx.get('fu', 0) != 0 or ctx.get('opcode', 0) > 19 or bool(mask >> ctx.get('opcode', 0) & 1)

    def fits(self, ctx):
        return self.source_allowed(ctx.get('source_a', 0), 0) and \
            self.source_allowed(ctx.get('source_b', 0), 1)

    def fit_sources(self, ctx):
        p = self.c.parameters
        if p.get('OPERAND_A_SOURCES', 31) == 31 and p.get('OPERAND_B_SOURCES', 31) == 31:
            return ctx
        s = sources(p)
        rf = s['rf']
        def ok(a, b):
            return self.source_allowed(a, 0) and self.source_allowed(b, 1)
        fu, op, sel = ctx.get('fu', 0), ctx.get('opcode', 0), ctx.get('select_condition', 0)
        used = (fu != 0 or op != 17 and (op != 15 or sel),
                fu != 0 or op not in (5, 16) and (op != 15 or not sel))
        spare = [s['zero'], s['one'], *range(s['immediate'], s['zero']), rf, rf + 1]
        for operand, key in ((0, 'source_a'), (1, 'source_b')):
            if not used[operand] and not self.source_allowed(ctx.get(key, 0), operand):
                for candidate in spare:
                    if self.source_allowed(candidate, operand):
                        ctx = dict(ctx)
                        ctx[key] = candidate
                        break
        a, b = ctx.get('source_a', 0), ctx.get('source_b', 0)
        tries = [(a, b, False)]
        fu, op = ctx.get('fu', 0), ctx.get('opcode', 0)
        if (fu != 0) or op in self.MIRROR:
            tries.append((b, a, True))
        for x, y, swapped in tries:
            c = dict(ctx)
            if swapped:
                c['source_a'], c['source_b'] = x, y
                if fu == 0:
                    c['opcode'] = self.MIRROR[op]
                    if op == 15: c['select_condition'] = 1 - ctx.get('select_condition', 0)
                else:
                    c['signed_a'], c['signed_b'] = ctx.get('signed_b', 0), ctx.get('signed_a', 0)
            address = {}
            for operand, source in ((0, x), (1, y)):
                if source == rf: address[operand] = ctx.get('rf_read_a', 0)
                elif source == rf + 1: address[operand] = ctx.get('rf_read_b', 0)
            for operand, key in ((0, 'source_a'), (1, 'source_b')):
                source = c[key]
                if source in (rf, rf + 1) and not self.source_allowed(source, operand):
                    c[key] = rf + 1 if source == rf else rf
            ports = {}
            for operand, key in ((0, 'source_a'), (1, 'source_b')):
                if c[key] in (rf, rf + 1) and operand in address:
                    field = 'rf_read_a' if c[key] == rf else 'rf_read_b'
                    if field in ports and ports[field] != address[operand]:
                        break
                    ports[field] = address[operand]
            else:
                if ok(c['source_a'], c['source_b']):
                    c.update(ports)
                    return c
        return ctx

    async def provision(self, context, cid=0, *, activate=True, error=False):
        image = pack(self.c.parameters, context)
        self.active['contexts'][cid] = image
        for word in range(self.c.CONFIG_WORD_COUNT):
            response = await self.cfg(0, cid, word, (image >> (word * self.c.CONFIG_DATA_WIDTH)) &
                                      ((1 << self.c.CONFIG_DATA_WIDTH) - 1))
            assert not number(response['o_cfg_response_error'])
        from tile_shell.model import crc32c
        crc = crc32c(image.to_bytes(self.c.CONFIG_DATA_WIDTH * self.c.CONFIG_WORD_COUNT // 8, 'little'))
        response = await self.cfg(2, cid, crc=crc)
        assert bool(number(response['o_cfg_response_error'])) == error, response
        if error:
            self.coverage.hit('validation_rejection')
            return response
        if activate:
            response = await self.cfg(3, cid)
            assert not number(response['o_cfg_response_error']), response
            await self.idle(4)
        return response

    async def setup_case(self, context):
        await self.reset()
        response = await self.runtime(0)
        assert not number(response['o_runtime_response_error'])
        await self.provision(context)
        response = await self.runtime(1)
        assert not number(response['o_runtime_response_error']), response

    async def traffic(self, context, values, *, predicates=None, completion=True, limit=500, expected_error=None):
        c = self.c
        use_a, use_b, use_c = operand_use(context)
        indices = [context['source_a']] if use_a else []
        if use_b: indices.append(context['source_b'])
        if use_c: indices.append(context['source_c'])
        ports = sorted(set(n for n in indices if n < c.DATA_INPUT_PORTS))
        sent = {n: 0 for n in ports}
        pred_sent = 0
        count = len(values)
        version = number(self.last['o_status_context_version'])
        cid = number(self.last['o_status_active_context'])
        metadata = (version << c.aliases['CI']) | cid
        for tick in range(limit):
            valid = payload = metas = 0
            for port in ports:
                if sent[port] < count:
                    valid |= 1 << port
                    payload |= (values[sent[port]][port] & ((1 << c.DATA_WIDTH) - 1)) \
                        << (port * c.DATA_WIDTH)
                    metas |= metadata << (port * c.DATA_METADATA_WIDTH)
            if self.c.parameters['INPUT_ELASTIC_MASK'] != (1 << c.DATA_INPUT_PORTS) - 1 and tick % 40 != 8:
                valid = 0
            pred_valid = int(context.get('predicate_mode', 0) == 1 and pred_sent < count)
            pred = predicates[pred_sent] if pred_valid and predicates else 1
            ready = (1 << c.DATA_OUTPUT_PORTS) - 1 if tick % 13 >= 4 else 0
            item = await self.cycle('mapped_traffic', i_data_in_valid=valid,
                i_data_in_payload=payload, i_data_in_metadata=metas,
                i_predicate_in_valid=pred_valid, i_predicate_in_payload=pred,
                i_predicate_in_metadata=cid, i_data_out_ready=ready)
            edge = item.edges.get('core')
            if edge:
                p = {n: number(v) for n, v in edge.items()}
                for port in ports:
                    sent[port] += int(bool(valid >> port & p['o_data_in_ready'] >> port & 1))
                pred_sent += int(bool(pred_valid and p['o_predicate_in_ready']))
            if number(self.last['o_status_error']):
                assert expected_error is not None and number(self.last['o_status_error_code']) == expected_error, ('unexpected error', number(self.last['o_status_error_code']), number(self.last['o_status_execution_state']))
                return
            if completion and number(self.last['o_status_execution_state']) == 11:
                assert all(n == count for n in sent.values())
                self.coverage.hit('ordered_completion')
                return
            if not completion and all(n == count for n in sent.values()):
                await self.idle(30)
                return
        raise AssertionError(f'Traffic failed to finish: {context}, sent={sent}, status={self.last}')

    async def trap_precision(self):
        import json, os
        c = self.c
        s = sources(c.parameters)
        top = (1 << (c.DATA_WIDTH - 1)) - 1
        ctx = self.context(opcode=0, source_a=0, source_b=s['immediate'], immediates=1,
            signed_a=1, trap_overflow=0 if os.environ.get('BCT_TRAP_OFF') else 1,
            iterations=4, output_mask=1)
        await self.setup_case(ctx)
        version = number(self.last['o_status_context_version'])
        cid = number(self.last['o_status_active_context'])
        metadata = (version << c.aliases['CI']) | cid
        values = [5, top, 7, 9]
        sent = 0
        outputs = []
        error_tick = None
        accept_tick = {}
        for tick in range(300):
            valid = int(sent < len(values))
            payload = values[sent] if valid else 0
            item = await self.cycle('trap_precision', i_data_in_valid=valid,
                i_data_in_payload=payload, i_data_in_metadata=metadata,
                i_data_out_ready=(1 << c.DATA_OUTPUT_PORTS) - 1)
            edge = item.edges.get('core')
            if edge:
                p = {n: number(v) for n, v in edge.items()}
                if valid and p['o_data_in_ready'] & 1:
                    accept_tick[sent] = tick
                    sent += 1
                if p['o_data_out_valid'] & 1:
                    outputs.append(p['o_data_out_payload'] & ((1 << c.DATA_WIDTH) - 1))
            if error_tick is None and number(self.last['o_status_error']):
                error_tick = tick
                code = number(self.last['o_status_error_code'])
            if error_tick is not None and tick > error_tick + 20:
                break
        record = dict(outputs=outputs, overflow_input_accepted_at=accept_tick.get(1),
            error_seen_at=error_tick, error_code=code if error_tick is not None else None,
            inputs_accepted=sent)
        path = os.environ.get('BCT_TRAP_RECORD')
        if path:
            with open(path, 'a') as f:
                import hashlib
                key = hashlib.sha256(json.dumps(c.parameters, sort_keys=True, default=str).encode()).hexdigest()[:12]
                f.write(json.dumps(dict(key=key, width=c.DATA_WIDTH, fu=c.FU_PROFILE, sync=c.SYNC_PROFILE,
                    alu_latency=c.ALU_LATENCY, **record)) + '\n')
        if not os.environ.get('BCT_TRAP_OFF'):
            assert error_tick is not None and code == 70, record
        self.coverage.hit('trap_precision')

    async def debug(self, address, *, owner=5, expected=None, error=False):
        # Without performance counters the body counter reads return zero.
        if not self.c.SUPPORT_PERFORMANCE_COUNTERS and address >= 0x80 and expected is not None:
            expected = 0
        for _ in range(100):
            item = await self.cycle('debug', i_debug_request_valid=1,
                i_debug_request_owner_id=owner, i_debug_request_address=address,
                i_debug_response_ready=0)
            if number(item.edges['core']['o_debug_request_ready']):
                break
        else:
            raise AssertionError('Debug request timed out')
        for _ in range(50):
            await self.cycle('debug_wait', i_debug_response_ready=0)
            if number(self.last['o_debug_response_valid']):
                break
        else:
            raise AssertionError('Debug response timed out')
        value = number(self.last['o_debug_response_read_data'])
        assert bool(number(self.last['o_debug_response_error'])) == error
        if expected is not None:
            assert value == expected, ('counter', address, value, expected)
        await self.idle(3, i_debug_response_ready=0)
        await self.cycle('unknown_debug_ready', i_debug_response_ready='x')
        assert number(self.last['o_debug_response_valid']) == 1
        assert number(self.last['o_debug_response_read_data']) == value
        await self.cycle('debug_accept')
        return value

    async def power(self, state):
        for _ in range(100):
            item = await self.cycle('power_request', i_power_request_valid=1,
                                    i_power_request_state=state)
            if number(item.edges['core']['o_power_request_ready']):
                break
        else:
            raise AssertionError('Power request timed out')
        for _ in range(160):
            item = await self.cycle('power_wait')
            response = item.edges['core']
            if number(response['o_power_response_valid']):
                assert not number(response['o_power_response_error']), (state, response)
                break
        else:
            raise AssertionError(f'Power transition {state} timed out')
        await self.idle(6)

    async def extension_cases(self, s, mask):
        """Every available extension opcode with streamed A/B/C operands and boundaries."""
        c = self.c
        width = c.DATA_WIDTH
        position_bits = max(1, (width - 1).bit_length())
        top = 1 << (width - 1)
        field = lambda position, length: position | (length << position_bits)
        ports = c.DATA_INPUT_PORTS
        for opcode in range(12):
            if not extension_legal(c.parameters, opcode):
                continue
            # Each position reads its own input port when the tile has enough inputs,
            # otherwise B and C fall back to immediates.
            source_b = 1 % ports if ports > 1 else s['immediate']
            source_c = 2 % ports if ports > 2 else s['immediate']
            for signed_mode, saturate in ((0, 0), (1, 0), (0, 1), (1, 1)):
                if saturate and (opcode not in (0, 1, 9, 10) or not c.SUPPORT_SATURATION):
                    continue
                ctx = self.context(fu=3, opcode=opcode, source_a=0, source_b=source_b,
                    source_c=source_c, signed_a=signed_mode, saturate=saturate,
                    immediates=field(3, 4), iterations=6,
                    output_mask=1 << (opcode % c.DATA_OUTPUT_PORTS),
                    write_rf=1, rf_write=opcode % c.RF_DEPTH, write_predicate=1,
                    predicate_write=opcode % c.PREDICATE_DEPTH,
                    predicate_output=int(opcode in (6, 7, 9, 10)),
                    write_bypass=int(c.BYPASS_PROFILE != 0 or c.FU_PROFILE == 2))
                await self.setup_case(ctx)
                rows = [(top, 1, field(1, 5)), (mask, mask, mask), (top - 1, 1, top - 1),
                        (0, width, field(width - 2, 6)), (5, 2, 4), (top | 6, 3, 7)]
                values = [[row[min(p, 2)] if p < 3 else 0 for p in range(ports)]
                          for row in rows]
                await self.traffic(ctx, values)
                assert not number(self.last['o_status_error']), self.last
        self.coverage.hit('extension')

    def format_rows(self, fmt):
        """Boundary operand rows (A, B, C) with junk above the format's live bits."""
        c = self.c
        width = c.DATA_WIDTH
        mask = (1 << width) - 1
        junk = 0xa5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5 & mask
        if fmt in SUBWORD_BITS:
            bits = SUBWORD_BITS[fmt]
            top, low = 1 << (bits - 1), (1 << bits) - 1
            high = junk & ~low
            position_bits = max(1, (bits - 1).bit_length())
            return [(top | high, 1 | high, (2 | (5 << position_bits)) | high),
                    (mask, mask, mask), ((top - 1) | high, 1, top - 1),
                    (high, bits | high, 3), (5, 2, 4), (top | 6 | high, 3, 7 | high)]
        if fmt == INT4X:
            return [(mask, mask, 0), (0x8888888888888888 & mask, 0x7777777777777777 & mask, mask),
                    (0x123456789abcdef0 & mask, 0xfedcba9876543210 & mask, 1 << (width - 1)),
                    (0x7777777777777777 & mask, 0x7777777777777777 & mask,
                     (1 << (width - 1)) - 1), (0, 0x5a5a5a5a5a5a5a5a & mask, 5)]
        e, f = FLOAT_GEOMETRY[fmt]
        emax, bias = (1 << e) - 1, (1 << (e - 1)) - 1
        word = lambda sign, exponent, fraction: (sign << (e + f)) | (exponent << f) | fraction
        one, high = word(0, bias, 0), junk & ~0xffff
        return [(one | high, one, 0), (word(0, emax - 1, (1 << f) - 1), word(0, emax - 1, 1), 0),
                (word(0, 0, 1), word(0, bias - 1, 0), 0), (word(1, emax, 0), 0, 0),
                (word(0, emax, 1 << (f - 1)), one, 0), (word(0, emax, 1), one, 0),
                (word(1, 1, 0), word(0, bias - 2, 3), 0),
                (word(0, bias, (1 << f) - 1), word(0, bias, (1 << f) - 1) | high, 0)]

    async def format_cases(self, s):
        """Every legal format/FU pair with streamed operands and every flag selection."""
        c = self.c
        ports = c.DATA_INPUT_PORTS
        source_b = 1 % ports if ports > 1 else s['immediate']
        source_c = 2 % ports if ports > 2 else s['immediate']
        for index, ctx_fields in enumerate(format_cases_for(c.parameters)):
            fmt, fu = ctx_fields['format'], ctx_fields['fu']
            rows = self.format_rows(fmt)
            ctx = self.context(source_a=0, source_b=source_b,
                source_c=source_c if fu in (2, 3) else s['zero'], immediates=3,
                iterations=len(rows), output_mask=1 << (index % c.DATA_OUTPUT_PORTS),
                write_rf=1, rf_write=index % c.RF_DEPTH, write_predicate=1,
                predicate_write=index % c.PREDICATE_DEPTH, predicate_output=1,
                **({'flag_select': index % 7} | ctx_fields))
            await self.setup_case(ctx)
            values = [[row[min(p, 2)] if p < 3 else 0 for p in range(ports)] for row in rows]
            await self.traffic(ctx, values)
            assert not number(self.last['o_status_error']), self.last
        # Unsupported datatypes are rejected at validation (spec 6.5.2).
        supported = c.SUPPORTED_FORMATS
        rejected = [dict(format=7)]
        rejected += [dict(format=f) | (dict(fu=1) if f >= INT4X else {})
                     for f in range(1, 7) if not supported >> f & 1][:2]
        if supported >> FP16 & 1 or supported >> BF16 & 1:
            fp = FP16 if supported >> FP16 & 1 else BF16
            rejected += [dict(format=fp, fu=0), dict(format=fp, fu=1, signed_a=1)]
        if supported >> INT4X & 1:
            rejected += [dict(format=INT4X, fu=0), dict(format=INT4X, fu=1, signed_a=1)]
        for fmt, bits in SUBWORD_BITS.items():
            if supported >> fmt & 1 and c.FU_PROFILE and bits > c.MULTIPLY_OPERAND_WIDTH:
                rejected.append(dict(format=fmt, fu=1))
                break
        for changes in rejected:
            assert not format_legal(c.parameters, dict(fu=0) | changes), changes
            await self.reset()
            await self.runtime(0)
            await self.provision(self.context(**changes), activate=False, error=True)
        self.coverage.hit('format_rejection')

    async def extended_counter_cases(self, s):
        """Counters at 0xa0 + slot count exactly the issued operation classes."""
        c = self.c
        rows = [[n + 1] * c.DATA_INPUT_PORTS for n in range(4)]
        cases = [(dict(opcode=11, signed_a=1), {0: 4, 1: 0, 16: 0}),   # compare
                 (dict(opcode=6), {1: 4, 0: 0}),                       # shift
                 (dict(opcode=15, select_condition=1), {2: 4}),        # select
                 (dict(opcode=0), {16: 4, 17: 0}),                     # add/sub
                 (dict(opcode=2), {17: 4, 3: 0})]                      # Boolean logic
        if c.SUPPORT_MINMAX:
            cases.append((dict(opcode=18), {4: 4}))
        if c.EXTENSION_PROFILE:
            cases.append((dict(fu=3, opcode=0), {3: 4, 0: 0}))
        if c.SUPPORTED_FORMATS >> INT8 & 1 and c.DATA_WIDTH > 8:
            cases.append((dict(opcode=11, format=INT8), {5: 4, 11: 4, 0: 4}))
        for fmt in (FP16, BF16):
            if c.SUPPORTED_FORMATS >> fmt & 1:
                e, f = FLOAT_GEOMETRY[fmt]
                emax, bias = (1 << e) - 1, (1 << (e - 1)) - 1
                words = [(bias << f, bias << f), (emax << f, 0), (((emax - 1) << f) | 1,
                         (emax - 1) << f), (1, (bias - 1) << f)]
                rows_f = [[(a, b)[min(p, 1)] if p < 2 else 0 for p in range(c.DATA_INPUT_PORTS)]
                          for a, b in words]
                flags = [arithmetic(c.parameters, dict(fu=1, format=fmt), a, b)[1]
                         for a, b in words]
                expected = {4 + fmt: 4, 12: sum(x[6] for x in flags),
                            13: sum(x[5] for x in flags), 14: sum(x[4] for x in flags),
                            15: sum(x[3] for x in flags)}
                cases.append((dict(fu=1, format=fmt, _rows=rows_f), expected))
        for changes, expected in cases:
            changes = dict(changes)
            values = changes.pop('_rows', rows)
            source_b = 1 if c.DATA_INPUT_PORTS > 1 else s['immediate']
            ctx = self.context(source_a=0, source_b=source_b, immediates=2,
                               iterations=len(values), **changes)
            await self.setup_case(ctx)
            await self.traffic(ctx, values)
            for slot, count in expected.items():
                await self.debug(0xa0 + slot, expected=count)
        await self.debug(0xa0, owner=6, error=True, expected=0)
        self.coverage.hit('extended_counters')

    async def body(self):
        c, s = self.c, sources(self.c.parameters)
        mask = (1 << c.DATA_WIDTH) - 1
        # An uncongested constant mapping makes the exact latency observable
        # even in single-context and feature-disabled profiles.
        constant = self.context(source_a=s['immediate'], source_b=s['one'],
                                immediates=37, iterations=1)
        await self.setup_case(constant)
        await self.idle(20)
        await self.traffic(constant, [[0] * c.DATA_INPUT_PORTS])
        # Operand source cut: a context that names a removed source is rejected.
        for operand, key in ((0, 'source_a'), (1, 'source_b')):
            removed = [x for x in range(s['accumulator']) if not self.source_allowed(x, operand)]
            if removed:
                bad = dict(self.context(), **{key: removed[0]})
                await self.reset()
                response = await self.runtime(0)
                await self.provision(bad, error=True)
                self.coverage.hit('source_classes')
        # Every ALU operation, every external input and output, and fanout.
        for opcode in range(20 if c.SUPPORT_MINMAX else 18):
            port = opcode % c.DATA_INPUT_PORTS
            second = (port + 1) % c.DATA_INPUT_PORTS
            context = self.context(opcode=opcode, source_a=port, source_b=second,
                signed_a=opcode % 2, output_mask=1 << (opcode % c.DATA_OUTPUT_PORTS),
                write_rf=1, rf_write=opcode % c.RF_DEPTH, write_predicate=1,
                predicate_write=opcode % c.PREDICATE_DEPTH,
                predicate_output=int(9 <= opcode <= 14),
                write_bypass=int(c.BYPASS_PROFILE != 0 or c.FU_PROFILE == 2))
            if not self.op_allowed(context):
                # ALU operation cut: a removed opcode is rejected by validation.
                await self.reset()
                await self.runtime(0)
                await self.provision(context, error=True)
                continue
            await self.setup_case(context)
            values = [[(mask, 1, mask // 2, 0)[k] if p == port else (1, 0, c.DATA_WIDTH, mask)[k]
                       for p in range(c.DATA_INPUT_PORTS)] for k in range(4)]
            await self.traffic(context, values)
        context = self.context(opcode=0, source_a=0, source_b=s['one'],
            output_mask=(1 << c.DATA_OUTPUT_PORTS) - 1, write_rf=1,
            write_bypass=int(c.BYPASS_PROFILE != 0 or c.FU_PROFILE == 2))
        await self.setup_case(context)
        await self.traffic(context, [[n] * c.DATA_INPUT_PORTS for n in (1, 2, 3, 4)])
        self.coverage.hit('atomic_destinations')
        if c.parameters.get('SUPPORT_DEBUG', 1):
            count = c.parameters.get('PERFORMANCE_COUNTER_COUNT', 32)
            await self.debug(0x80, expected=4)
            if count > 1:
                await self.debug(0x81, expected=4)
            if count < 32:
                # Counter cut: a counter that does not exist answers an error and no data.
                await self.debug(0x80 + count, error=True, expected=0)
            await self.debug(0x80, owner=6, error=True, expected=0)
            if c.parameters.get('SUPPORT_PERFORMANCE_COUNTERS', 1):
                shell = c.parameters.get('SHELL_COUNTER_COUNT', 16)
                await self.debug(0x40)
                if shell < 16:
                    # Shell counter cut: a shell counter that does not exist answers an error.
                    await self.debug(0x40 + shell, error=True, expected=0)
        else:
            # Thin shell: debug answers every request with an error and no data.
            await self.debug(0x80, error=True, expected=0)
        self.coverage.hit('counters')
        for condition in (0, 1):
            ctx = self.context(opcode=15, source_a=0, source_b=s['immediate'],
                               immediates=97, select_condition=condition)
            if not self.op_allowed(ctx):
                break
            await self.setup_case(ctx)
            await self.traffic(ctx, [[n] * c.DATA_INPUT_PORTS for n in (2, 3, 5, 7)])
        if c.SUPPORT_SATURATION:
            for opcode in (0, 1):
                for signed_mode in (0, 1):
                    ctx = self.context(opcode=opcode, source_a=0, source_b=s['immediate'],
                        immediates=1, signed_a=signed_mode, saturate=1,
                        write_predicate=1, predicate_output=1, flag_select=6)
                    await self.setup_case(ctx)
                    await self.traffic(ctx, [[n] * c.DATA_INPUT_PORTS for n in
                        (0, mask, (1 << (c.DATA_WIDTH - 1)) - 1, 1 << (c.DATA_WIDTH - 1))])
            self.coverage.hit('saturation')
        # Prototype measurement: overflow trap precision (results that leave
        # after a trapping add) and the cycle distance from issue to the error.
        await self.trap_precision()
        # Explicit false modes consume tokens while suppressing local state.
        for mode, token in ((3, 0), (1, c.SUPPORT_PREDICATED_TOKEN)):
            context = self.context(predicate_mode=mode, false_token=token, write_rf=1,
                output_mask=(1 << c.DATA_OUTPUT_PORTS) - 1)
            await self.setup_case(context)
            await self.traffic(context, [[n] * c.DATA_INPUT_PORTS for n in range(4)],
                               predicates=[0, 1, 0, 1])
        # Reuse preserved architectural state across a safe context activation.
        if c.CONTEXT_DEPTH > 1:
            context = self.context(opcode=9, source_b=s['zero'], write_rf=1, rf_write=0,
                write_predicate=1, predicate_write=0, iterations=1,
                write_accumulator=int(c.FU_PROFILE == 2),
                write_bypass=int(c.BYPASS_PROFILE != 0 or c.FU_PROFILE == 2))
            await self.setup_case(context)
            await self.traffic(context, [[0] * c.DATA_INPUT_PORTS])
            candidates = [s['rf'], *range(s['immediate'], s['zero']), s['zero'], s['one']]
            if c.BYPASS_PROFILE != 0 or c.FU_PROFILE == 2: candidates.extend((s['bypass'], s['previous']))
            if c.FU_PROFILE == 2: candidates.append(s['accumulator'])
            if c.BYPASS_PROFILE == 2: candidates.append(s['predicate'])
            for index, source in enumerate(candidates):
                ctx = self.context(opcode=0, source_a=source, source_b=s['one'],
                    predicate_mode=2, predicate_read=0, immediates=19, iterations=2)
                if not self.fits(ctx):
                    continue
                cid = 1 if index % 2 == 0 else 0
                await self.provision(ctx, cid)
                response = await self.runtime(1, cid)
                assert not number(response['o_runtime_response_error'])
                await self.traffic(ctx, [[0] * c.DATA_INPUT_PORTS] * 2)
            # Spec 8.9.3: each context selects combinational or registered bypass.
            if c.REGISTER_BYPASS == 2 and (c.BYPASS_PROFILE != 0 or c.FU_PROFILE == 2):
                for index, registered in enumerate((1, 0, 1)):
                    ctx = self.context(opcode=0, source_a=s['bypass'], source_b=s['one'],
                        predicate_mode=2, predicate_read=0, iterations=2,
                        bypass_registered=registered)
                    cid = 1 if (len(candidates) + index) % 2 == 0 else 0
                    await self.provision(ctx, cid)
                    response = await self.runtime(1, cid)
                    assert not number(response['o_runtime_response_error'])
                    await self.traffic(ctx, [[0] * c.DATA_INPUT_PORTS] * 2)
            self.coverage.hit('source_classes')
        else:
            self.coverage.hit('source_classes')
            # The single-context profile has no preserved predicate bootstrap;
            # invalid local predicates correctly stall, and termination cancels it.
            ctx = self.context(predicate_mode=2)
            await self.setup_case(ctx)
            await self.idle(10)
            assert number(self.last['o_status_execution_state']) != 11
            self.coverage.hit('predicate_2')
        if c.FU_PROFILE:
            for fu in range(1, c.FU_PROFILE + 1):
                for sa, sb in ((0, 0), (1, 1), (1, 0), (0, 1)):
                    ctx = self.context(fu=fu, source_a=0,
                        source_b=1 if c.DATA_INPUT_PORTS > 1 else s['immediate'],
                        source_c=s['one'] if fu == 2 else s['zero'],
                        signed_a=sa, signed_b=sb, immediates=3,
                        write_accumulator=int(fu == 2),
                        saturate=int(fu == 2 and c.SUPPORT_SATURATION))
                    await self.setup_case(ctx)
                    narrow = c.MULTIPLY_OPERAND_WIDTH
                    av = mask if sa else (1 << narrow) - 1
                    bv = mask if sb else min(3, (1 << narrow) - 1)
                    vals = [[av if p == 0 else bv for p in range(c.DATA_INPUT_PORTS)]] * 4
                    await self.traffic(ctx, vals)
                    assert not number(self.last['o_status_error']), self.last
            self.coverage.hit('signed_multiply')
            if c.REQUIRE_CANONICAL_NARROW:
                ctx = self.context(fu=1, source_b=s['one'], iterations=1)
                await self.setup_case(ctx)
                await self.traffic(ctx, [[1 << c.MULTIPLY_OPERAND_WIDTH] * c.DATA_INPUT_PORTS], expected_error=66)
                assert number(self.last['o_status_error_code']) == 66, self.last
                self.coverage.hit('canonical_rejection')
            else:
                self.coverage.hit('canonical_rejection')
        if c.EXTENSION_PROFILE:
            await self.extension_cases(s, mask)
        if c.SUPPORTED_FORMATS != 1:
            await self.format_cases(s)
        if c.EXTENDED_COUNTERS:
            await self.extended_counter_cases(s)
        if c.FU_PROFILE == 2:
            ctx = self.context(fu=2, source_a=0, source_b=s['one'],
                source_c=s['accumulator'], clear_accumulator=1, write_accumulator=1)
            await self.setup_case(ctx)
            await self.traffic(ctx, [[n] * c.DATA_INPUT_PORTS for n in (1, 2, 3, 4)])
            self.coverage.hit('accumulator_feedback')
            if c.CONTEXT_DEPTH > 1:
                incompatible = self.context(fu=2, source_a=0, source_b=s['one'],
                    source_c=s['accumulator'], signed_a=1, required_accumulator=1)
                await self.provision(incompatible, 1, activate=False, error=True)
                self.coverage.hit('accumulator_type_rejection')
        if c.DATA_WIDTH > 256 and c.CONTEXT_DEPTH > 1:
            writer = self.context(opcode=16, write_rf=1, iterations=1)
            await self.setup_case(writer)
            await self.traffic(writer, [[1 << (c.DATA_WIDTH - 1)] * c.DATA_INPUT_PORTS])
            reader = self.context(opcode=0, source_a=s['rf'], source_b=s['zero'], iterations=1)
            await self.provision(reader, 1)
            await self.runtime(1, 1)
            await self.traffic(reader, [[0] * c.DATA_INPUT_PORTS])
            self.coverage.hit('striped_rf')
        # Body validation rejects disabled FUs, bad resources and reserved fields.
        # Without the extension FU, fu 3 is rejected; with it, its reserved opcodes are.
        rejected_fu = dict(fu=3) if not c.EXTENSION_PROFILE else dict(fu=3, opcode=12)
        for changes in (dict(schema=2), rejected_fu, dict(required_rf=1, invalidate_rf=1), dict(rf_read_a=c.RF_DEPTH)
                        if c.RF_DEPTH & (c.RF_DEPTH - 1) else dict(flag_select=7, schema=0)):
            await self.reset()
            await self.runtime(0)
            await self.provision(self.context(**changes), activate=False, error=True)
        if c.RF_ORGANIZATION == 1 and c.RF_DEPTH > c.RF_BANKS:
            # Spec 8.4.2: a banked RF rejects two different entries of one bank
            # and accepts reads from different banks or of the same entry.
            for a, b, error in ((0, c.RF_BANKS, True), (0, 0, False),
                                (0, 1 if c.RF_BANKS > 1 else 0, False)):
                await self.reset()
                await self.runtime(0)
                await self.provision(self.context(source_a=s['rf'], source_b=s['rf'] + 1,
                    rf_read_a=a, rf_read_b=b), activate=False, error=error)
            self.coverage.hit('rf_bank_conflict')
        await self.reset()
        await self.runtime(0)
        response = await self.cfg(5, owner=6)
        assert number(response['o_cfg_response_error'])
        self.coverage.hit('ownership_rejection')
        # RDU priming at the largest generated capacity, with one required input.
        if c.SYNC_PROFILE == 1:
            delay = rdu_capacity(c, 0)
            ctx = self.context(opcode=16, delays=delay)
            await self.setup_case(ctx)
            await self.traffic(ctx, [[n] * c.DATA_INPUT_PORTS for n in range(4)])
            self.coverage.hit('rdu_delay')
        # Spec 8.10.1: a delay above its operand's allocation is rejected, and
        # every operand can use its whole allocation at the same time.
        if c.SYNC_PROFILE == 1 and c.parameters.get('RDU_ALLOCATION', 0):
            dw = max(1, c.RDU_TOTAL_DELAY_ENTRIES.bit_length())
            for p in range(c.DATA_INPUT_PORTS):
                if rdu_capacity(c, p) + 1 < 1 << dw:
                    await self.reset()
                    await self.runtime(0)
                    await self.provision(self.context(opcode=16,
                        delays=(rdu_capacity(c, p) + 1) << (p * dw)), activate=False, error=True)
            full = sum(rdu_capacity(c, p) << (p * dw) for p in range(c.DATA_INPUT_PORTS))
            ctx = self.context(opcode=16, delays=full)
            await self.setup_case(ctx)
            await self.traffic(ctx, [[n] * c.DATA_INPUT_PORTS for n in range(4)])
            self.coverage.hit('rdu_allocation')
        # Repeated spatial mapping with stable producer and independent output stalls.
        ctx = self.context(opcode=0, source_b=s['one'], iterations=0, terminal=0,
                           output_mask=(1 << c.DATA_OUTPUT_PORTS) - 1)
        await self.setup_case(ctx)
        metadata = number(self.last['o_status_context_version']) << c.aliases['CI']
        pending = None
        for random_tick in range(c.random_cycles):
            if pending is None and self.rng.random() < .8:
                pending = self.rng.getrandbits(c.DATA_WIDTH)
            scheduled = self.c.parameters['INPUT_ELASTIC_MASK'] != (1 << c.DATA_INPUT_PORTS) - 1
            offered = pending is not None and (not scheduled or random_tick % 40 == 8)
            item = await self.cycle('random', i_data_in_valid=int(offered),
                i_data_in_payload=pending or 0, i_data_in_metadata=metadata,
                i_data_out_ready=self.rng.getrandbits(c.DATA_OUTPUT_PORTS))
            if offered and number(item.edges['core']['o_data_in_ready']) & 1:
                pending = None
        self.coverage.random_cycles = c.random_cycles
        await self.idle(2)
        response = await self.runtime(2)
        assert not number(response['o_runtime_response_error']), response
        response = await self.runtime(3)
        assert not number(response['o_runtime_response_error']), response
        self.coverage.hit('suspend_resume')
        response = await self.runtime(5)
        assert not number(response['o_runtime_response_error'])
        self.coverage.hit('terminate')
        # Unknown reset pauses a live operation without impersonating reset.
        await self.setup_case(ctx)
        metadata = number(self.last['o_status_context_version']) << c.aliases['CI']
        await self.cycle('before_unknown_reset', i_data_in_valid=1, i_data_in_payload=13 & mask,
            i_data_in_metadata=metadata, i_data_out_ready=0)
        await self.idle(2, i_data_out_ready=0)
        await self.cycle('unknown_reset', i_rstb='x', i_data_out_ready=0)
        assert number(self.last['o_data_in_ready']) == 0
        assert number(self.last['o_data_out_valid']) == 0
        await self.idle(25)
        assert number(self.last['o_status_owner_id']) == 5
        assert not number(self.last['o_status_fatal_error'])
        self.coverage.hit('unknown_reset')
        await self.reset()
        # Pending owned transport is explicitly discarded by reset.
        await self.setup_case(ctx)
        metadata = number(self.last['o_status_context_version']) << c.aliases['CI']
        for pending_tick in range(6):
            await self.cycle('pending_reset', i_data_in_valid=int(pending_tick == 0),
                i_data_in_payload=11 & mask,
                i_data_in_metadata=metadata, i_data_out_ready=0)
        await self.cycle('clock_stopped', core_edge=False, i_data_out_ready=0)
        await self.reset()
        self.coverage.hit('reset_pending')
        if c.SUPPORT_SPATIAL_TEMPORAL and c.CONTEXT_DEPTH > 1:
            ctx0 = self.context(source_a=s['immediate'], source_b=s['one'],
                immediates=5, iterations=3, advance_mode=1, next_context=1, terminal=0)
            ctx1 = self.context(source_a=s['immediate'], source_b=s['one'],
                immediates=7, iterations=2)
            await self.runtime(0)
            await self.provision(ctx1, 1, activate=False)
            await self.provision(ctx0)
            response = await self.runtime(1)
            assert not number(response['o_runtime_response_error'])
            for _ in range(200):
                await self.cycle('temporal')
                if number(self.last['o_status_execution_state']) == 11: break
            else: raise AssertionError('Temporal contexts did not complete')
            assert number(self.last['o_status_active_context']) == 1
            self.coverage.hit('temporal')
        if c.SUPPORT_SPATIAL_TEMPORAL and c.CONTEXT_DEPTH >= 4 and c.RF_DEPTH >= 2:
            # Back-to-back contexts read different RF entries through one port:
            # a synchronous-read RF (spec 8.4.2) must settle before issuing.
            await self.reset()
            await self.runtime(0)
            chain = (
                self.context(source_a=s['immediate'], immediates=5, iterations=1, write_rf=1,
                    rf_write=0, advance_mode=1, next_context=1, terminal=0),
                self.context(source_a=s['immediate'], immediates=9, iterations=1, write_rf=1,
                    rf_write=1, advance_mode=1, next_context=2, terminal=0),
                self.context(source_a=s['rf'], rf_read_a=0, iterations=2, advance_mode=1,
                    next_context=3, terminal=0),
                self.context(source_a=s['rf'], rf_read_a=1, iterations=2))
            for cid in (3, 2, 1):
                await self.provision(chain[cid], cid, activate=False)
            await self.provision(chain[0])
            response = await self.runtime(1)
            assert not number(response['o_runtime_response_error'])
            for _ in range(300):
                await self.cycle('rf_context_switch')
                if number(self.last['o_status_execution_state']) == 11: break
            else: raise AssertionError('RF context chain did not complete')
            assert number(self.last['o_status_active_context']) == 3
            self.coverage.hit('rf_context_switch_read')
        if c.SUPPORT_SPATIAL_TEMPORAL and c.CONTEXT_DEPTH > 1:
            for mode in (2, 3):
                await self.reset()
                await self.runtime(0)
                first = self.context(opcode=9, source_a=s['one'], source_b=s['one'],
                    iterations=1, terminal=0, advance_mode=mode, next_context=1)
                last = self.context(source_a=s['immediate'], immediates=31, iterations=1)
                await self.provision(last, 1, activate=False)
                await self.provision(first)
                response = await self.runtime(1)
                assert not number(response['o_runtime_response_error'])
                event_sent = mode != 3
                for _ in range(160):
                    event = 7 | (3 << (c.aliases['CI'] + 3))
                    item = await self.cycle('context_condition', i_event_in_valid=int(not event_sent),
                        i_event_in_payload=event)
                    if number(item.edges['core']['o_event_in_ready']) & 1:
                        event_sent = True
                    if number(self.last['o_status_execution_state']) == 11: break
                else: raise AssertionError(f'Context advance mode {mode} did not complete')
                assert number(self.last['o_status_active_context']) == 1
            self.coverage.hit('conditional_temporal')
        if c.SUPPORT_RETENTION:
            ctx = self.context(opcode=0, source_b=s['one'], write_rf=1, iterations=1)
            await self.setup_case(ctx)
            await self.traffic(ctx, [[7] * c.DATA_INPUT_PORTS])
            await self.power(3)
            assert number(self.last['o_status_power_state']) == 3
            await self.power(0)
            reader = self.context(source_a=s['rf'], source_b=s['one'], iterations=2)
            await self.provision(reader, 1)
            response = await self.runtime(1, 1)
            assert not number(response['o_runtime_response_error'])
            await self.traffic(reader, [[0] * c.DATA_INPUT_PORTS] * 2)
            self.coverage.hit('retention')
            await self.power(4)
            assert number(self.last['o_status_power_state']) == 4
            await self.power(0)
            self.coverage.hit('power_off')
        # A corrupted active image must fail closed even after validation.
        active = self.context(source_a=s['immediate'], immediates=8, iterations=0, terminal=0)
        await self.setup_case(active)
        await self.idle(12)
        await self.cycle('runtime_context_fault', fault=('context', 0, 1))
        await self.idle(8)
        assert number(self.last['o_status_error_code']) == 64
        self.coverage.hit('runtime_context_rejection')
        await self.reset(fault=('release', 0, 0))
        # Invalid RF state is a static source error or an elastic wait.
        ctx = self.context(source_a=s['rf'], source_b=s['one'])
        if self.fits(ctx):
            await self.setup_case(ctx)
            await self.idle(12)
            if c.SYNC_PROFILE == 2:
                assert not number(self.last['o_status_error'])
                assert not number(self.last['o_data_out_valid'])
            else:
                assert number(self.last['o_status_error_code']) == 65
        else:
            # Operand source cut without register file reads: the case cannot exist.
            await self.reset()
            await self.runtime(0)
            await self.provision(ctx, error=True)
        self.coverage.hit('invalid_local_source')
        if c.CONTROL_PROTECTION or c.RF_PROTECTION:
            ctx = self.context(source_a=s['immediate'], immediates=8, iterations=0, terminal=0)
            await self.setup_case(ctx)
            await self.idle(15)
            protection = c.CONTROL_PROTECTION or c.RF_PROTECTION
            if c.CONTROL_PROTECTION:
                await self.cycle('fault', fault=('control', 0, 3 if protection == 2 else 1))
            else:
                # Populate RF then use its protected word under a second context.
                ctx = self.context(source_a=s['immediate'], immediates=3, write_rf=1, iterations=1)
                await self.setup_case(ctx)
                await self.traffic(ctx, [[0] * c.DATA_INPUT_PORTS])
                if c.CONTEXT_DEPTH > 1:
                    reader = self.context(source_a=s['rf'], iterations=0, terminal=0)
                    await self.provision(reader, 1)
                    await self.cycle('rf_fault', fault=('rf', 0, 3 if protection == 2 else 1))
                    await self.runtime(1, 1)
            await self.idle(12)
            assert number(self.last['o_status_fatal_error']), self.last
            self.coverage.hit('fault_containment')
            await self.reset(fault=('release', 0, 0))
        if c.SYNC_PROFILE == 1:
            # Spec 8.15: a flipped RDU stage validity breaks the token count.
            ctx = self.context(source_a=s['immediate'], immediates=8, iterations=0, terminal=0)
            await self.setup_case(ctx)
            await self.idle(15)
            await self.cycle('rdu_fault', fault=('rdu', 0, 1))
            await self.idle(12)
            assert number(self.last['o_status_fatal_error']), self.last
            self.coverage.hit('rdu_integrity')
            await self.reset(fault=('release', 0, 0))
        await self.reset()
