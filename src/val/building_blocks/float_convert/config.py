"""Reproducible conversion geometry and observation policy."""

from dataclasses import dataclass
from decimal import Decimal
import os
from pathlib import Path
from float_convert.transaction import INPUTS, OUTPUTS

DEFAULTS = dict(EXP_WIDTH=5, MANTISSA_WIDTH=10, FIXED_WIDTH=16, FRACTION_WIDTH=8)


@dataclass(frozen=True)
class ConvertConfig:
    exp_width: int
    mantissa_width: int
    fixed_width: int
    fraction_width: int
    seed: int
    random_cycles: int
    coverage_file: Path
    settle_ns: Decimal

    @classmethod
    def from_environment(cls):
        def read(name, default):
            return int(os.getenv('FLOAT_CONVERT_' + name, str(default)), 0)

        result = Path(os.getenv('COCOTB_RESULTS_FILE', 'build/float_convert/results.xml'))
        c = cls(
            *(read(name, value) for name, value in DEFAULTS.items()),
            read('SEED', 20261216),
            read('RANDOM_CYCLES', 2000),
            Path(os.getenv('FLOAT_CONVERT_COVERAGE_FILE', str(result.with_name('coverage.json')))),
            Decimal(os.getenv('TEST_SETTLE_NS', '0')),
        )
        assert c.random_cycles >= 1000 and c.settle_ns >= 0
        return c

    @property
    def parameters(self):
        return dict(EXP_WIDTH=self.exp_width, MANTISSA_WIDTH=self.mantissa_width,
                    FIXED_WIDTH=self.fixed_width, FRACTION_WIDTH=self.fraction_width)

    @property
    def width(self):
        return 1 + self.exp_width + self.mantissa_width

    @property
    def widths(self):
        return dict.fromkeys((*INPUTS, *OUTPUTS), 1) | dict(
            i_fixed=self.fixed_width, o_fixed=self.fixed_width,
            i_float=self.width, o_float=self.width)
