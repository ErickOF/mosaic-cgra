"""Shared pieces of the kernel suite: report file, tolerance checks and coverage."""
import json
import os
from pathlib import Path


def signed(value, width):
    value &= (1 << width) - 1
    return value - (1 << width) if value >> (width - 1) else value


class Report:
    """One row per kernel: id, name, status and the numbers behind the verdict."""

    def __init__(self, tile):
        self.tile = tile
        self.rows = []
        self.path = Path(os.getenv('KERNEL_REPORT_FILE', f'build/kernels/{tile}.json'))

    def record(self, kid, name, *, checked, max_error=0, tolerance=0, exact=True, note=''):
        row = dict(id=kid, kernel=name, tile=self.tile, status='PASS', checked=checked,
                   max_error=max_error, tolerance=tolerance, exact=exact, note=note)
        self.rows.append(row)
        return row

    def write(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(dict(tile=self.tile, kernels=self.rows), indent=2) + '\n')


def close(name, got, want, tolerance, report_row=None):
    """Assert an elementwise bound; returns the largest absolute error."""
    assert len(got) == len(want), (name, len(got), len(want))
    worst = 0.0
    for index, (g, w) in enumerate(zip(got, want)):
        error = abs(g - w)
        worst = max(worst, error)
        assert error <= tolerance, (name, index, g, w, error, tolerance)
    return worst
