"""Boundary values in both directions, four-state and seeded-random requests."""

import random
from pyuvm import uvm_sequence
from mosaic_uvm.logic import bits
from float_convert.transaction import ConvertItem, INPUTS


class ConvertSequence(uvm_sequence):
    def __init__(self, config):
        super().__init__('float_convert_sequence')
        self.c = config
        self.rng = random.Random(config.seed)

    async def request(self, label, *, enable=1, nearest=1, fixed=0, signed=1, saturate=0,
                      word=0, random=False, **overrides):
        values = dict(zip(INPUTS, (enable, nearest, fixed, signed, saturate, word), strict=True))
        values.update(overrides)
        ports = {name: bits(v, self.c.widths[name]) for name, v in values.items()}
        item = ConvertItem(label, ports, random=random)
        await self.start_item(item)
        await self.finish_item(item)

    def word(self, sign, exponent, fraction):
        c = self.c
        return (sign << (c.exp_width + c.mantissa_width)) | (exponent << c.mantissa_width) | fraction

    def floats(self):
        c = self.c
        e, f = c.exp_width, c.mantissa_width
        emax, top = (1 << e) - 1, (1 << f) - 1
        bias = (1 << (e - 1)) - 1
        words = []
        for sign in range(2):
            words += [self.word(sign, 0, 0), self.word(sign, 0, 1), self.word(sign, 0, top),
                      self.word(sign, 1, 0), self.word(sign, bias, 0), self.word(sign, bias, 1),
                      self.word(sign, bias - 1, top), self.word(sign, emax - 1, top),
                      self.word(sign, emax, 0), self.word(sign, emax, 1 << (f - 1)),
                      self.word(sign, emax, top)]
            # Every exponent with a halfway fraction pattern exercises fixed rounding.
            words += [self.word(sign, exp, 1 << (f - 1) | 1) for exp in range(1, emax)]
            words += [self.word(sign, exp, 0) for exp in range(1, emax)]
        return words

    def fixeds(self):
        c = self.c
        w = c.fixed_width
        values = [0, 1, 2, 3, (1 << (w - 1)) - 1, 1 << (w - 1), (1 << w) - 1, (1 << w) - 2]
        values += [1 << b for b in range(w)] + [(1 << b) - 1 for b in range(1, w)]
        # Ties: a leading one, M following bits and a lone half bit.
        values += [((1 << b) | (1 << max(0, b - c.mantissa_width - 1))) & ((1 << w) - 1)
                   for b in range(w)]
        values += [((1 << b) | (3 << max(0, b - c.mantissa_width - 1))) & ((1 << w) - 1)
                   for b in range(w)]
        return values

    async def body(self):
        c = self.c
        await self.request('disabled', enable=0, fixed=3, word=self.word(0, 1, 1))
        floats, fixeds = self.floats(), self.fixeds()
        for nearest in (0, 1):
            for index, word in enumerate(floats):
                fixed = fixeds[index % len(fixeds)]
                for signed in (0, 1):
                    await self.request('directed', nearest=nearest, word=word, fixed=fixed,
                                       signed=signed, saturate=index % 2)
            for index, fixed in enumerate(fixeds):
                for saturate in (0, 1):
                    await self.request('directed_fixed', nearest=nearest, fixed=fixed,
                                       signed=index % 2, saturate=saturate,
                                       word=floats[index % len(floats)])
        for state in 'xz':
            await self.request('disabled_unknown', enable=0, i_fixed=state * c.fixed_width,
                               i_float=state * c.width)
            await self.request('unknown_operand', i_fixed=state * c.fixed_width,
                               i_float=state * c.width)
        for _ in range(c.random_cycles):
            await self.request('random', nearest=self.rng.getrandbits(1),
                               fixed=self.rng.getrandbits(c.fixed_width),
                               signed=self.rng.getrandbits(1),
                               saturate=self.rng.getrandbits(1),
                               word=self.rng.getrandbits(c.width), random=True)
        await self.request('final_disabled', enable=0)
