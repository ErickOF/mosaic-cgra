"""Port catalog and provenance of the generated array_runtime wrapper."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
from mosaic_blocks.array.config import ArrayConfig, ROOT


@dataclass(frozen=True)
class ArrayRuntimeConfig(ArrayConfig):
    @classmethod
    def from_environment(cls):
        a = Path(os.getenv('ARRAY_ARTIFACTS', ROOT/'src/gen/array/generated'))
        wrapper = Path(os.getenv('ARRAY_RUNTIME_ARTIFACTS', ROOT/'src/gen/array_runtime/generated'))
        return cls(a, json.loads((a/'manifest.json').read_text()),
            json.loads((wrapper/'ports.json').read_text()),
            int(os.getenv('ARRAY_SEED', '20261028')),
            int(os.getenv('ARRAY_RANDOM_CYCLES', '1000')),
            Path(os.getenv('ARRAY_COVERAGE_FILE', ROOT/'build/array_runtime/coverage.json')))
