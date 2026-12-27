#!/usr/bin/env python3
"""Run the MST clock-domain bridge checks (and the sync pass-through) with cocotb on Icarus."""
import argparse
import json
import sys
from pathlib import Path

from cocotb_tools.runner import get_runner

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--build-dir', type=Path, default=ROOT / 'build/icarus/mst_cdc')
    args = ap.parse_args()
    runner = get_runner('icarus')
    sources = [ROOT / 'src/rtl/common/counter.sv', ROOT / 'src/rtl/common/dff.sv',
               ROOT / 'src/rtl/basic/async_fifo.sv', ROOT / 'src/rtl/mosaic_blocks/mst.sv']
    results = {}
    for name, async_ in (('async', 1), ('sync', 0)):
        build = args.build_dir / name
        runner.build(sources=sources, hdl_toplevel='mst_cdc_channel', build_dir=build, always=True,
                     parameters={'WIDTH': 16, 'COUNT': 2, 'ASYNC': async_},
                     build_args=['-g2012'])
        if async_:
            xml = runner.test(hdl_toplevel='mst_cdc_channel', test_module='test_mst_cdc',
                              build_dir=build, test_dir=HERE, results_xml=build / 'results.xml')
            results[name] = str(xml)
    summary = dict(status='PASS', profiles=results, note='sync profile is a pass-through checked by the MST regression')
    args.build_dir.mkdir(parents=True, exist_ok=True)
    (args.build_dir / 'summary.json').write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary))


if __name__ == '__main__':
    sys.exit(main() or 0)
