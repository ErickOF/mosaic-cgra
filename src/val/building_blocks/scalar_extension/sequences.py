"""Boundary, exhaustive, four-state and seeded-random combinational requests."""

from itertools import product
import random
from pyuvm import uvm_sequence
from mosaic_uvm.logic import bits
from scalar_extension.model import COUNT, Opcode, SATURABLE
from scalar_extension.transaction import ExtensionItem, INPUTS


def exhaustive_count(c):
    return 32 * 4 * (1 << (3 * c.width)) if c.width <= 3 else 0


class ExtensionSequence(uvm_sequence):
    def __init__(self, config):
        super().__init__('scalar_extension_sequence')
        self.c = config
        self.rng = random.Random(config.seed)

    async def request(self, label, *, opcode=0, a=0, b=0, cv=0, signed=0, saturate=0,
                      enable=1, random=False, exhaustive=False, **overrides):
        values = dict(zip(INPUTS, (enable, opcode, a, b, cv, signed, saturate), strict=True))
        values.update(overrides)
        ports = {name: bits(value, self.c.widths[name]) for name, value in values.items()}
        item = ExtensionItem(label, ports, random=random, exhaustive=exhaustive)
        await self.start_item(item)
        await self.finish_item(item)

    def control(self, position, length):
        c = self.c
        return (position % (1 << c.position_bits)) | (
            (length % (1 << c.length_bits)) << c.position_bits) if c.field_fits else 0

    async def directed(self):
        c = self.c
        values = sorted(v for v in {0, 1, 2, c.mask, c.mask - 1, 1 << (c.width - 1),
                                    (1 << (c.width - 1)) - 1} if 0 <= v <= c.mask)
        # Every encoding and control combination, including unsupported modes.
        for op, signed, sat in product(range(32), range(2), range(2)):
            await self.request('opcode_mode', opcode=op, a=c.mask, b=1, cv=1, signed=signed,
                               saturate=sat)
        for op in range(COUNT):
            for signed, sat in product(range(2), range(2) if op in SATURABLE else (0,)):
                for a, b, cv in product(values, repeat=3):
                    await self.request('boundary', opcode=op, a=a, b=b, cv=cv, signed=signed,
                                       saturate=sat)
        amounts = {v for v in (0, 1, 2, c.width - 1, c.width, c.width + 1, c.width + 2, c.mask)
                   if 0 <= v <= c.mask}
        for op, a, amount, signed in product((Opcode.SHIFT_ADD, Opcode.ROUND_SHIFT), values,
                                             sorted(amounts), range(2)):
            await self.request('shift_boundary', opcode=op, a=a, b=amount, cv=1, signed=signed)
        # Bit fields: every position and length, including clipped and empty fields.
        if c.field_fits:
            lengths = range(min(c.width + 2, 1 << c.length_bits))
            positions = range(min(c.width + 2, 1 << c.position_bits))
            for op, position, length, signed in product(
                    (Opcode.BIT_EXTRACT, Opcode.BIT_INSERT), positions, lengths, range(2)):
                for a, b in ((c.mask, 0), (0, c.mask), (0x5555555555555555 & c.mask,
                                                       0xaaaaaaaaaaaaaaaa & c.mask)):
                    await self.request('field', opcode=op, a=a, b=b,
                                       cv=self.control(position, length), signed=signed)
        for index in range(c.width):
            for op in (Opcode.CLZ, Opcode.POPCOUNT):
                await self.request('walking_bit', opcode=op, a=1 << index)
                await self.request('walking_mask', opcode=op, a=(1 << (index + 1)) - 1)

    async def unknowns(self):
        c = self.c
        for state in 'xz':
            for _ in range(8):
                await self.request('disabled_unknown', enable=0, **{
                    name: state * c.widths[name] for name in INPUTS if name != 'i_enable'})
            await self.request('unknown_enable', i_enable=state)
            for index in range(5):
                opcode = ['0'] * 5
                opcode[index] = state
                await self.request('unknown_opcode', i_opcode=''.join(opcode))
            for op in range(COUNT):
                await self.request('unknown_saturate', opcode=op, i_saturate=state)
                await self.request('unknown_signed', opcode=op, a=c.mask, b=1, cv=1,
                                   i_signed=state)
            # Unused operands are isolated, so unknown values cannot reach results.
            for op in (Opcode.ABS, Opcode.NEG, Opcode.CLZ, Opcode.POPCOUNT):
                await self.request('ignored_bc', opcode=op, a=c.mask,
                                   i_operand_b=state * c.width, i_operand_c=state * c.width)
            await self.request('ignored_b', opcode=Opcode.BIT_EXTRACT, a=c.mask,
                               i_operand_b=state * c.width)
            await self.request('ignored_c', opcode=Opcode.ROUND_SHIFT, a=c.mask, b=1,
                               i_operand_c=state * c.width)
            await self.request('illegal_ignores_operands', opcode=31,
                               i_operand_a=state * c.width, i_operand_b=state * c.width,
                               i_operand_c=state * c.width, i_signed=state)

    async def exhaustive(self):
        if not exhaustive_count(self.c):
            return
        values = range(1 << self.c.width)
        for op, signed, sat, a, b, cv in product(range(32), range(2), range(2), values, values,
                                                 values):
            await self.request('exhaustive', opcode=op, a=a, b=b, cv=cv, signed=signed,
                               saturate=sat, exhaustive=True)

    async def body(self):
        await self.directed()
        await self.unknowns()
        await self.exhaustive()
        modes = list(product(range(32), range(2), range(2)))
        self.rng.shuffle(modes)
        for index in range(self.c.random_cycles):
            op, signed, sat = modes[index % len(modes)]
            await self.request('random', opcode=op, a=self.rng.getrandbits(self.c.width),
                               b=self.rng.getrandbits(self.c.width),
                               cv=self.rng.getrandbits(self.c.width), signed=signed,
                               saturate=sat, random=True)
        await self.request('final_disabled', enable=0)
