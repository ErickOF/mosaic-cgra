"""Four-state combinational requests and passive port observations."""

from dataclasses import dataclass
from pyuvm import uvm_sequence_item

INPUTS = ('i_enable', 'i_bf16', 'i_term_mask', 'i_operand_a', 'i_operand_b', 'i_accumulate',
          'i_accumulator')
OUTPUTS = ('o_result', 'o_invalid', 'o_overflow', 'o_underflow', 'o_inexact')


class DotItem(uvm_sequence_item):
    def __init__(self, label, ports, *, random=False):
        super().__init__(label)
        self.ports = ports
        self.random = random


@dataclass(frozen=True)
class Observation:
    ports: dict[str, str]
    item: DotItem
    stage: str
