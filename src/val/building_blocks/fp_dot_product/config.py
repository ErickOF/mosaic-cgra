"""Reproducible dot-product geometry and observation policy."""

from dataclasses import dataclass
from decimal import Decimal
import os
from pathlib import Path
from fp_dot_product.transaction import INPUTS, OUTPUTS

DEFAULTS = dict(NUM_TERMS=4)


@dataclass(frozen=True)
class DotConfig:
    num_terms: int
    seed: int
    random_cycles: int
    coverage_file: Path
    settle_ns: Decimal

    @classmethod
    def from_environment(cls):
        def read(name, default):
            return int(os.getenv('FP_DOT_PRODUCT_' + name, str(default)), 0)

        result = Path(os.getenv('COCOTB_RESULTS_FILE', 'build/fp_dot_product/results.xml'))
        c = cls(read('NUM_TERMS', 4), read('SEED', 20261218), read('RANDOM_CYCLES', 2000),
                Path(os.getenv('FP_DOT_PRODUCT_COVERAGE_FILE',
                               str(result.with_name('coverage.json')))),
                Decimal(os.getenv('TEST_SETTLE_NS', '0')))
        assert 1 <= c.num_terms <= 64 and c.random_cycles >= 1000 and c.settle_ns >= 0
        return c

    @property
    def parameters(self):
        return dict(NUM_TERMS=self.num_terms)

    @property
    def widths(self):
        n = self.num_terms
        return dict.fromkeys((*INPUTS, *OUTPUTS), 1) | dict(
            i_term_mask=n, i_operand_a=16 * n, i_operand_b=16 * n, i_accumulator=32,
            o_result=32)
