"""Run the bad cases of one power request per domain on a small native grid."""

import argparse
import json
from pathlib import Path
import sys
import time

from bundle import generate
from cases import ROOT, architecture, campaign

sys.path.insert(0, str(ROOT / "src/val/lib"))
from mosaic_uvm.regression import (passed_test, require_simulator, run_simulation,
                                   simulator_bin_dir)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/thesis-power-group")
    parser.add_argument("--sim", choices=("vcs", "icarus"), default="vcs")
    parser.add_argument("--sim-bin-dir", type=Path)
    parser.add_argument("--make", default="make")
    parser.add_argument("--compile-args", default="")
    parser.add_argument("--sim-args", default="")
    parser.add_argument("--grid", choices=("2x4", "4x4"), default="2x4",
                        help="4x4 uses the D0 grid; its sweep then covers seven tiles")
    args = parser.parse_args()
    args.sim_bin_dir = simulator_bin_dir(args.sim, args.sim_bin_dir)
    require_simulator(args)
    rows, cols = map(int, args.grid.split("x"))
    output = args.output.resolve()
    bundle, _ = generate(architecture("M", rows=rows, cols=cols), output / "bundles",
                         power=True, power_group=dict(STAGGER_CYCLES=0))
    suite = output / "simulation" / f"{args.grid}-{time.strftime('%Y%m%d-%H%M%S')}"
    suite.mkdir(parents=True)
    (suite / "jobs.json").write_text("[]\n")
    sources = " ".join(str(bundle / p) for p in (bundle / "sources.f").read_text().splitlines())
    result, log, xml, _ = run_simulation(args, ROOT, Path(__file__).parent / "validation",
        "cluster", "test_power_group", "PowerGroupTest", suite, sources,
        environment=dict(THESIS_SEED=str(campaign()["seed"]), THESIS_BUNDLE=str(bundle),
                         THESIS_OUTPUT=str(suite), THESIS_JOBS=str(suite / "jobs.json")))
    if result.returncode:
        print(f"FAIL power group cases: {log}")
        return 1
    passed_test(xml, "PowerGroupTest", "test_power_group")
    for case in json.loads((suite / "power_group.json").read_text()):
        print(f"{case['case']}: {case['status']}")
    print(f"PASS power group cases: {suite / 'power_group.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
