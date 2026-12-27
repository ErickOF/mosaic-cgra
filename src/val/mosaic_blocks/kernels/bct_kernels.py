"""Kernel programs for the BCT (scalar) tile. Every operation of every kernel executes on the real
BCT RTL (one batched mapping per stage); Python only routes values between stages and supplies the
data-dependent addressing a mapper/stream tile would provide."""
import math
from kernels import golden
from kernels.common import Report, signed
from bct.model import sources
from bct.sequences import BctSequence
from bct.scoreboard import BctScoreboard, number

INT4X = 4


class KernelBctScoreboard(BctScoreboard):
    def write(self, obs):
        super().write(obs)
        if obs.domain != 'core':
            return
        p = {n: number(v) for n, v in obs.ports.items()}
        if p['i_rstb'] == 0 or p['o_status_execution_state'] == 0:
            return
        c = self.c
        for port in range(c.DATA_OUTPUT_PORTS):
            if p['o_data_out_valid'] >> port & p['i_data_out_ready'] >> port & 1:
                data = p['o_data_out_payload'] >> (port * c.DATA_WIDTH) & ((1 << c.DATA_WIDTH) - 1)
                self.active.setdefault('observed', []).append((port, data))


class BctKernels(BctSequence):
    def __init__(self, config, report=None):
        super().__init__(config)
        self.report = report or Report('bct')
        self.D = config.DATA_WIDTH
        self.M = (1 << self.D) - 1
        self.src = sources(config.parameters)
        self.ops = 0                      # operations (= mapped stages x rows) issued, for cost data

    async def op(self, fu, opcode, rows, signed_=0, **kw):
        """Run one mapped context over rows of (a, b[, c]); returns the port-0 results (unsigned)."""
        ports = self.c.DATA_INPUT_PORTS
        ctx = self.context(fu=fu, opcode=opcode, signed_a=signed_, signed_b=signed_, source_a=0, source_b=1,
                           source_c=2 if fu == 2 or (fu == 3 and opcode in (4, 5, 6, 7, 8)) else self.src['zero'],
                           iterations=len(rows), **kw)
        if fu == 3 and opcode >= 4:
            ctx['source_c'] = 2
        await self.setup_case(ctx)
        self.active['observed'] = []
        values = [[(list(r) + [0, 0, 0, 0])[p] & self.M for p in range(ports)] for r in rows]
        await self.traffic(ctx, values)
        self.ops += len(rows)
        out = [d for p, d in self.active['observed'] if p == 0]
        assert len(out) == len(rows), (len(out), len(rows))
        return out

    async def alu(self, opcode, rows, signed_=0):
        return await self.op(0, opcode, rows, signed_)

    # ---- kernels ---------------------------------------------------------------------------------
    async def k07_int4_dense(self):
        """Dense layer with packed INT4 weights/activations: 8 nibbles per 32-bit word, DOT4 FU with
        accumulation (fu 2, format INT4X), 4 words per 32-element row."""
        rows, words = 16, 4
        rnd = lambda: self.rng.randrange(0, 1 << 32)
        W = [[rnd() for _ in range(words)] for _ in range(rows)]
        X = [rnd() for _ in range(words)]
        lane = lambda v, i: signed((v >> (4 * i)) & 15, 4)
        acc = [0] * rows
        for w in range(words):
            res = await self.op(2, 0, [(W[r][w], X[w], acc[r]) for r in range(rows)], signed_=1, format=INT4X)
            acc = res
        want = [sum(lane(W[r][w], i) * lane(X[w], i) for w in range(words) for i in range(8)) for r in range(rows)]
        assert [signed(v, self.D) for v in acc] == want, (acc[:3], want[:3])
        self.report.record('K07', 'Dense layer INT4 (packed DOT4 with accumulation, 16 rows x 32 MACs)',
                           checked=rows, exact=True)

    async def k26_median3x3(self):
        net = [(1, 2), (4, 5), (7, 8), (0, 1), (3, 4), (6, 7), (1, 2), (4, 5), (7, 8), (0, 3), (5, 8),
               (4, 7), (3, 6), (1, 4), (2, 5), (4, 7), (4, 2), (6, 4), (4, 2)]    # Paeth median-of-9
        n = 12
        wins = [[self.rng.randrange(0, 256) for _ in range(9)] for _ in range(n)]
        state = [w[:] for w in wins]
        layers, busy = [], []
        for a, b in net:                                              # group independent exchanges
            level = max([busy_level for pair, busy_level in busy if set(pair) & {a, b}] + [-1]) + 1
            busy.append(((a, b), level))
            while len(layers) <= level:
                layers.append([])
            layers[level].append((a, b))
        for layer in layers:
            pairs = [(w, a, b) for w in range(n) for a, b in layer]
            lo = await self.alu(18, [(state[w][a], state[w][b]) for w, a, b in pairs])
            hi = await self.alu(19, [(state[w][a], state[w][b]) for w, a, b in pairs])
            for (w, a, b), l, h in zip(pairs, lo, hi):
                state[w][a], state[w][b] = l, h
        got = [s[4] for s in state]
        want = [sorted(w)[4] for w in wins]
        assert got == want, (got, want)
        self.report.record('K26', 'Median 3x3 (19-exchange network, ALU MIN/MAX)', checked=n, exact=True,
                           note=f'{len(layers)} dependent layers; windows supplied by the stream tile')

    async def biquad(self, x, coef, shift=14):
        """Direct form I: y = (b0 x + b1 x1 + b2 x2 - a1 y1 - a2 y2) >> shift, channels batched."""
        ch = len(x)
        steps = len(x[0])
        b0, b1, b2, a1, a2 = coef
        # feed-forward part has no recurrence: one MUL/MAC stage per tap over all samples
        xs = [[x[c][n] for n in range(steps)] for c in range(ch)]
        flat = lambda m: [v for row in m for v in row]
        prev1 = [[0] + row[:-1] for row in xs]
        prev2 = [[0, 0] + row[:-2] for row in xs]
        t0 = await self.op(2, 0, [(b0, v, 0) for v in flat(xs)], signed_=1)
        t1 = await self.op(2, 0, [(b1, v, t) for v, t in zip(flat(prev1), t0)], signed_=1)
        ff = await self.op(2, 0, [(b2, v, t) for v, t in zip(flat(prev2), t1)], signed_=1)
        ff = [ff[c * steps:(c + 1) * steps] for c in range(ch)]
        y = [[0] * steps for _ in range(ch)]
        for n in range(steps):
            y1 = [y[c][n - 1] if n >= 1 else 0 for c in range(ch)]
            y2 = [y[c][n - 2] if n >= 2 else 0 for c in range(ch)]
            p1 = await self.op(2, 0, [(-a1 & self.M, y1[c], ff[c][n]) for c in range(ch)], signed_=1)
            p2 = await self.op(2, 0, [(-a2 & self.M, y2[c], p1[c]) for c in range(ch)], signed_=1)
            r = await self.alu(8, [(p2[c], shift) for c in range(ch)], signed_=1)       # arithmetic >>
            for c in range(ch):
                y[c][n] = signed(r[c], self.D)
        return y

    @staticmethod
    def biquad_golden(x, coef, shift=14):
        b0, b1, b2, a1, a2 = coef
        out = []
        for row in x:
            y, h = [], [0, 0, 0, 0]                    # x1 x2 y1 y2
            for v in row:
                acc = b0 * v + b1 * h[0] + b2 * h[1] - a1 * h[2] - a2 * h[3]
                r = acc >> shift
                y.append(r)
                h = [v, h[0], r, h[2]]
            out.append(y)
        return out

    async def k17_iir(self):
        # low-pass biquad, Q14 coefficients (Butterworth fc = fs/8)
        coef = [round(c * (1 << 14)) for c in (0.0976, 0.1953, 0.0976, -0.9428, 0.3333)]
        x = [[self.rng.randrange(-2000, 2000) for _ in range(6)] for _ in range(4)]
        y = await self.biquad(x, coef)
        assert y == self.biquad_golden(x, coef), (y, self.biquad_golden(x, coef))
        self.report.record('K17', 'IIR biquad (MAC taps, arithmetic shift), 4 channels x 6 samples',
                           checked=24, exact=True, note='feedback routed sample by sample by the TB')
        # K23: parametric EQ = two cascaded sections
        coef2 = [round(c * (1 << 14)) for c in (1.0307, -1.7871, 0.7810, -1.7871, 0.8117)]
        z = await self.biquad(y, coef2)
        assert z == self.biquad_golden(self.biquad_golden(x, coef), coef2)
        self.report.record('K23', 'Parametric EQ (2 cascaded biquad sections)', checked=24, exact=True)

    async def k24_crc32c(self):
        t = golden.crc32c_table()
        msgs = [bytes(self.rng.randrange(256) for _ in range(3)) for _ in range(12)]
        crc = [0xFFFFFFFF] * len(msgs)
        for k in range(3):
            x = await self.alu(4, [(c, m[k]) for c, m in zip(crc, msgs)])
            idx = await self.alu(2, [(v, 0xFF) for v in x])
            ent = [t[i] for i in idx]                              # table gather (stream/memory tile)
            sh = await self.alu(7, [(c, 8) for c in crc])
            crc = await self.alu(4, list(zip(ent, sh)))
        got = [c ^ 0xFFFFFFFF for c in crc]
        assert got == [golden.crc32c(m) for m in msgs]
        self.report.record('K24', 'CRC-32C (table-driven byte step: XOR/AND/shift on BCT)', checked=len(msgs),
                           exact=True, note='256-entry table gather done by the TB; Reed-Solomon not run')

    async def k32_spmv(self):
        rows, cols, nnz = 8, 16, 4
        x = [self.rng.randrange(-100, 100) for _ in range(cols)]
        csr = []
        for r in range(rows):
            k = self.rng.randrange(1, nnz + 1)
            csr.append([(self.rng.randrange(cols), self.rng.randrange(-60, 60)) for _ in range(k)])
        acc = [0] * rows
        for j in range(nnz):                      # slot j of every row, zero padded
            rows_j = [(v[j][1], x[v[j][0]], acc[r]) if j < len(v) else (0, 0, acc[r]) for r, v in enumerate(csr)]
            acc = await self.op(2, 0, rows_j, signed_=1)
        got = [signed(v, self.D) for v in acc]
        assert got == [sum(v * x[c] for c, v in row) for row in csr]
        self.report.record('K32', 'SpMV CSR row sums (MAC over nonzeros, x[col] operands from the MST gather)',
                           checked=rows, exact=True)

    async def k24_reed_solomon(self, nsym=4, k=4, n=6):
        exp, log = golden.gf_tables()
        g = golden.rs_generator(nsym)
        assert all(c for c in g[1:])
        msgs = [[self.rng.randrange(256) for _ in range(k)] for _ in range(n)]
        r = [[0] * nsym for _ in range(n)]
        for step in range(k):
            fb = await self.alu(4, [(msgs[j][step], r[j][0]) for j in range(n)])
            la = [log[v] for v in fb]                                  # log table gather (TB / stream tile)
            rows = [(la[j], log[g[i + 1]]) for j in range(n) for i in range(nsym)]
            sm = await self.alu(0, rows)
            tm = await self.alu(1, [(v, 255) for v in sm])
            mm = await self.alu(18, list(zip(sm, tm)))                 # unsigned min wraps out the >= 255 case
            prod = [exp[v] for v in mm]                                # exp table gather
            nz = await self.alu(10, [(v, 0) for v in fb])              # fb != 0
            mask = await self.alu(1, [(0, v) for v in nz])             # 0 - nz = all ones
            prod = await self.alu(2, [(prod[j * nsym + i], mask[j]) for j in range(n) for i in range(nsym)])
            shifted = [r[j][1:] + [0] for j in range(n)]
            flat = await self.alu(4, [(shifted[j][i], prod[j * nsym + i]) for j in range(n) for i in range(nsym)])
            r = [flat[j * nsym:(j + 1) * nsym] for j in range(n)]
        for j in range(n):
            assert r[j] == golden.rs_parity(msgs[j], nsym), (j, r[j])
            assert golden.rs_syndromes(msgs[j] + r[j], nsym) == [0] * nsym
        self.report.record('K24', f'Reed-Solomon RS({k + nsym},{k}) encoder over GF(2^8) (log/exp, XOR, min on BCT)',
                           checked=n, exact=True,
                           note='log/exp table gathers done by the TB; syndromes of the codeword are zero')

    # ---- workaround kernels for the PCR cost data ---------------------------------------------------
    async def rotr(self, xs, n):
        r = await self.alu(7, [(x, n) for x in xs])
        l = await self.alu(6, [(x, 32 - n) for x in xs])
        return await self.alu(3, list(zip(r, l)))

    async def k41_rotation(self):
        xs = [self.rng.randrange(0, 1 << 32) for _ in range(8)]
        before = self.ops
        res = {}
        for n in (2, 13, 22, 6, 11, 25, 7, 18, 17, 19):
            res[n] = await self.rotr(xs, n)
        shr3 = await self.alu(7, [(x, 3) for x in xs])
        shr10 = await self.alu(7, [(x, 10) for x in xs])
        for i, x in enumerate(xs):
            S0, S1, s0, s1 = golden.sha_sigma(x)
            assert res[2][i] ^ res[13][i] ^ res[22][i] == S0
            assert res[6][i] ^ res[11][i] ^ res[25][i] == S1
            assert res[7][i] ^ res[18][i] ^ shr3[i] == s0
            assert res[17][i] ^ res[19][i] ^ shr10[i] == s1
        per_rot = (self.ops - before) / (len(xs) * 10)             # ~3 ops per rotation (no PCR-001)
        self.report.record('K41', 'SHA-256 sigma functions (rotate = 2 shifts + OR on BCT ALU)',
                           checked=len(xs) * 4, exact=True,
                           note=f'{per_rot:.1f} ALU ops per 32-bit rotation without PCR-001 (1 with it); '
                                'full compression not run')

    async def k42_division(self, bits=8):
        n = 12
        num = [self.rng.randrange(0, 1 << bits) for _ in range(n)]
        den = [self.rng.randrange(1, 1 << bits) for _ in range(n)]
        before = self.ops
        rem, quo = [0] * n, [0] * n
        for i in reversed(range(bits)):
            sh = await self.alu(7, [(v, i) for v in num])
            bit = await self.alu(2, [(v, 1) for v in sh])
            r2 = await self.op(3, 8, [(r, 1, b) for r, b in zip(rem, bit)])           # (r << 1) + bit
            t = await self.alu(1, list(zip(r2, den)))                                  # r2 - d (wraps)
            rem = await self.alu(18, list(zip(r2, t)))                                 # unsigned min
            ge = await self.alu(14, list(zip(r2, den)))                                # r2 >= d
            quo = await self.op(3, 8, [(q, 1, g) for q, g in zip(quo, ge)])
        assert quo == [a // b for a, b in zip(num, den)] and rem == [a % b for a, b in zip(num, den)]
        per_iter = (self.ops - before) / (bits * n)
        self.report.record('K42', f'Integer division {bits}-bit (restoring shift-subtract on ALU/ext FU)',
                           checked=n, exact=True,
                           note=f'{per_iter:.0f} ops per quotient bit, {per_iter * 32:.0f} ops for 32 bits; '
                                'PCR-002 gives 1 divider op')

    async def k43_rng(self):
        n = 8
        seeds = [self.rng.randrange(1, 1 << 32) for _ in range(n)]
        x = seeds
        want = seeds
        before = self.ops
        for _ in range(3):
            a = await self.alu(6, [(v, 13) for v in x]); x = await self.alu(4, list(zip(x, a)))
            b = await self.alu(7, [(v, 17) for v in x]); x = await self.alu(4, list(zip(x, b)))
            c = await self.alu(6, [(v, 5) for v in x]); x = await self.alu(4, list(zip(x, c)))
            want = [golden.xorshift32(v) for v in want]
            assert x == want, (x, want)
        per_step = (self.ops - before) / (3 * n)
        self.report.record('K43', 'xorshift32 pseudo-random generator (shift/XOR on ALU)', checked=3 * n,
                           exact=True, note=f'{per_step:.0f} ALU ops per 32-bit random word; '
                                            'PCR-003 gives 1 per word and per-context seeds')

    async def body(self):
        import os
        names = os.environ.get('KERNEL_ONLY')
        order = ['k07_int4_dense', 'k32_spmv', 'k26_median3x3', 'k17_iir', 'k24_crc32c', 'k24_reed_solomon',
                 'k41_rotation', 'k42_division', 'k43_rng']
        for name in (names.split(',') if names else order):
            await getattr(self, name)()
        self.report.write()
        self.coverage.hit('kernels')
