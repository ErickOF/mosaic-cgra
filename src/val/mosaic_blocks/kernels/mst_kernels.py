"""Kernel programs for the MST: gather, scatter-atomic and 2D-affine patterns that the compute kernels
need. Memory is the tile suite's scratchpad peer; the tile suite's independent model checks every
transfer, and each kernel adds an algorithm-level golden check on the resulting data."""
import os
import random
from collections import Counter, deque
from kernels import golden
from kernels.common import Report
from mst.sequences import MstSequence


class MstKernels(MstSequence):
    def __init__(self, config, report=None):
        super().__init__(config)
        self.report = report or Report('mst')

    def put(self, address, values, width):
        for k, v in enumerate(values):
            self.mem[address + k * width:address + (k + 1) * width] = (v & ((1 << 8 * width) - 1)).to_bytes(width, 'little')

    def get(self, address, count, width):
        return [int.from_bytes(self.mem[address + k * width:address + (k + 1) * width], 'little') for k in range(count)]

    def indexed(self, mode, *, count, base, index_base, index_log2, size, window, stride=None, atomic=0, signed_mode=0):
        d = self.descriptor(mode, count=count, source=base, destination=base, source_log2=size)
        d['mode'].update(address_mode=5, index_log2=index_log2)
        side = 'source' if mode == 0 else 'destination'
        d[side].update(inner_stride=stride or (1 << size), outer_stride=window, index_base=index_base)
        if atomic:
            d['format'].update(atomic_op=atomic, signed_mode=signed_mode)
        return d

    async def gather(self, table_base, indices, size, window, index_base):
        wide = int(self.c.aliases['MY'] > 1)
        self.put(index_base, indices, 1 << wide)
        d = self.indexed(0, count=len(indices), base=table_base, index_base=index_base, index_log2=wide,
                         size=size, window=window)
        before = len(self.outputs)
        await self.transfer(d)
        got = [data for g, ch, data, meta in self.outputs[before:] if g == 'data' and ch == 0]
        return got

    async def k15_embedding(self):
        size = 2
        vocab, dim, tokens = 32, 4, 12
        table = [self.rng.getrandbits(32) for _ in range(vocab * dim)]
        self.put(8192, table, 4)
        ids = [self.rng.randrange(vocab) for _ in range(tokens)]
        indices = [t * dim + j for t in ids for j in range(dim)]       # row gather = dim consecutive indices
        got = await self.gather(8192, indices, size, vocab * dim * 4, 12288)
        want = [table[i] for i in indices]
        assert got == want, (got[:4], want[:4])
        self.report.record('K15', 'Embedding lookup (gather of 12 rows x 4 words through an index table)',
                           checked=len(want), exact=True, note='row index expansion (id*dim+j) done by the TB')

    async def k27_histogram(self):
        size, bins, n = 1, 16, 48
        pixels = [self.rng.randrange(256) for _ in range(n)]
        index_base, hist = 12400, 9000
        self.put(hist, [0] * bins, 2)
        wide = int(self.c.aliases['MY'] > 1)
        self.put(index_base, [p >> 4 for p in pixels], 1 << wide)
        d = self.indexed(1, count=n, base=hist, index_base=index_base, index_log2=wide, size=size,
                         window=bins << size, atomic=1)
        await self.transfer(d, values=[1] * n)
        got = self.get(hist, bins, 2)
        counts = Counter(p >> 4 for p in pixels)
        assert got == [counts.get(b, 0) for b in range(bins)], (got, counts)
        self.report.record('K27', 'Histogram (scatter with atomic ADD, repeated bins)', checked=bins, exact=True)

    async def k32_spmv_gather(self):
        size, rows, cols = 2, 8, 16
        x = [self.rng.getrandbits(16) for _ in range(cols)]
        self.put(8192, x, 4)
        col_idx = [self.rng.randrange(cols) for _ in range(rows * 3)]
        got = await self.gather(8192, col_idx, size, cols * 4, 12288)
        assert got == [x[c] for c in col_idx]
        self.report.record('K32', 'SpMV CSR operand gather x[col_idx] (products/row sums run on the BCT kernel K32)',
                           checked=len(col_idx), exact=True)

    async def k40_bfs(self):
        n = 16
        adj = {v: sorted({self.rng.randrange(n) for _ in range(3)} - {v}) for v in range(n)}
        INF, dist_base, table = 255, 9100, 12500
        dist = [INF] * n
        dist[0] = 0
        self.put(dist_base, dist, 1)
        wide = int(self.c.aliases['MY'] > 1)
        level = 0
        while True:
            frontier = [v for v in range(n) if self.get(dist_base, n, 1)[v] == level]
            nbrs = [u for v in frontier for u in adj[v]]
            if not nbrs:
                break
            self.put(table, nbrs, 1 << wide)
            d = self.indexed(1, count=len(nbrs), base=dist_base, index_base=table, index_log2=wide, size=0,
                             window=n, atomic=2)           # atomic unsigned MIN of level + 1
            await self.transfer(d, values=[level + 1] * len(nbrs))
            level += 1
        want = [INF] * n
        want[0] = 0
        queue = deque([0])
        while queue:
            v = queue.popleft()
            for u in adj[v]:
                if want[u] == INF:
                    want[u] = want[v] + 1
                    queue.append(u)
        got = self.get(dist_base, n, 1)
        assert got == want, (got, want)
        self.report.record('K40', f'BFS level-synchronous ({level} levels, scatter with atomic MIN)', checked=n,
                           exact=True, note='frontier selection/compaction done by the TB (BCT/CPT role)')

    async def k34_window_loads(self):
        """Stencil operand windows (Jacobi, Sobel, convolution): 2D affine loads of shifted rectangles."""
        size, w, h = 0, 16, 8
        img = [self.rng.randrange(256) for _ in range(w * h)]
        base = 20000
        self.put(base, img, 1)
        checked = 0
        for dy, dx in ((0, 1), (1, 0), (1, 2), (2, 1)):
            d = self.descriptor(0, count=w - 2, source=base + dy * w + dx, source_log2=size)
            d['mode']['address_mode'] = 2
            d['source'].update(inner_stride=1, outer_stride=w)
            d['control'].update(outer_count=h - 2)
            before = len(self.outputs)
            await self.transfer(d)
            got = [data & 0xFF for g, ch, data, meta in self.outputs[before:] if g == 'data' and ch == 0]
            want = [img[(y + dy) * w + x + dx] for y in range(h - 2) for x in range(w - 2)]
            assert got == want, (dy, dx, got[:6], want[:6])
            checked += len(want)
        self.report.record('K34', 'Stencil windows (4 shifted 2D rectangles for Jacobi/Sobel/conv)', checked=checked,
                           exact=True, note='compute side runs on the VCT kernels K34/K25')

    async def body(self):
        await self.setup()
        names = os.environ.get('KERNEL_ONLY')
        order = ['k15_embedding', 'k27_histogram', 'k32_spmv_gather', 'k40_bfs', 'k34_window_loads']
        for name in (names.split(',') if names else order):
            await getattr(self, name)()
        self.report.write()
        self.coverage.hit('kernels')
