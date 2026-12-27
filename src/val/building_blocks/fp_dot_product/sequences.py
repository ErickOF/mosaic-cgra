"""Special values, cancellation, rounding edges, four-state and seeded-random requests."""

import random
from pyuvm import uvm_sequence
from mosaic_uvm.logic import bits
from fp_dot_product.transaction import DotItem, INPUTS

FP16 = dict(one=0x3c00, max=0x7bff, tiny=0x0001, inf=0x7c00, qnan=0x7e00, snan=0x7c01)
BF16 = dict(one=0x3f80, max=0x7f7f, tiny=0x0001, inf=0x7f80, qnan=0x7fc0, snan=0x7f81)


class DotSequence(uvm_sequence):
    def __init__(self, config):
        super().__init__('fp_dot_product_sequence')
        self.c = config
        self.rng = random.Random(config.seed)

    async def request(self, label, *, a=(), b=(), bf16=0, mask=None, accumulate=0,
                      accumulator=0, enable=1, random=False, **overrides):
        n = self.c.num_terms
        a, b = list(a) + [0] * (n - len(a)), list(b) + [0] * (n - len(b))
        values = dict(i_enable=enable, i_bf16=bf16,
                      i_term_mask=(1 << n) - 1 if mask is None else mask,
                      i_operand_a=sum(v << 16 * k for k, v in enumerate(a[:n])),
                      i_operand_b=sum(v << 16 * k for k, v in enumerate(b[:n])),
                      i_accumulate=accumulate, i_accumulator=accumulator)
        values.update(overrides)
        ports = {name: bits(v, self.c.widths[name]) for name, v in values.items()}
        item = DotItem(label, ports, random=random)
        await self.start_item(item)
        await self.finish_item(item)

    def words(self, bf16):
        w = BF16 if bf16 else FP16
        sign = 0x8000
        base = list(w.values()) + [0, sign, w['one'] | sign, w['max'] | sign, w['tiny'] | sign,
                                   w['inf'] | sign, 0x0200 if not bf16 else 0x0040]
        return base

    async def directed(self):
        n = self.c.num_terms
        for bf16 in (0, 1):
            w = BF16 if bf16 else FP16
            words = self.words(bf16)
            for x in words:
                for y in words:
                    await self.request('special', a=[x], b=[y], bf16=bf16, mask=1)
            # a*b + (-a)*b cancels exactly to +0; empty and partial masks.
            if n >= 2:
                await self.request('cancellation', a=[w['one'], w['one'] | 0x8000],
                                   b=[w['max'], w['max']], bf16=bf16, mask=3)
                await self.request('cancellation', a=[w['inf'], w['inf'] | 0x8000],
                                   b=[w['one'], w['one']], bf16=bf16, mask=3)
            await self.request('cancellation', a=[w['one']], b=[w['one']], bf16=bf16, mask=1,
                               accumulate=1, accumulator=0xbf800000)
            await self.request('empty', a=[w['one']] * n, b=[w['one']] * n, bf16=bf16, mask=0)
            await self.request('empty', bf16=bf16, mask=0, accumulate=1,
                               accumulator=0x00000001)
            # Overflow from the accumulator, rounding at the binary32 grid.
            await self.request('overflow', a=[w['max']], b=[w['max']], bf16=bf16,
                               accumulate=1, accumulator=0x7f7fffff, mask=1)
            await self.request('rounding', a=[w['one']] * n, b=[0x0001] * n, bf16=bf16,
                               accumulate=1, accumulator=0x4b800000)
            for acc in (0x7fc00000, 0x7f800001, 0xff800000, 0x00000000, 0x80000000,
                        0x007fffff, 0x3f800000):
                await self.request('accumulator', a=[w['one']], b=[w['one']], bf16=bf16,
                                   accumulate=1, accumulator=acc, mask=1)
        # BF16 products below the binary32 subnormal range underflow.
        await self.request('underflow', a=[0x0081], b=[0x0081], bf16=1, mask=1)
        await self.request('underflow', a=[0x00ff], b=[0x3f81], bf16=1, mask=1)

    async def unknowns(self):
        c = self.c
        for state in 'xz':
            await self.request('disabled_unknown', enable=0,
                               i_operand_a=state * 16 * c.num_terms,
                               i_operand_b=state * 16 * c.num_terms, i_bf16=state)
            await self.request('unknown_enable', i_enable=state, a=[FP16['one']],
                               b=[FP16['one']])

    async def body(self):
        n = self.c.num_terms
        await self.request('disabled', enable=0, a=[FP16['one']], b=[FP16['one']])
        await self.directed()
        await self.unknowns()
        for index in range(self.c.random_cycles):
            bf16 = index & 1
            pool = self.words(bf16)
            pick = lambda: (self.rng.choice(pool) if self.rng.random() < 0.2  # noqa: E731
                            else self.rng.getrandbits(16))
            await self.request('random', a=[pick() for _ in range(n)],
                               b=[pick() for _ in range(n)], bf16=bf16,
                               mask=self.rng.getrandbits(n), accumulate=self.rng.getrandbits(1),
                               accumulator=self.rng.getrandbits(32), random=True)
        await self.request('final_disabled', enable=0)
