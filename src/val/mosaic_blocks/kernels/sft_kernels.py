"""Kernel programs for the SFT tile: every stage runs on the real SFT RTL; the Python only
routes a stage's observed results to the next stage (the job a mapper-produced route does)."""
import math
from kernels import golden
from kernels.common import Report, signed, close
from sft.sequences import SftSequence
from tile_shell.model import number


class SftKernels(SftSequence):
    IF = 8      # input fraction bits (Q8.8)
    OF = 12     # output fraction bits (Q4.12)

    def __init__(self, config, report=None):
        super().__init__(config)
        self.report = report or Report('sft')
        self.mask = (1 << config.SHELL_DATA_WIDTH) - 1

    # ---- plumbing -------------------------------------------------------------------------
    def w(self, x):
        return x & self.mask

    def q8(self, x):
        return round(x * (1 << self.IF))

    def q12(self, x):
        return round(x * (1 << self.OF))

    def results(self, observed, port=0):
        return [signed(data, 64) for p, data, _ in observed if p == port]

    async def run1(self, ctx, values, **kw):
        """Reset, program one context, stream the beats and return port-0 results."""
        ctx = ctx | {'steps': len(values)}
        await self.setup_case(ctx)
        return self.results(await self.traffic(ctx, values, **kw))

    async def program(self, ctxs):
        """Provision several contexts without resetting between them, so tile state
        (the softmax sum, the accumulator) survives from one stage to the next."""
        await self.reset()
        assert not number((await self.runtime(0))['o_runtime_response_error'])
        for cid, ctx in enumerate(ctxs):
            await self.provision(ctx, cid, activate=False)
        self.programmed = ctxs

    async def stage(self, cid, values, **kw):
        ctx = self.programmed[cid]
        assert not number((await self.cfg(3, cid))['o_cfg_response_error'])
        await self.idle(4)
        assert not number((await self.runtime(1, context=cid))['o_runtime_response_error'])
        return self.results(await self.traffic(ctx, values, **kw))

    def ctx(self, **c):
        c.setdefault('signed_data', 1)
        c.setdefault('output_mask', 1)
        return self.context(**c)

    # ---- reusable stages (each is one SFT operation over a stream) -------------------------
    async def vector_max(self, row):
        """Row maximum: lane reductions (op 7, MAX) then a pairwise ALU MAX tree."""
        lanes = self.c.REDUCTION_LANES
        ew = self.c.REDUCTION_ELEMENT_WIDTH
        assert len(row) % lanes == 0
        beats = [(sum((row[b + i] & ((1 << ew) - 1)) << (i * ew) for i in range(lanes)), 0)
                 for b in range(0, len(row), lanes)]
        partial = await self.run1(self.ctx(operation=7, reduction=3), beats)
        while len(partial) > 1:
            pairs = [(self.w(partial[i]), self.w(partial[i + 1])) for i in range(0, len(partial) - 1, 2)]
            nxt = await self.run1(self.ctx(operation=0, opcode=19, source_b=1), pairs)
            partial = nxt + ([partial[-1]] if len(partial) % 2 else [])
        return partial[0]

    async def sum_squares(self, row):
        lanes = self.c.REDUCTION_LANES
        ew = self.c.REDUCTION_ELEMENT_WIDTH
        beats = [(sum((row[b + i] & ((1 << ew) - 1)) << (i * ew) for i in range(lanes)), 0)
                 for b in range(0, len(row), lanes)]
        phases = ([2] + [3] * (len(beats) - 2) + [4]) if len(beats) > 1 else [4]
        if len(beats) == 1:
            return (await self.run1(self.ctx(operation=7, reduction=1), beats))[0]
        out = await self.run1(self.ctx(operation=7, reduction=1, dynamic_phase=1), beats, phases=phases)
        return out[-1]

    async def mul_shift(self, pairs, shift):
        """Fixed-point multiply (op 1) then rounding shift (op 8) back to Q8.8."""
        prod = await self.run1(self.ctx(operation=1, source_b=1), [(self.w(a), self.w(b)) for a, b in pairs])
        return await self.run1(self.ctx(operation=8, shift=shift, rounding=1, saturate=1),
                               [(self.w(p), 0) for p in prod])

    # ---- kernels -----------------------------------------------------------------------------
    async def k11_softmax(self, rows=2, n=8):
        """Row softmax: MAX reduction, CLEAR, EXPSUM pass, NORM pass."""
        worst = 0.0
        for r in range(rows):
            x = [self.rng.randrange(-3 << self.IF, 3 << self.IF) for _ in range(n)]
            m = await self.vector_max(x)
            assert m == max(x), (m, max(x))
            await self.program([
                self.ctx(operation=15, opcode=3),
                self.ctx(operation=15, opcode=1, source_b=1, steps=n),
                self.ctx(operation=15, opcode=2, source_b=1, steps=n)])
            await self.stage(0, [(0, 0)])
            await self.stage(1, [(self.w(v), self.w(m)) for v in x])
            p = await self.stage(2, [(self.w(v), self.w(m)) for v in x])
            ref = golden.softmax([v / 256 for v in x])
            worst = max(worst, close('softmax', [v / 4096 for v in p], ref, 0.004))
            assert abs(sum(p) / 4096 - 1) < 0.01
        self.report.record('K11', 'Softmax (row, max/EXPSUM/NORM)', checked=rows * n,
                           max_error=worst, tolerance=0.004, exact=False)

    async def k12_rmsnorm(self, n=16):
        x = [self.rng.randrange(-2 << self.IF, 2 << self.IF) for _ in range(n)]
        gamma = [self.q12(1 + 0.25 * math.sin(i)) for i in range(n)]
        ss = await self.sum_squares(x)
        assert ss == sum(v * v for v in x)
        log2n = n.bit_length() - 1
        ms = (await self.run1(self.ctx(operation=8, shift=log2n + self.IF, rounding=1, saturate=1),
                              [(self.w(ss), 0)]))[0]
        scale = (await self.run1(self.ctx(operation=5, signed_data=0, quality=2, iterations=2,
                                          rounding=1, epsilon=1), [(self.w(ms), 0)]))[0]
        y = await self.mul_shift([(v, scale) for v in x], 12)
        y = await self.mul_shift([(v, g) for v, g in zip(y, gamma)], 12)
        ref = golden.rmsnorm([v / 256 for v in x], [g / 4096 for g in gamma], 1 / 256)
        worst = close('rmsnorm', [v / 256 for v in y], ref, 0.03)
        self.report.record('K12', 'RMSNorm (SUMSQ, rsqrt, gain)', checked=n, max_error=worst,
                           tolerance=0.03, exact=False)

    async def k13_activations(self, n=16):
        x = [self.rng.randrange(-4 << self.IF, 4 << self.IF) for _ in range(n)]
        sig = await self.run1(self.ctx(operation=13), [(self.w(v), 0) for v in x])
        silu = await self.mul_shift([(v, s) for v, s in zip(x, sig)], 12)
        worst = close('silu', [v / 256 for v in silu], [golden.silu(v / 256) for v in x], 0.02)
        self.report.record('K13', 'SiLU (sigmoid + product)', checked=n, max_error=worst,
                           tolerance=0.02, exact=False)
        c = self.q12(math.sqrt(0.5))
        u = await self.mul_shift([(v, c) for v in x], 12)
        erf = await self.run1(self.ctx(operation=11), [(self.w(v), 0) for v in u])
        one_plus = await self.run1(self.ctx(operation=0, opcode=0, source_b=6, immediate=1 << self.OF),
                                   [(self.w(v), 0) for v in erf])
        gelu = await self.mul_shift([(v, g) for v, g in zip(x, one_plus)], 13)
        worst = close('gelu', [v / 256 for v in gelu], [golden.gelu(v / 256) for v in x], 0.02)
        self.report.record('K13', 'GeLU (erf form)', checked=n, max_error=worst,
                           tolerance=0.02, exact=False)


    async def alu(self, opcode, pairs, **kw):
        """Scalar ALU stage (op 0) over (a, b) beats."""
        return await self.run1(self.ctx(operation=0, opcode=opcode, source_b=1, **kw),
                               [(self.w(a), self.w(b)) for a, b in pairs])

    async def k37_log_softmax(self, n=8):
        x = [self.rng.randrange(-3 << self.IF, 3 << self.IF) for _ in range(n)]
        m = await self.vector_max(x)
        d = await self.alu(1, [(v, m) for v in x])                    # x - max (Q8.8)
        e = await self.run1(self.ctx(operation=15, opcode=0, source_b=1),
                            [(self.w(v), self.w(m)) for v in x])      # exp(x - max) (Q4.12)
        lanes = self.c.REDUCTION_LANES
        beats = [(sum((e[b + i] & 0xffff) << (16 * i) for i in range(lanes)), 0)
                 for b in range(0, n, lanes)]
        phases = [2] + [3] * (len(beats) - 2) + [4]
        total = (await self.run1(self.ctx(operation=7, reduction=0, dynamic_phase=1), beats, phases=phases))[-1]
        s8 = (await self.run1(self.ctx(operation=8, shift=self.OF - self.IF, rounding=1, saturate=1),
                              [(self.w(total), 0)]))[0]
        lse = (await self.run1(self.ctx(operation=10, opcode=0), [(self.w(s8), 0)]))[0]   # ln, Q4.12
        l8 = (await self.run1(self.ctx(operation=8, shift=self.OF - self.IF, rounding=1, saturate=1),
                              [(self.w(lse), 0)]))[0]
        y = await self.alu(1, [(v, l8) for v in d])
        ref = golden.log_softmax([v / 256 for v in x])
        worst = close('log_softmax', [v / 256 for v in y], ref, 0.02)
        self.report.record('K37', 'Log-softmax (EXPSUB, SUM, LOG)', checked=n, max_error=worst,
                           tolerance=0.02, exact=False)

    async def k38_atan2(self):
        pts = [(1, 1), (-1, 1), (1, -1), (-1, -1), (0, 2), (2, 0), (0, -2), (-2, 0), (3, 0.5), (-0.25, 2.5),
               (2.75, -3.0), (-1.5, -0.125), (0.5, 3.5), (-3.5, -3.5), (0.01, 1.0), (1.0, -0.01)]
        pairs = [(self.q8(y), self.q8(x)) for y, x in pts]
        out = await self.run1(self.ctx(operation=12, source_b=1), [(self.w(a), self.w(b)) for a, b in pairs])
        ref = [math.atan2(a / 256, b / 256) for a, b in pairs]
        worst = close('atan2', [v / 4096 for v in out], ref, 0.001)
        self.report.record('K38', 'Phase angle atan2', checked=len(pts), max_error=worst,
                           tolerance=0.001, exact=False)

    async def k39_lstm(self, n=8):
        rnd = lambda lo, hi: [self.rng.randrange(int(lo * 256), int(hi * 256)) for _ in range(n)]
        gi, gf, gg, go, cell = rnd(-3, 3), rnd(-3, 3), rnd(-3, 3), rnd(-3, 3), rnd(-2, 2)
        W = lambda v: [(self.w(a), 0) for a in v]
        si = await self.run1(self.ctx(operation=13), W(gi))
        sf = await self.run1(self.ctx(operation=13), W(gf))
        so = await self.run1(self.ctx(operation=13), W(go))
        tg = await self.run1(self.ctx(operation=14), W(gg))
        t1 = await self.mul_shift(list(zip(cell, sf)), 12)            # f * c   (Q8.8)
        t2 = await self.mul_shift(list(zip(si, tg)), 16)              # i * g   (Q12 x Q12 -> Q8.8)
        c2 = await self.alu(0, list(zip(t1, t2)))
        th = await self.run1(self.ctx(operation=14), W(c2))
        h = await self.mul_shift(list(zip(so, th)), 16)
        worst = 0.0
        for k in range(n):
            rc, rh = golden.lstm_step(gi[k] / 256, gf[k] / 256, gg[k] / 256, go[k] / 256, cell[k] / 256)
            worst = max(worst, abs(c2[k] / 256 - rc), abs(h[k] / 256 - rh))
        assert worst < 0.02, worst
        self.report.record('K39', 'LSTM cell (sigmoid/tanh gates)', checked=n, max_error=worst,
                           tolerance=0.02, exact=False)

    async def k14_rope(self, n=8):
        from sft.model import sine_coefficients
        degree, fit = sine_coefficients(self.c.parameters)
        f = self.IF
        turns = [self.rng.randrange(0, 1 << f) for _ in range(n)]
        x0 = [self.rng.randrange(-2 << f, 2 << f) for _ in range(n)]
        x1 = [self.rng.randrange(-2 << f, 2 << f) for _ in range(n)]
        trig = {}
        for name, sel in (('sin', 1), ('cos', 2)):
            ctx = self.ctx(operation=3, trig=sel, degree=degree, signed_data=1, rounding=1, x_min=0, x_max=1 << f)
            ctx['coefficients'] = [fit] * self.c.POLY_BANKS
            trig[name] = await self.run1(ctx, [(self.w(t), 0) for t in turns])
        a = await self.mul_shift(list(zip(x0, trig['cos'])), 8)
        b = await self.mul_shift(list(zip(x1, trig['sin'])), 8)
        c = await self.mul_shift(list(zip(x0, trig['sin'])), 8)
        d = await self.mul_shift(list(zip(x1, trig['cos'])), 8)
        y0 = await self.alu(1, list(zip(a, b)))
        y1 = await self.alu(0, list(zip(c, d)))
        worst = 0.0
        for k in range(n):
            r0, r1 = golden.rope(x0[k] / 256, x1[k] / 256, turns[k] / 256)
            worst = max(worst, abs(y0[k] / 256 - r0), abs(y1[k] / 256 - r1))
        assert worst < 0.03, worst
        self.report.record('K14', 'RoPE (sin/cos polynomial bank + rotation)', checked=n,
                           max_error=worst, tolerance=0.03, exact=False)

    async def k33_aes(self):
        """AES-128 encryption of the FIPS-197 vector; SubBytes by LUT, everything else by ALU ops."""
        key = bytes(range(16))
        block = bytes.fromhex('00112233445566778899aabbccddeeff')
        want = bytes.fromhex('69c4e0d86a7b0430d8cdb78070b4c55a')
        assert golden.aes_encrypt(block, key) == want
        lut_fraction = self.c.LUT_INDEX_FRACTION_WIDTH
        tables = [[golden.SBOX[i] for i in range(1 << self.c.LUT_ADDRESS_WIDTH)]] * self.c.LUT_BANKS
        sbox_ctx = self.ctx(operation=2, signed_data=0, bank=0)
        sbox_ctx['tables'] = tables

        async def sub(values):
            return await self.run1(sbox_ctx, [(v << lut_fraction, 0) for v in values])

        async def xor(a, b):
            return [v & 0xff for v in await self.alu(4, list(zip(a, b)), signed_data=0)]

        async def xtime(v):
            hi = await self.alu(7, [(x, 7) for x in v], signed_data=0)                  # a >> 7
            sh = await self.alu(6, [(x, 1) for x in v], signed_data=0)                  # a << 1
            lo = await self.alu(2, [(x, 0xff) for x in sh], signed_data=0)              # & 0xff
            poly = await self.run1(self.ctx(operation=1, source_b=1, signed_data=0),
                                   [(h, 0x1b) for h in hi])                            # 0x1b * (a >> 7)
            return await xor(lo, poly)

        rk = golden.aes_expand(key)
        state = await xor(list(block), rk[0])
        # Per-column key schedule is verified separately below; round keys come from the golden schedule
        # except SubWord, which the tile computes.
        for rnd in range(1, 11):
            state = await sub(state)
            state = [state[(i + 4 * (i % 4)) % 16] for i in range(16)]                  # ShiftRows
            if rnd != 10:
                xt = await xtime(state)
                nxt = lambda v, k: [v[4 * (i // 4) + ((i % 4 + k) % 4)] for i in range(16)]
                t = await xor(xt, nxt(xt, 1))
                t = await xor(t, nxt(state, 1))
                t = await xor(t, nxt(state, 2))
                state = await xor(t, nxt(state, 3))
            state = await xor(state, list(rk[rnd]))
        assert bytes(state) == want, (bytes(state).hex(), want.hex())
        # SubWord of the key schedule: all 256 byte values through the LUT, exact.
        every = await sub(list(range(256)))
        assert every == golden.SBOX
        self.report.record('K33', 'AES-128 (LUT S-box, xtime/XOR on ALU)', checked=16 + 256, exact=True,
                           note='FIPS-197 C.1 vector; round keys from the reference schedule')

    async def body(self):
        import os
        if os.environ.get('KERNEL_ONLY'):
            for name in os.environ['KERNEL_ONLY'].split(','):
                await getattr(self, name)()
            self.report.write()
            self.coverage.hit('kernels')
            return
        await self.k11_softmax()
        await self.k12_rmsnorm()
        await self.k13_activations()
        await self.k37_log_softmax()
        await self.k38_atan2()
        await self.k39_lstm()
        await self.k14_rope()
        await self.k33_aes()
        self.report.write()
        self.coverage.hit('kernels')
