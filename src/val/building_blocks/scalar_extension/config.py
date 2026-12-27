"""Reproducible extension-FU geometry, feature expectations and observation policy."""

from dataclasses import dataclass
from decimal import Decimal
import os
from pathlib import Path
from scalar_extension.transaction import INPUTS, OUTPUTS

DEFAULTS = dict(
    DATA_WIDTH=32, SUPPORT_SATURATION=1, SUPPORT_BITMANIP=1, SUPPORT_FUSED=1, OPCODE_WIDTH=5
)


@dataclass(frozen=True)
class ExtensionConfig:
    width: int
    saturation: int
    bitmanip: int
    fused: int
    opcode_width: int
    seed: int
    random_cycles: int
    check_internals: bool
    coverage_file: Path
    settle_ns: Decimal

    @classmethod
    def from_environment(cls):
        def read(name, default):
            return int(os.getenv('SCALAR_EXTENSION_' + name, str(default)), 0)

        result = Path(os.getenv('COCOTB_RESULTS_FILE', 'build/scalar_extension/results.xml'))
        c = cls(
            *(read(name, value) for name, value in DEFAULTS.items()),
            read('SEED', 20261215),
            read('RANDOM_CYCLES', 2000),
            bool(read('CHECK_INTERNALS', 1)),
            Path(
                os.getenv(
                    'SCALAR_EXTENSION_COVERAGE_FILE', str(result.with_name('coverage.json'))
                )
            ),
            Decimal(os.getenv('TEST_SETTLE_NS', '0')),
        )
        assert c.width >= 1 and c.opcode_width == 5
        assert {c.saturation, c.bitmanip, c.fused} <= {0, 1}
        assert c.random_cycles >= 1000 and c.settle_ns >= 0
        return c

    @property
    def parameters(self):
        values = (self.width, self.saturation, self.bitmanip, self.fused, self.opcode_width)
        return dict(zip(DEFAULTS, values, strict=True))

    @property
    def mask(self):
        return (1 << self.width) - 1

    @property
    def position_bits(self):
        return max(1, (self.width - 1).bit_length())

    @property
    def length_bits(self):
        return max(1, self.width.bit_length())

    @property
    def field_fits(self):
        return self.width >= self.position_bits + self.length_bits

    @property
    def widths(self):
        return dict.fromkeys((*INPUTS, *OUTPUTS), 1) | dict(
            i_operand_a=self.width,
            i_operand_b=self.width,
            i_operand_c=self.width,
            i_opcode=5,
            o_result=self.width,
        )
