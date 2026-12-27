"""Reproducible dot-product geometry and observation policy."""

from dataclasses import dataclass
from decimal import Decimal
import os
from pathlib import Path
from vector_fp32.transaction import INPUTS, OUTPUTS

DEFAULTS = dict(NUM_LANES=4)


@dataclass(frozen=True)
class Fp32Config:
    num_lanes: int
    seed: int
    random_cycles: int
    coverage_file: Path
    settle_ns: Decimal

    @classmethod
    def from_environment(cls):
        def read(name, default):
            return int(os.getenv('VECTOR_FP32_' + name, str(default)), 0)

        result = Path(os.getenv('COCOTB_RESULTS_FILE', 'build/vector_fp32/results.xml'))
        c = cls(read('NUM_LANES', 4), read('SEED', 20261218), read('RANDOM_CYCLES', 2000),
                Path(os.getenv('VECTOR_FP32_COVERAGE_FILE',
                               str(result.with_name('coverage.json')))),
                Decimal(os.getenv('TEST_SETTLE_NS', '0')))
        assert 1 <= c.num_lanes <= 64 and c.random_cycles >= 1000 and c.settle_ns >= 0
        return c

    @property
    def parameters(self):
        return dict(NUM_LANES=self.num_lanes)

    @property
    def widths(self):
        n = self.num_lanes
        return dict.fromkeys((*INPUTS, *OUTPUTS), 1) | dict(
            i_opcode=5, i_mask=n, i_operand_a=32 * n, i_operand_b=32 * n,
            i_operand_c=32 * n, o_vector=32 * n, o_scalar=32, o_invalid=n, o_overflow=n,
            o_inexact=n)
