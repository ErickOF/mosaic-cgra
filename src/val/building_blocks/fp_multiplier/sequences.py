"""Operand-class crosses, rounding boundaries, four-state and seeded-random requests."""

from itertools import product
import random
from pyuvm import uvm_sequence
from mosaic_uvm.logic import bits
from fp_multiplier.transaction import FpItem, INPUTS


class FpSequence(uvm_sequence):
    def __init__(self, config):
        super().__init__('fp_multiplier_sequence')
        self.c = config
        self.rng = random.Random(config.seed)

    async def request(self, label, *, a=0, b=0, enable=1, random=False, **overrides):
        values = dict(zip(INPUTS, (enable, a, b), strict=True))
        values.update(overrides)
        ports = {name: bits(v, self.c.widths[name]) for name, v in values.items()}
        item = FpItem(label, ports, random=random)
        await self.start_item(item)
        await self.finish_item(item)

    def word(self, sign, exponent, fraction):
        c = self.c
        return (sign << (c.exp_width + c.mantissa_width)) | (exponent << c.mantissa_width) | fraction

    def representatives(self):
        """A few words of every class, with both signs."""
        c = self.c
        e, f = c.exp_width, c.mantissa_width
        emax, top = (1 << e) - 1, (1 << f) - 1
        bias = (1 << (e - 1)) - 1
        words = []
        for sign in range(2):
            words += [self.word(sign, 0, 0),                       # zero
                      self.word(sign, 0, 1), self.word(sign, 0, top),  # subnormal
                      self.word(sign, 0, 1 << (f - 1)),
                      self.word(sign, 1, 0), self.word(sign, bias, 0),  # normal
                      self.word(sign, bias, top), self.word(sign, emax - 1, top),
                      self.word(sign, bias + 1, 1),
                      self.word(sign, emax, 0),                     # infinity
                      self.word(sign, emax, 1 << (f - 1)),          # quiet NaN
                      self.word(sign, emax, top)]
            if f > 1:
                words += [self.word(sign, emax, 1), self.word(sign, emax, top >> 1)]  # sNaN
        return words

    async def directed(self):
        c = self.c
        e, f = c.exp_width, c.mantissa_width
        bias = (1 << (e - 1)) - 1
        words = self.representatives()
        for a, b in product(words, repeat=2):
            await self.request('class_cross', a=a, b=b)
        # Exact halfway products: (1 + 2^-k)(1 + 2^-(f+1-k)) sits midway between
        # representable neighbours and must round to the even one.
        for k in range(1, f + 1):
            for exponent in (bias, 1, (1 << e) - 2):
                a = self.word(0, bias, 1 << (f - k))
                b = self.word(0, exponent, 1 << (k - 1))
                await self.request('tie', a=a, b=b)
                await self.request('tie', a=a | (1 << (e + f)), b=b)
        # Products that cross the normal/subnormal boundary and the overflow edge.
        for step in range(-f - 3, 4):
            for fraction in (0, 1, (1 << f) - 1, 1 << (f - 1)):
                low = bias + step - (bias - 1)
                if 1 <= low <= (1 << e) - 2:
                    await self.request('underflow_edge', a=self.word(0, low, fraction),
                                       b=self.word(1, 1, (1 << f) - 1))
                high = (1 << e) - 2 - step
                if 1 <= high <= (1 << e) - 2:
                    await self.request('overflow_edge', a=self.word(0, high, fraction),
                                       b=self.word(0, bias + 1, (1 << f) - 1))

    async def unknowns(self):
        c = self.c
        for state in 'xz':
            await self.request('disabled_unknown', enable=0, i_operand_a=state * c.width,
                               i_operand_b=state * c.width)
            await self.request('unknown_enable', i_enable=state, a=self.word(0, 1, 1), b=1)
            await self.request('unknown_enable_operands', i_enable=state,
                               i_operand_a=state * c.width, i_operand_b=state * c.width)

    async def body(self):
        await self.request('disabled', enable=0, a=self.word(0, 1, 1), b=self.word(0, 1, 1))
        await self.directed()
        await self.unknowns()
        words = self.representatives()
        for index in range(self.c.random_cycles):
            if index % 4 == 0:
                a, b = self.rng.choice(words), self.rng.getrandbits(self.c.width)
            else:
                a, b = self.rng.getrandbits(self.c.width), self.rng.getrandbits(self.c.width)
            await self.request('random', a=a, b=b, random=True)
        await self.request('final_disabled', enable=0)
