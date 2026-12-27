"""Reproducible floating-point format geometry and observation policy."""

from dataclasses import dataclass
from decimal import Decimal
import os
from pathlib import Path
from fp_multiplier.transaction import INPUTS, OUTPUTS

DEFAULTS = dict(EXP_WIDTH=5, MANTISSA_WIDTH=10)


@dataclass(frozen=True)
class FpConfig:
    exp_width: int
    mantissa_width: int
    seed: int
    random_cycles: int
    check_internals: bool
    coverage_file: Path
    settle_ns: Decimal

    @classmethod
    def from_environment(cls):
        def read(name, default):
            return int(os.getenv('FP_MULTIPLIER_' + name, str(default)), 0)

        result = Path(os.getenv('COCOTB_RESULTS_FILE', 'build/fp_multiplier/results.xml'))
        c = cls(
            *(read(name, value) for name, value in DEFAULTS.items()),
            read('SEED', 20261216),
            read('RANDOM_CYCLES', 2000),
            bool(read('CHECK_INTERNALS', 1)),
            Path(os.getenv('FP_MULTIPLIER_COVERAGE_FILE', str(result.with_name('coverage.json')))),
            Decimal(os.getenv('TEST_SETTLE_NS', '0')),
        )
        assert 2 <= c.exp_width <= 11 and 1 <= c.mantissa_width <= 52
        assert c.random_cycles >= 1000 and c.settle_ns >= 0
        return c

    @property
    def parameters(self):
        return dict(EXP_WIDTH=self.exp_width, MANTISSA_WIDTH=self.mantissa_width)

    @property
    def width(self):
        return 1 + self.exp_width + self.mantissa_width

    @property
    def widths(self):
        return dict.fromkeys((*INPUTS, *OUTPUTS), 1) | dict(
            i_operand_a=self.width, i_operand_b=self.width, o_result=self.width)
