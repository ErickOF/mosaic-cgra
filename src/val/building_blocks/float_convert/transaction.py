"""Four-state combinational requests and passive port observations."""

from dataclasses import dataclass
from pyuvm import uvm_sequence_item

INPUTS = ('i_enable', 'i_round', 'i_fixed', 'i_fixed_signed', 'i_saturate', 'i_float')
OUTPUTS = ('o_float', 'o_float_inexact', 'o_float_overflow', 'o_fixed', 'o_fixed_inexact',
           'o_fixed_saturated', 'o_nan')


class ConvertItem(uvm_sequence_item):
    def __init__(self, label, ports, *, random=False):
        super().__init__(label)
        self.ports = ports
        self.random = random


@dataclass(frozen=True)
class Observation:
    ports: dict[str, str]
    item: ConvertItem
    stage: str
