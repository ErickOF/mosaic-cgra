"""Four-state combinational requests and passive port observations."""

from dataclasses import dataclass
from pyuvm import uvm_sequence_item

INPUTS = ('i_enable', 'i_opcode', 'i_mask', 'i_operand_a', 'i_operand_b', 'i_operand_c',
          'i_signed')
OUTPUTS = ('o_vector', 'o_scalar', 'o_invalid', 'o_overflow', 'o_inexact',
           'o_illegal_operation')


class Fp32Item(uvm_sequence_item):
    def __init__(self, label, ports, *, random=False):
        super().__init__(label)
        self.ports = ports
        self.random = random


@dataclass(frozen=True)
class Observation:
    ports: dict[str, str]
    item: Fp32Item
    stage: str
