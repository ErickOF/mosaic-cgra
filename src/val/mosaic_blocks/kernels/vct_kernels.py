"""Kernel programs for the VCT tile (INT8 profile). Each stage is a mapping that runs on the real
VCT RTL; the Python only routes stage results to the next stage, as a mapper's routes would."""
import math
from kernels import golden
from kernels.common import Report, signed
from vct.model import payload, sources
from vct.sequences import VctSequence
from vct.scoreboard import VctScoreboard
from bct.scoreboard import number


class KernelVctScoreboard(VctScoreboard):
    """Same independent checks as the tile suite, plus a record of the accepted output beats."""

    def write(self, obs):
        super().write(obs)
        if obs.domain != 'core':
            return
        p = {n: number(v) for n, v in obs.ports.items()}
        cfg = self.c
        if p['i_rstb'] == 0 or p['o_status_execution_state'] == 0:
            return
        for port in range(cfg.DATA_OUTPUT_PORTS):
            ready = p['i_data_out_ready']
            if ready is None:
                ready = int(obs.ports['i_data_out_ready'].lower().replace('x', '0').replace('z', '0'), 2)
            if p['o_data_out_valid'] >> port & 1 and ready >> port & 1:
                data = p['o_data_out_payload'] >> (port * cfg.DATA_WIDTH) & ((1 << cfg.DATA_WIDTH) - 1)
                self.active.setdefault('observed', []).append((port, data))


class VctKernels(VctSequence):
    def __init__(self, config, report=None):
        super().__init__(config)
        self.report = report or Report('vct')
        c = config
        self.L, self.E, self.A = c.NUM_LANES, c.ELEMENT_WIDTH, c.ACC_WIDTH
        self.src = sources(c.parameters)

    # ---- plumbing -------------------------------------------------------------------------------
    def pk(self, values, width=None):
        return payload(values, width or self.E)

    def lanes(self, word, width, count=None, signed_=True):
        count = count or self.L
        out = [(word >> (i * width)) & ((1 << width) - 1) for i in range(count)]
        return [signed(v, width) for v in out] if signed_ else out

    async def run(self, ctx, beats, **kw):
        """Reset, program one context, stream the beats; returns port-0 output words."""
        ctx = self.context(**ctx) | {'iterations': len(beats)}
        padded = [list(b) + [0] * (self.c.DATA_INPUT_PORTS - len(b)) for b in beats]
        await self.setup_case(ctx)
        self.active['observed'] = []
        await self.traffic(ctx, padded, **kw)
        return [d for p, d in self.active['observed'] if p == 0]

    # ---- reusable stages ---------------------------------------------------------------------
    async def matvec(self, A, x):
        """y = A x for int8 A (rows x n) and x (n): lanes are four output rows, one beat per k,
        MAC accumulating in the tile's vector accumulator (cleared at activation)."""
        L, E, Aw = self.L, self.E, self.A
        n = len(x)
        y = []
        for r0 in range(0, len(A), L):
            rows = A[r0:r0 + L] + [[0] * n] * (L - len(A[r0:r0 + L]))
            beats = [(self.pk([rows[i][k] for i in range(L)]), self.pk([x[k]] * L)) for k in range(n)]
            ctx = dict(fu=0, opcode=21, signed_mode=1, source_a=0, source_b=1,
                       source_c=self.src['vacc'], format_c=2, result_format=2, write_vacc=1,
                       vacc_write=0, clear_vacc=(1 << L) - 1)
            out = await self.run(ctx, beats)
            y += self.lanes(out[-1], Aw)
        return y[:len(A)]

    async def dot_row(self, a, b):
        """One dot product with the DOT FU accumulating into the scalar accumulator."""
        L = self.L
        n = -(-len(a) // L) * L
        a, b = list(a) + [0] * (n - len(a)), list(b) + [0] * (n - len(b))
        beats = [(self.pk(a[k:k + L]), self.pk(b[k:k + L])) for k in range(0, n, L)]
        ctx = dict(fu=2, opcode=0, signed_mode=1, result_format=4, accumulate=1,
                   source_c=self.src['sacc'], format_c=4, clear_sacc=1, write_sacc=1)
        out = await self.run(ctx, beats)
        return signed(out[-1], self.A)

    async def requant(self, accs, scale, shift, zero, signed_=1):
        """FU 7: ((acc * scale + 2^(shift-1)) >> shift) + zero, per lane, saturated to the element."""
        L, E, A = self.L, self.E, self.A
        pad = -len(accs) % L
        accs = list(accs) + [0] * pad
        scale = list(scale) + [0] * (len(accs) - len(scale))
        beats = [(self.pk(accs[k:k + L], A), self.pk(scale[k:k + L], E)) for k in range(0, len(accs), L)]
        z = zero if isinstance(zero, list) else [zero] * L
        out = await self.run(dict(fu=7, opcode=shift, format_a=2, format_b=0, result_format=0,
                                  signed_mode=signed_, saturate=1,
                                  source_b=1, immediate=self.pk(z)), beats)
        res = []
        for w in out:
            res += self.lanes(w, E, signed_=bool(signed_))
        return res[:len(accs) - pad]

    @staticmethod
    def req_golden(acc, scale, shift, zero, lo=-128, hi=127):
        y = ((acc * scale + ((1 << (shift - 1)) if shift else 0)) >> shift) + zero
        return max(lo, min(hi, y))

    def rnd(self, n, lo=-128, hi=127):
        return [self.rng.randrange(lo, hi + 1) for _ in range(n)]

    # ---- kernels ---------------------------------------------------------------------------------
    async def k01_gemv(self, m=8, n=16):
        A = [self.rnd(n) for _ in range(m)]
        x = self.rnd(n)
        y = await self.matvec(A, x)
        want = [sum(a * b for a, b in zip(row, x)) for row in A]
        assert y == want, (y, want)
        for row, w in zip(A[:3], want):
            assert await self.dot_row(row, x) == w
        scale = [self.rng.randrange(1, 256) for _ in range(m)]
        zero = 3
        q = await self.requant(y, scale, 20, zero)
        want_q = [self.req_golden(v, s, 20, zero) for v, s in zip(want, scale)]
        assert q == want_q, (q, want_q)
        self.report.record('K01', 'GEMV INT8 (MAC across lanes + DOT FU cross-check) with requantization', checked=2 * m)
        # GEMM = m_a x n_b GEMVs against 4 columns.
        B = [self.rnd(n) for _ in range(4)]
        g = [await self.matvec(A[:4], col) for col in B]
        for c, col in enumerate(B):
            assert g[c] == [sum(a * b for a, b in zip(r, col)) for r in A[:4]]
        self.report.record('K01', 'GEMM INT8 4x4x16 (matvec per column; DOT FU row checked)', checked=16)

    async def conv2d(self, image, kernel):
        kh = len(kernel)
        h, w = len(image), len(image[0])
        flat = [v for r in kernel for v in r]
        rows, want = [], []
        for i in range(h - kh + 1):
            for j in range(w - kh + 1):
                win = [image[i + a][j + b] for a in range(kh) for b in range(kh)]
                rows.append(win)
                want.append(sum(p * q for p, q in zip(win, flat)))
        got = await self.matvec(rows, flat)
        assert got == want
        return got

    async def k02_conv(self):
        img = [self.rnd(8) for _ in range(8)]
        await self.conv2d(img, [self.rnd(3) for _ in range(3)])
        self.report.record('K02', 'Conv2D 3x3 on 8x8 (im2col windows, MAC)', checked=36,
                           note='window gather (MST circular/2D) is covered by the MST kernels')
        await self.conv2d(img, [self.rnd(5) for _ in range(5)])
        self.report.record('K02', 'Conv2D 5x5 on 8x8 (im2col windows, MAC)', checked=16)

    async def k03_depthwise(self):
        L = self.L
        hh = 6
        chans = [[self.rnd(hh) for _ in range(hh)] for _ in range(L)]
        taps = [[self.rnd(3, -8, 8) for _ in range(3)] for _ in range(L)]
        pix = [(i, j) for i in range(hh - 2) for j in range(hh - 2)]
        # One MAC stream: beat = (pixel, tap), lanes = channels, vector accumulator never cleared;
        # a pixel's result is the running total minus the previous pixel's total.
        beats = []
        for i, j in pix:
            for t in range(9):
                a, b = divmod(t, 3)
                beats.append((self.pk([chans[c][i + a][j + b] for c in range(L)]),
                              self.pk([taps[c][a][b] for c in range(L)])))
        ctx = dict(fu=0, opcode=21, signed_mode=1, source_a=0, source_b=1,
                   source_c=self.src['vacc'], format_c=2, result_format=2, write_vacc=1,
                   vacc_write=0, clear_vacc=(1 << L) - 1)
        out = [self.lanes(w, self.A) for w in await self.run(ctx, beats)]
        tot = [[0] * L] + [out[9 * p + 8] for p in range(len(pix))]
        acc = [[x - y for x, y in zip(tot[p + 1], tot[p])] for p in range(len(pix))]
        want = [[sum(chans[c][i + a][j + b] * taps[c][a][b] for a in range(3) for b in range(3))
                 for c in range(L)] for i, j in pix]
        assert acc == want, (acc[:2], want[:2])
        scale = [7, 9, 5, 11]
        q = await self.requant([v for row in acc for v in row], scale * len(pix), 9, 1)
        wq = [self.req_golden(v, scale[c], 9, 1) for row, _ in zip(want, pix) for c, v in enumerate(row)]
        assert q == wq
        # Pointwise 1x1: a 4-in 4-out GEMM over the pixels, on the requantized depthwise output.
        pw = [self.rnd(L) for _ in range(L)]
        px = [q[k * L:(k + 1) * L] for k in range(len(pix))]
        for p in px[:8]:
            assert await self.matvec(pw, p) == [sum(a * b for a, b in zip(w, p)) for w in pw]
        self.report.record('K03', 'Depthwise 3x3 (9 MAC stages) + requant + pointwise 1x1', checked=len(pix) * L + 32)

    async def k04_pooling(self):
        img = [self.rnd(8) for _ in range(8)]
        wins = [[img[2 * i + a][2 * j + b] for a in range(2) for b in range(2)] for i in range(4) for j in range(4)]
        out = await self.run(dict(fu=1, opcode=2, signed_mode=1, result_format=3, source_b=self.src['zero']), [(self.pk(w),) for w in wins])
        assert [signed(v, self.E) for v in out] == [max(w) for w in wins]
        self.report.record('K04', 'Max pooling 2x2 (MAX reduction)', checked=16)
        sums = await self.run(dict(fu=1, opcode=0, signed_mode=1, result_format=4, source_b=self.src['zero']), [(self.pk(w),) for w in wins])
        sums = [signed(v, self.A) for v in sums]
        assert sums == [sum(w) for w in wins]
        avg = await self.requant(sums, [1] * 16, 2, 0)
        assert avg == [(sum(w) + 2) >> 2 for w in wins]
        self.report.record('K04', 'Average pooling 2x2 (SUM + requant shift 2)', checked=16)

    async def k05_activations(self):
        L = self.L
        x = self.rnd(32)
        beats = [(self.pk(x[k:k + L]),) for k in range(0, 32, L)]
        flat = lambda out: [v for w in out for v in self.lanes(w, self.E)]
        relu = flat(await self.run(dict(fu=0, opcode=19, signed_mode=1, source_a=0,
                                        source_b=self.src['zero'], result_format=0), beats))
        assert relu == [max(v, 0) for v in x]
        six = 96
        r6 = flat(await self.run(dict(fu=0, opcode=18, signed_mode=1, source_a=0,
                                      source_b=self.src['immediate'], result_format=0,
                                      immediate=self.pk([six] * L)),
                                 [(self.pk(relu[k:k + L]),) for k in range(0, 32, L)]))
        assert r6 == [min(max(v, 0), six) for v in x]
        lo, hi = -20, 45
        c1 = flat(await self.run(dict(fu=0, opcode=19, signed_mode=1, source_b=self.src['immediate'],
                                      immediate=self.pk([lo] * L)), beats))
        c2 = flat(await self.run(dict(fu=0, opcode=18, signed_mode=1, source_b=self.src['immediate'],
                                      immediate=self.pk([hi] * L)),
                                 [(self.pk(c1[k:k + L]),) for k in range(0, 32, L)]))
        assert c2 == [min(max(v, lo), hi) for v in x]
        self.report.record('K05', 'ReLU, ReLU6 and clamp (lane MAX/MIN)', checked=96)

    async def k06_requant(self):
        checked = 0
        for shift in (1, 4, 9, 15, 22):
            for zp in (-5, 0, 7):
                accs = [self.rng.randrange(-(1 << 27), 1 << 27) for _ in range(8)]
                scale = [self.rng.randrange(0, 256) for _ in range(8)]
                got = await self.requant(accs, scale, shift, zp)
                want = [self.req_golden(a, s, shift, zp) for a, s in zip(accs, scale)]
                assert got == want, (shift, zp, got, want)
                checked += 8
        self.report.record('K06', 'Quantization / requantization (FU 7, per-channel scale)', checked=checked)

    async def argmax_chain(self, values):
        """Global argmax of a length L**k vector with lane ARGMAX (FU 6) and MAX reductions."""
        L = self.L
        idx = []
        cur = list(values)
        while len(cur) > 1:
            pad = -len(cur) % L
            cur = cur + [-128] * pad
            chunks = [cur[k:k + L] for k in range(0, len(cur), L)]
            beats = [(self.pk(c),) for c in chunks]
            a = await self.run(dict(fu=6, opcode=1, signed_mode=1, result_format=3, source_b=self.src['zero']), beats)
            m = await self.run(dict(fu=1, opcode=2, signed_mode=1, result_format=3, source_b=self.src['zero']), beats)
            idx.append([signed(v, self.E) & (L - 1) for v in a])
            cur = [signed(v, self.E) for v in m]
        # walk back down the levels
        pos = 0
        for level in reversed(idx):
            pos = pos * L + level[pos]
        return pos, cur[0]

    async def k08_top1(self):
        classes = self.rng.sample(range(-128, 128), 16)
        got, best = await self.argmax_chain(classes)
        assert got == classes.index(max(classes)) and best == max(classes), (got, classes)
        self.report.record('K08', 'Top-1 classification (ARGMAX + MAX tree over 16 classes)', checked=16)

    async def k16_topk(self, k=3):
        classes = self.rng.sample(range(-120, 120), 16)
        work, found = list(classes), []
        for _ in range(k):
            pos, _best = await self.argmax_chain(work)
            found.append(pos)
            chunk = pos // self.L
            keep = ((1 << self.L) - 1) ^ (1 << (pos % self.L))
            out = await self.run(dict(fu=0, opcode=15, signed_mode=1, source_a=0,
                                      source_b=self.src['immediate'], select_mask=keep,
                                      immediate=self.pk([-128] * self.L)),
                                 [(self.pk(work[chunk * self.L:(chunk + 1) * self.L]),)])
            work[chunk * self.L:(chunk + 1) * self.L] = self.lanes(out[0], self.E)
        assert found == sorted(range(16), key=lambda i: -classes[i])[:k], (found, classes)
        self.report.record('K16', f'Top-{k} sampling (repeated ARGMAX + SELECT mask)', checked=16,
                           note=f'{k} x 6 stage runs: slow as documented')

    async def k19_dct(self):
        n = 8
        C = [[round(64 * (math.sqrt(1 / n) if k == 0 else math.sqrt(2 / n)) * math.cos(math.pi * (2 * j + 1) * k / (2 * n)))
              for j in range(n)] for k in range(n)]
        x = self.rnd(n, -100, 100)
        X = await self.matvec(C, x)
        assert X == [sum(C[k][j] * x[j] for j in range(n)) for k in range(n)]
        # Inverse: x ~ C^T X / 64^2 (X is wide; scale by requant shift 6 first).
        Xq = [max(-128, min(127, (v + 32) >> 6)) for v in X]
        Xr = await self.requant(X, [1] * n, 6, 0)
        assert Xr == Xq
        back = await self.matvec([[C[k][j] for k in range(n)] for j in range(n)], Xr)
        rec = [(v + 32) >> 6 for v in back]
        worst = max(abs(a - b) for a, b in zip(rec, x))
        assert worst <= 8, (rec, x)
        self.report.record('K19', 'DCT-8 and IDCT-8 (matrix-vector MAC)', checked=2 * n, max_error=worst,
                           tolerance=8, exact=False, note='forward DOT exact; reconstruction within quantization')

    async def k20_xcorr(self, n=16, lags=8):
        x, y = self.rnd(n), self.rnd(n + lags)
        got = await self.matvec([y[k:k + n] for k in range(lags)], x)
        assert got == [sum(x[i] * y[i + k] for i in range(n)) for k in range(lags)]
        self.report.record('K20', 'Cross-correlation (8 lags x 16, MAC over sliding windows)', checked=lags)

    async def k21_polyphase(self, taps=8, n=32, d=2):
        h, x = self.rnd(taps, -64, 63), self.rnd(n)
        outs = list(range(taps - 1, n, d))
        got = await self.matvec([[x[o - t] for t in range(taps)] for o in outs], h)
        want = [sum(h[t] * x[o - t] for t in range(taps)) for o in outs]
        assert got == want
        self.report.record('K21', 'Sample-rate conversion (decimate by 2, 8-tap polyphase)', checked=len(outs))

    async def k28_color(self):
        n = 16
        R, G, B = (self.rnd(n, -128, 127) for _ in range(3))
        coef = {'Y': (38, 75, 15), 'Cb': (-21, -43, 64), 'Cr': (64, -54, -10)}
        for name, cf in coef.items():
            got = await self.matvec([[r, g, b] for r, g, b in zip(R, G, B)], list(cf))
            want = [r * cf[0] + g * cf[1] + b * cf[2] for r, g, b in zip(R, G, B)]
            assert got == want, (name, got, want)
            q = await self.requant(got, [1] * n, 7, 0)
            assert q == [self.req_golden(v, 1, 7, 0) for v in want]
        self.report.record('K28', 'Color conversion RGB to YCbCr (Q7 coefficients, MAC + requant)', checked=3 * n)

    async def k29_bilinear(self):
        L = self.L
        n = 16
        c00, c01, c10, c11 = (self.rnd(n, 0, 255) for _ in range(4))
        fx = [self.rng.randrange(1, 256) for _ in range(n)]
        fy = [self.rng.randrange(1, 256) for _ in range(n)]

        async def lerp(a, b, f):
            w0 = [256 - v for v in f]
            beats = []
            for k in range(0, n, L):
                beats.append((self.pk(a[k:k + L]), self.pk(w0[k:k + L])))
                beats.append((self.pk(b[k:k + L]), self.pk(f[k:k + L])))
            ctx = dict(fu=0, opcode=21, signed_mode=0, source_a=0, source_b=1,
                       source_c=self.src['vacc'], format_c=2, result_format=2, write_vacc=1,
                       vacc_write=0, clear_vacc=(1 << L) - 1)
            out = [self.lanes(w, self.A, signed_=False) for w in await self.run(ctx, beats)]
            prev = [0] * L
            tot = []
            for g in range(n // L):
                tot += [x - y for x, y in zip(out[2 * g + 1], prev)]
                prev = out[2 * g + 1]
            return await self.requant_u(tot)

        top = await lerp(c00, c01, fx)
        bot = await lerp(c10, c11, fx)
        out = await lerp(top, bot, fy)
        r8 = lambda a, b, f: (a * (256 - f) + b * f + 128) >> 8
        wt = [r8(a, b, f) for a, b, f in zip(c00, c01, fx)]
        wb = [r8(a, b, f) for a, b, f in zip(c10, c11, fx)]
        want = [r8(a, b, f) for a, b, f in zip(wt, wb, fy)]
        assert out == want, (out, want)
        self.report.record('K29', 'Bilinear resize (2 lerp passes of MAC + requant)', checked=n,
                           note='4-neighbour gather is covered by the MST gather kernels')

    async def requant_u(self, accs):
        """Unsigned requant shift 8 (rounding) used by bilinear: element range 0..255."""
        L = self.L
        accs = list(accs)
        beats = [(self.pk(accs[k:k + L], self.A), self.pk([1] * L)) for k in range(0, len(accs), L)]
        out = await self.run(dict(fu=7, opcode=8, format_a=2, result_format=0, signed_mode=0, saturate=1,
                                  source_b=1, immediate=self.pk([0] * L)), beats)
        return [v for w in out for v in self.lanes(w, self.E, signed_=False)]

    async def body(self):
        import os
        if os.environ.get('KERNEL_ONLY'):
            for name in os.environ['KERNEL_ONLY'].split(','):
                await getattr(self, name)()
            self.report.write()
            self.coverage.hit('kernels')
            return
        await self.k01_gemv()
        await self.k02_conv()
        await self.k03_depthwise()
        await self.k04_pooling()
        await self.k05_activations()
        await self.k06_requant()
        await self.k08_top1()
        await self.k16_topk()
        await self.k19_dct()
        await self.k20_xcorr()
        await self.k21_polyphase()
        await self.k28_color()
        await self.k29_bilinear()
        self.report.write()
        self.coverage.hit('kernels')
