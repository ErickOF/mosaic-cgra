"""VCT kernels for the extension profiles: binary32 GEMM, complex FFT, MX GEMM and prefix sums."""
import cmath
import math
import os
import struct
from fractions import Fraction
import sys
from pathlib import Path
from kernels.common import signed
from kernels.vct_kernels import VctKernels
from vct.model import payload

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'building_blocks'))
from vector_mx.model import decode as mx_decode  # noqa: E402


def f2b(x):
    return struct.unpack('<I', struct.pack('<f', x))[0]


def b2f(w):
    return struct.unpack('<f', struct.pack('<I', w & 0xFFFFFFFF))[0]


def r32(x):
    return b2f(f2b(x))


class VctKernelsExt(VctKernels):
    # ---- K35: FP32 GEMM (non-fused FMAC chain over k) ----------------------------------------------
    async def k35_gemm_fp32(self):
        L = self.L
        n, m = 8, 8                       # A: m x n, B: n x 4 columns -> C: m x 4
        rnd = lambda: r32(self.rng.uniform(-2, 2))
        A = [[rnd() for _ in range(n)] for _ in range(m)]
        B = [[rnd() for _ in range(4)] for _ in range(n)]
        worst_exact = True
        for col in range(4):
            x = [B[k][col] for k in range(n)]
            for r0 in range(0, m, L):
                acc = [0] * L
                want = [0.0] * L
                for k in range(n):
                    a = [f2b(A[r0 + i][k]) for i in range(L)]
                    b = [f2b(x[k])] * L
                    out = await self.run(dict(fu=6, opcode=19, source_a=0, source_b=1, source_c=2, format_c=0,
                                              result_format=0),
                                         [(self.pk(a), self.pk(b), self.pk(acc))])
                    acc = self.lanes(out[-1], self.E, signed_=False)
                    want = [r32(r32(A[r0 + i][k] * x[k]) + want[i]) for i in range(L)]
                worst_exact &= [b2f(v) for v in acc] == want
        assert worst_exact
        # FDOT (op 27): four-term dot product in one operation, same rounding rule
        a = [r32(self.rng.uniform(-3, 3)) for _ in range(L)]
        b = [r32(self.rng.uniform(-3, 3)) for _ in range(L)]
        out = await self.run(dict(fu=6, opcode=27, source_a=0, source_b=1, result_format=3,
                                  source_c=self.src['zero'], format_c=2),
                             [(self.pk([f2b(v) for v in a]), self.pk([f2b(v) for v in b]))])
        tot = -0.0
        for p, q in zip(a, b):
            tot = r32(tot + r32(p * q))
        assert b2f(out[-1] & 0xFFFFFFFF) == tot
        self.report.record('K35', 'GEMM FP32 8x8x4 (FMAC chain, bit-exact vs binary32 model) + FDOT',
                           checked=m * 4 + 1, exact=True)

    # ---- K18: radix-2 FFT with complex fixed point ----------------------------------------------------
    async def k18_fft(self, n=8):
        L = self.L
        half = self.E // 2
        q = 15
        pack = lambda z: (int(z[1]) & ((1 << half) - 1)) << half | (int(z[0]) & ((1 << half) - 1))
        unpack = lambda w: (signed(w & ((1 << half) - 1), half), signed(w >> half, half))
        x = [(self.rng.randrange(-1500, 1500), self.rng.randrange(-1500, 1500)) for _ in range(n)]
        order = [int(format(i, '03b')[::-1], 2) for i in range(n)]
        data = [x[order[i]] for i in range(n)]
        stages = int(math.log2(n))

        async def cop(opcode, A, B, shift=0):
            res = []
            for k in range(0, len(A), L):
                a, b = A[k:k + L], B[k:k + L]
                pad = L - len(a)
                a += [(0, 0)] * pad
                b += [(0, 0)] * pad
                out = await self.run(dict(fu=6, opcode=opcode, source_a=0, source_b=1, result_format=0,
                                          source_c=self.src['zero'], format_c=2, signed_mode=1,
                                          saturate=1, immediate=shift),
                                     [(self.pk([pack(z) for z in a]), self.pk([pack(z) for z in b]))])
                res += [unpack(v) for v in self.lanes(out[-1], self.E, signed_=False)][:L - pad]
            return res

        size = 2
        for s in range(stages):
            tops, bots, tw = [], [], []
            for start in range(0, n, size):
                for j in range(size // 2):
                    tops.append(start + j)
                    bots.append(start + j + size // 2)
                    ang = -2 * math.pi * j / size
                    tw.append((round(math.cos(ang) * ((1 << q) - 1)), round(math.sin(ang) * ((1 << q) - 1))))
            t = await cop(11, [data[i] for i in bots], tw, shift=q)            # CMUL, Q15 twiddle
            u = await cop(9, [data[i] for i in tops], t)                        # CADD
            v = await cop(10, [data[i] for i in tops], t)                       # CSUB
            for i, top, bot in zip(range(len(tops)), tops, bots):
                data[top], data[bot] = u[i], v[i]
            size *= 2
        ref = [sum(complex(*x[k]) * cmath.exp(-2j * math.pi * k * f / n) for k in range(n)) for f in range(n)]
        worst = max(max(abs(d[0] - r.real), abs(d[1] - r.imag)) for d, r in zip(data, ref))
        assert worst <= 4, worst
        self.report.record('K18', f'FFT radix-2, {n} points, 16-bit complex Q15 twiddles (CMUL/CADD/CSUB)',
                           checked=n, max_error=worst, tolerance=4, exact=False,
                           note='bit-reversal and butterfly pairing routed by the TB (mapper routes)')

    # ---- K36: MX GEMM (MXFP8 E4M3 and MXINT8 with shared scales) -------------------------------------
    async def k36_gemm_mx(self):
        L = self.L
        n, m = 16, 4
        worst = 0.0
        for opcode, fmt in ((3, 0), (8, 5)):
            valid = [w for w in range(256) if mx_decode(w, fmt)[0] != 'nan']
            sa, sb = self.rng.randrange(120, 135), self.rng.randrange(120, 135)
            A = [[self.rng.choice(valid) for _ in range(n)] for _ in range(m)]
            x = [self.rng.choice(valid) for _ in range(n)]
            for r in range(m):
                beats = [(self.pk(A[r][k:k + L]), self.pk(x[k:k + L])) for k in range(0, n, L)]
                ctx = dict(fu=2, opcode=opcode, result_format=4, accumulate=1, source_c=self.src['sacc'],
                           format_c=4, clear_sacc=1, write_sacc=1, immediate=sa | sb << 8)
                out = await self.run(ctx, beats)
                got = b2f(out[-1] & 0xFFFFFFFF)
                exact = sum(mx_decode(a, fmt)[1] * mx_decode(b, fmt)[1] for a, b in zip(A[r], x)) \
                    * Fraction(2) ** (sa + sb - 254)
                bound = sum(abs(mx_decode(a, fmt)[1] * mx_decode(b, fmt)[1]) for a, b in zip(A[r], x)) \
                    * Fraction(2) ** (sa + sb - 254)
                err = abs(Fraction(got) - exact)
                assert err <= bound * Fraction(n, 1 << 23) + Fraction(1, 1 << 140), (opcode, r, got, float(exact))
                worst = max(worst, float(err / bound) if bound else 0.0)
        self.report.record('K36', 'GEMM MX (MXFP8 E4M3 and MXINT8, shared E8M0 scales, binary32 accumulation)',
                           checked=2 * m, max_error=worst, tolerance=n / (1 << 23), exact=False,
                           note='error relative to the sum of absolute terms')

    # ---- K30 / K22: prefix sums -------------------------------------------------------------------------
    async def k30_integral_image(self):
        L = self.L
        h = w = L
        img = [[self.rng.randrange(0, 256) for _ in range(w)] for _ in range(h)]
        rows = []
        for r in range(h):
            out = await self.run(dict(fu=6, opcode=4, signed_mode=0, result_format=0, source_b=self.src['zero']),
                                 [(self.pk(img[r]),)])
            rows.append(self.lanes(out[-1], self.E, signed_=False))
        integral = []
        prev = [0] * w
        for r in range(h):
            out = await self.run(dict(fu=0, opcode=0, signed_mode=0, source_a=0, source_b=1, result_format=0),
                                 [(self.pk(rows[r]), self.pk(prev))])
            prev = self.lanes(out[-1], self.E, signed_=False)
            integral.append(prev)
        want = [[sum(img[i][j] for i in range(r + 1) for j in range(c + 1)) for c in range(w)] for r in range(h)]
        assert integral == want, (integral, want)
        self.report.record('K30', f'Integral image {h}x{w} (lane PREFIX + column accumulate)', checked=h * w, exact=True)
        # K22 moving sum (CIC-like): window 3 = prefix[i] - prefix[i-3]
        sig = [self.rng.randrange(0, 256) for _ in range(L)]
        out = await self.run(dict(fu=6, opcode=4, signed_mode=0, result_format=0, source_b=self.src['zero']),
                             [(self.pk(sig),)])
        pre = self.lanes(out[-1], self.E, signed_=False)
        lag = [0] * min(3, L) + pre[:L - 3]
        out = await self.run(dict(fu=0, opcode=1, signed_mode=0, source_a=0, source_b=1, result_format=0),
                             [(self.pk(pre), self.pk(lag))])
        got = self.lanes(out[-1], self.E, signed_=False)
        assert got == [sum(sig[max(0, i - 2):i + 1]) for i in range(L)]
        self.report.record('K22', 'Moving average / CIC section (prefix sum minus delayed prefix)', checked=L, exact=True)

    # ---- K09 / K10: FP16 and BF16 dot products (projections, QK^T, PV) with binary32 accumulation -------
    async def k09_fp16_dots(self):
        L = self.L
        n = 8
        enc16 = lambda x: int.from_bytes(struct.pack('<e', x), 'little')
        dec16 = lambda w: struct.unpack('<e', int(w).to_bytes(2, 'little'))[0]
        encbf = lambda x: f2b(x) >> 16
        decbf = lambda w: b2f(int(w) << 16)
        worst = 0.0
        for opcode, enc, dec, name, kid in ((1, enc16, dec16, 'FP16 QK^T attention scores', 'K09'),
                                            (2, encbf, decbf, 'BF16 PV weighted sum', 'K10')):
            q = [self.rng.uniform(-2, 2) for _ in range(n)]
            keys = [[self.rng.uniform(-2, 2) for _ in range(n)] for _ in range(4)]
            qw = [enc(x) for x in q]
            for row in keys:
                kw = [enc(x) for x in row]
                beats = [(self.pk(qw[i:i + L]), self.pk(kw[i:i + L])) for i in range(0, n, L)]
                ctx = dict(fu=2, opcode=opcode, result_format=4, accumulate=1, source_c=self.src['sacc'],
                           format_c=4, clear_sacc=1, write_sacc=1)
                out = await self.run(ctx, beats)
                got = b2f(out[-1] & 0xFFFFFFFF)
                terms = [Fraction(dec(a)) * Fraction(dec(b)) for a, b in zip(qw, kw)]
                exact, bound = sum(terms), sum(abs(t) for t in terms)
                err = abs(Fraction(got) - exact)
                assert err <= bound * Fraction(n, 1 << 23) + Fraction(1, 1 << 140), (name, got, float(exact))
                worst = max(worst, float(err / bound) if bound else 0.0)
            self.report.record(kid, f'{name} (DOT FU opcode {opcode}, binary32 accumulation)', checked=4,
                               max_error=worst, tolerance=n / (1 << 23), exact=False,
                               note='error relative to the sum of absolute terms')

    # ---- K34 / K25: stencils on shifted windows supplied by the MST 2D affine loads --------------------
    async def k34_stencils(self):
        L = self.L
        n = 16
        win = {k: [self.rng.randrange(0, 32) for _ in range(n)] for k in 'NSEW'}
        beats = lambda ws: [tuple(self.pk(w[i:i + L]) for w in ws) for i in range(0, n, L)]
        flat = lambda out: [v for w in out for v in self.lanes(w, self.E)]

        async def alu(op, a, b):
            return flat(await self.run(dict(fu=0, opcode=op, signed_mode=1, source_a=0, source_b=1, result_format=0),
                                       beats([a, b])))
        s1 = await alu(0, win['N'], win['S'])
        s2 = await alu(0, win['E'], win['W'])
        s3 = await alu(0, s1, s2)
        avg = flat(await self.run(dict(fu=0, opcode=8, signed_mode=1, source_a=0, source_b=self.src['immediate'],
                                       result_format=0, immediate=self.pk([2] * L)), beats([s3])))
        assert avg == [(a + b + c + d) >> 2 for a, b, c, d in zip(*[win[k] for k in 'NSEW'])]
        self.report.record('K34', 'Jacobi 2D update (4 shifted windows summed, divided by 4)', checked=n, exact=True,
                           note='shifted windows come from the MST kernel K34 (2D affine loads)')
        # Sobel on a 3x3 neighbourhood: p[0..8] windows; Gx = (p2 + 2 p5 + p8) - (p0 + 2 p3 + p6) ...
        p = [[self.rng.randrange(0, 12) for _ in range(n)] for _ in range(9)]
        two = lambda v: v  # doubling done by the lane ALU
        d5 = await alu(0, p[5], p[5]); d3 = await alu(0, p[3], p[3])
        d7 = await alu(0, p[7], p[7]); d1 = await alu(0, p[1], p[1])
        right = await alu(0, await alu(0, p[2], d5), p[8])
        left = await alu(0, await alu(0, p[0], d3), p[6])
        bottom = await alu(0, await alu(0, p[6], d7), p[8])
        top = await alu(0, await alu(0, p[0], d1), p[2])
        gx = await alu(1, right, left)
        gy = await alu(1, bottom, top)
        zero = [0] * n
        absx = await alu(19, gx, await alu(1, zero, gx))
        absy = await alu(19, gy, await alu(1, zero, gy))
        mag = await alu(0, absx, absy)
        wgx = [(p2 + 2 * p5 + p8) - (p0 + 2 * p3 + p6)
               for p0, p2, p3, p5, p6, p8 in zip(p[0], p[2], p[3], p[5], p[6], p[8])]
        wgy = [(p6 + 2 * p7 + p8) - (p0 + 2 * p1 + p2)
               for p0, p1, p2, p6, p7, p8 in zip(p[0], p[1], p[2], p[6], p[7], p[8])]
        assert mag == [abs(a) + abs(b) for a, b in zip(wgx, wgy)]
        self.report.record('K25', 'Sobel gradient magnitude |Gx|+|Gy| (lane ADD/SUB/MAX-of-negation on 9 windows)', checked=n, exact=True)

    # ---- K31: Harris corner response (E=16 lanes; windows come from the MST 2D affine loads) -----------
    async def k31_harris(self):
        L, E = self.L, self.E
        h = w = 8
        img = [[self.rng.randrange(0, 4) for _ in range(w)] for _ in range(h)]
        win = lambda m, dy, dx, hh, ww: [m[y + dy][x + dx] for y in range(hh) for x in range(ww)]

        async def vec(op, a, b=None, signed_=1, imm=None, fu=0, fmt=0):
            n = len(a)
            pad = -n % L
            a = a + [0] * pad
            if b is not None:
                b = b + [0] * pad
            beats = [(self.pk(a[i:i + L]),) + ((self.pk(b[i:i + L]),) if b is not None else ()) for i in range(0, len(a), L)]
            ctx = dict(fu=fu, opcode=op, signed_mode=signed_, source_a=0, result_format=fmt,
                       source_b=1 if b is not None else self.src['immediate'])
            if imm is not None:
                ctx['immediate'] = self.pk([imm] * L)
            width = 2 * E if fmt == 1 else E
            out = await self.run(ctx, beats)
            res = [v for word in out for v in self.lanes(word, width)]
            return res[:n]
        add = lambda a, b: vec(0, a, b)
        sub = lambda a, b: vec(1, a, b)
        mul = lambda a, b: vec(20, a, b, fmt=1)
        sra = lambda a, s: vec(8, a, None, imm=s)
        # Sobel gradients over the 6x6 interior
        P = {(dy, dx): win(img, dy, dx, 6, 6) for dy in range(3) for dx in range(3)}
        two = lambda x: add(x, x)
        gx = await sub(await add(await add(P[0, 2], await two(P[1, 2])), P[2, 2]),
                       await add(await add(P[0, 0], await two(P[1, 0])), P[2, 0]))
        gy = await sub(await add(await add(P[2, 0], await two(P[2, 1])), P[2, 2]),
                       await add(await add(P[0, 0], await two(P[0, 1])), P[0, 2]))
        ixx, iyy, ixy = await mul(gx, gx), await mul(gy, gy), await mul(gx, gy)
        # 3x3 box sums over the 4x4 interior of the 6x6 product maps
        async def box(m):
            grid = [m[i * 6:(i + 1) * 6] for i in range(6)]
            tot = win(grid, 0, 0, 4, 4)
            for dy in range(3):
                for dx in range(3):
                    if (dy, dx) != (0, 0):
                        tot = await add(tot, win(grid, dy, dx, 4, 4))
            return tot
        sxx, syy, sxy = await box(ixx), await box(iyy), await box(ixy)
        sxx, syy, sxy = await sra(sxx, 3), await sra(syy, 3), await sra(sxy, 3)
        det = await sub(await mul(sxx, syy), await mul(sxy, sxy))
        tr = await sra(await add(sxx, syy), 1)
        k_tr2 = await sra(await mul(tr, tr), 2)                          # k = 1/16 on (trace/2)^2
        resp = await sub(det, k_tr2)
        # golden
        def conv(m, k):
            return [sum(m[y + a][x + b] * k[a][b] for a in range(3) for b in range(3)) for y in range(6) for x in range(6)]
        wgx = conv(img, [[-1, 0, 1], [-2, 0, 2], [-1, 0, 1]])
        wgy = conv(img, [[-1, -2, -1], [0, 0, 0], [1, 2, 1]])
        def boxg(m):
            g = [m[i * 6:(i + 1) * 6] for i in range(6)]
            return [sum(g[y + a][x + b] for a in range(3) for b in range(3)) for y in range(4) for x in range(4)]
        gxx, gyy, gxy = (boxg([a * b for a, b in zip(p, q)]) for p, q in ((wgx, wgx), (wgy, wgy), (wgx, wgy)))
        gxx, gyy, gxy = [v >> 3 for v in gxx], [v >> 3 for v in gyy], [v >> 3 for v in gxy]
        want = [a * b - c * c - (((a + b) >> 1) ** 2 >> 2) for a, b, c in zip(gxx, gyy, gxy)]
        assert resp == want, (resp, want)
        self.report.record('K31', 'Harris corner response (Sobel, structure tensor box sums, det - k trace^2)', checked=16,
                           exact=True, note='integer fixed point, 2-bit pixels so every stage fits 16 bits; '
                                            'shifted windows supplied by the MST 2D loads (K34)')

    async def body(self):
        names = os.environ.get('KERNEL_ONLY')
        order = {'fp32': ['k35_gemm_fp32'], 'complex': ['k18_fft'], 'mx': ['k36_gemm_mx'],
                 'prefix': ['k30_integral_image', 'k31_harris'], 'stencil': ['k34_stencils'], 'fpdot': ['k09_fp16_dots']}[os.environ['KERNEL_SET']]
        for name in (names.split(',') if names else order):
            await getattr(self, name)()
        self.report.write()
        self.coverage.hit('kernels')
