#!/usr/bin/env bash
# Install the pinned open-source tools used by flows/open.
#
#   yowasp-yosys  Yosys 0.72 with the yosys-slang SystemVerilog frontend (WASM).
#                 It only elaborates the RTL to RTLIL.
#   yosys         Native Yosys 0.72 (conda-forge) for synthesis and mapping.
#   openroad      OpenROAD 2.0-12381 with OpenSTA (litex-hub) for timing,
#                 power, area and optional placement.
#
# usage: tools.sh DESTINATION
set -euo pipefail

dest=$(realpath -m "${1:?usage: tools.sh DESTINATION}")
mkdir -p "$dest"
mm="$dest/bin/micromamba"
if [[ ! -x "$mm" ]]; then
    mkdir -p "$dest/bin"
    curl -fsSL https://github.com/mamba-org/micromamba-releases/releases/download/2.10.0-0/micromamba-linux-64 \
        -o "$mm.tmp"
    chmod +x "$mm.tmp"
    mv "$mm.tmp" "$mm"
fi
export MAMBA_ROOT_PREFIX="$dest/mamba"

if [[ ! -x "$dest/yosys/bin/yosys" ]]; then
    "$mm" create -q -y -p "$dest/yosys" -c conda-forge "yosys=0.72"
fi
if [[ ! -x "$dest/openroad/bin/openroad" ]]; then
    # This build links against fmt 8 and Python 3.10.
    "$mm" create -q -y -p "$dest/openroad" -c litex-hub -c conda-forge \
        -c https://repo.anaconda.com/pkgs/main \
        "openroad=2.0_12381_g01bba3695" "python=3.10" "fmt=8"
fi
if [[ ! -x "$dest/yowasp/bin/yowasp-yosys" ]]; then
    python3 -m venv "$dest/yowasp"
    "$dest/yowasp/bin/pip" install -q "yowasp-yosys==0.72.0.0.post1310"
fi

"$dest/yosys/bin/yosys" -V
"$dest/openroad/bin/openroad" -version
"$dest/yowasp/bin/yowasp-yosys" -V
