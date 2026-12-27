"""Special values, rounding edges, reductions, four-state and seeded-random requests."""

import random
from pyuvm import uvm_sequence
from mosaic_uvm.logic import bits
from vector_fp32.transaction import Fp32Item

WORDS = (0x00000000, 0x80000000, 0x3f800000, 0xbf800000, 0x40000000, 0x7f7fffff, 0xff7fffff,
         0x00000001, 0x80000001, 0x007fffff, 0x00800000, 0x7f800000, 0xff800000, 0x7fc00000,
         0x7f800001, 0xffc00000, 0x3f000000, 0x4b000000, 0x4f000000, 0xcf000000, 0x4f800000,
         0x33800000, 0x3effffff, 0x3f7fffff, 0x3fc00000, 0xbfc00000, 0x7e967699, 0x2f800000)
OPS = tuple(range(16, 28))


class Fp32Sequence(uvm_sequence):
    def __init__(self, config):
        super().__init__('vector_fp32_sequence')
        self.c = config
        self.rng = random.Random(config.seed)

    async def request(self, label, op, *, a=(), b=(), c=(), mask=None, signed=0, enable=1,
                      random=False, **overrides):
        n = self.c.num_lanes
        pad = lambda v: list(v) + [0] * (n - len(v))  # noqa: E731
        a, b, c = pad(a), pad(b), pad(c)
        pack = lambda v: sum(x << 32 * k for k, x in enumerate(v[:n]))  # noqa: E731
        values = dict(i_enable=enable, i_opcode=op,
                      i_mask=(1 << n) - 1 if mask is None else mask & ((1 << n) - 1),
                      i_operand_a=pack(a), i_operand_b=pack(b), i_operand_c=pack(c),
                      i_signed=signed)
        values.update(overrides)
        ports = {name: bits(v, self.c.widths[name]) for name, v in values.items()}
        item = Fp32Item(label, ports, random=random)
        await self.start_item(item)
        await self.finish_item(item)

    async def directed(self):
        n = self.c.num_lanes
        for op in OPS:
            for x in WORDS:
                for y in WORDS[::3]:
                    await self.request('special', op, a=[x], b=[y], c=[WORDS[(x ^ y) % 7]],
                                       mask=1, signed=x & 1)
            await self.request('full', op, a=WORDS[:n], b=WORDS[5:5 + n], c=WORDS[9:9 + n])
            await self.request('empty', op, a=WORDS[:n], b=WORDS[:n], mask=0)
            await self.request('partial', op, a=WORDS[2:2 + n], b=WORDS[2:2 + n],
                               c=WORDS[1:1 + n], mask=self.rng.getrandbits(n))
            await self.request('illegal_neighbour', op ^ 1, a=WORDS[:n], b=WORDS[:n])
        await self.request('illegal', 15, a=[1], b=[1])
        await self.request('illegal', 28, a=[1], b=[1])
        # Cancellation, absorption and exact conversions.
        await self.request('cancellation', 26, a=[0x3f800000, 0xbf800000], mask=3)
        await self.request('absorb', 26, a=[0x4b800000, 0x3f800000, 0x3f800000, 0x3f800000],
                           mask=15)
        await self.request('dot', 27, a=[0x3f800000, 0x40000000, 0x40400000, 0x40800000],
                           b=[0x3f800000] * 4)
        await self.request('i2f_big', 24, a=[0x7fffffff, 0x80000001, 0xffffffff, 0x01000001],
                           signed=1)
        await self.request('i2f_big', 24, a=[0x7fffffff, 0x80000001, 0xffffffff, 0x01000001],
                           signed=0)
        await self.request('f2i_edges', 25, a=[0x4f000000, 0xcf000000, 0x3f000000, 0x3fc00000],
                           signed=1)
        await self.request('f2i_edges', 25, a=[0x4f800000, 0xbf800000, 0xbf000000, 0x40200000],
                           signed=0)

    async def unknowns(self):
        n = self.c.num_lanes
        for state in 'xz':
            await self.request('disabled_unknown', 16, enable=0,
                               i_operand_a=state * 32 * n, i_operand_b=state * 32 * n,
                               i_opcode=state * 5, i_mask=state * n)
            await self.request('unknown_enable', 16, i_enable=state, a=[0x3f800000],
                               b=[0x3f800000])

    async def body(self):
        n = self.c.num_lanes
        await self.request('disabled', 16, enable=0, a=[0x3f800000], b=[0x3f800000])
        await self.directed()
        await self.unknowns()
        for index in range(self.c.random_cycles):
            def pick():
                r = self.rng.random()
                if r < 0.25:
                    return self.rng.choice(WORDS)
                if r < 0.5:
                    # Exponents close to each other stress alignment and cancellation.
                    return (self.rng.getrandbits(1) << 31) | ((120 + self.rng.randrange(14)) << 23) \
                        | self.rng.getrandbits(23)
                return self.rng.getrandbits(32)
            op = self.rng.choice(OPS)
            await self.request('random', op, a=[pick() for _ in range(n)],
                               b=[pick() for _ in range(n)], c=[pick() for _ in range(n)],
                               mask=self.rng.getrandbits(n), signed=self.rng.getrandbits(1),
                               random=True)
        await self.request('final_disabled', 16, enable=0)
