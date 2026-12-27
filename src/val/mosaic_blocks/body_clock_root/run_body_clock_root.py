"""Compile and run tb_body_clock_root.sv with Icarus. Prints PASS or stops with an error."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
HERE = Path(__file__).resolve().parent
RTL = HERE.parents[2] / 'rtl'
BIN = Path(os.environ.get('ICARUS_BIN_DIR') or Path(shutil.which('iverilog') or '/usr/bin/iverilog').parent)


def main():
    with tempfile.TemporaryDirectory() as build:
        image = Path(build) / 'tb.vvp'
        subprocess.run([str(BIN / 'iverilog'), '-g2012', '-s', 'tb_body_clock_root', '-o', str(image),
            str(RTL / 'common/clock_gate.sv'), str(RTL / 'mosaic_blocks/body_clock_root.sv'),
            str(HERE / 'tb_body_clock_root.sv')], check=True)
        text = subprocess.run([str(BIN / 'vvp'), str(image)], check=True, capture_output=True, text=True).stdout
    print(text, end='')
    if 'PASS ' not in text or 'ERROR' in text:
        raise SystemExit('body_clock_root FAILED')


if __name__ == '__main__':
    main()
