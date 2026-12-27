#!/usr/bin/env bash
# Fetch the ASAP7 7 nm predictive PDK views used by the open PPA flow.
#
# ASAP7 (ASU/ARM) is the smallest open process kit. It is predictive and not
# manufacturable; its results are useful for relative comparisons only.
# The views come from OpenROAD-flow-scripts at a pinned commit, so repeated
# runs read identical liberty, LEF and RC data.
#
# usage: fetch_asap7.sh DESTINATION [VT] [CORNER]
#   VT     RVT (default), LVT or SLVT
#   CORNER TT (default), SS or FF
set -euo pipefail

dest=${1:?usage: fetch_asap7.sh DESTINATION [VT] [CORNER]}
vt=${2:-RVT}
corner=${3:-TT}
repo=${ASAP7_ORFS_REPO:-https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts.git}
commit=${ASAP7_ORFS_COMMIT:-1ee90fe7a1193170f59c69f67efd7c32da777b1f}

case $vt in RVT) tag=R ;; LVT) tag=L ;; SLVT) tag=SL ;;
    *) echo "Unsupported ASAP7 VT: $vt" >&2; exit 2 ;; esac
case $corner in TT|SS|FF) ;; *) echo "Unsupported ASAP7 corner: $corner" >&2; exit 2 ;; esac

out="$dest/asap7_${vt}_${corner}"
if [[ -s "$out/manifest.txt" ]]; then
    echo "ASAP7 views already present: $out"
    exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git -C "$work" init -q orfs
git -C "$work/orfs" remote add origin "$repo"
git -C "$work/orfs" config core.sparseCheckout true
printf 'flow/platforms/asap7/lib/NLDM/\nflow/platforms/asap7/lef/\nflow/platforms/asap7/setRC.tcl\nflow/platforms/asap7/openRoad/make_tracks.tcl\n' \
    > "$work/orfs/.git/info/sparse-checkout"
git -C "$work/orfs" fetch -q --depth 1 --filter=blob:none origin "$commit"
git -C "$work/orfs" checkout -q FETCH_HEAD

src="$work/orfs/flow/platforms/asap7"
rm -rf "$out.tmp"
mkdir -p "$out.tmp/lib" "$out.tmp/lef"
for group in AO INVBUF OA SIMPLE; do
    file=$(ls "$src/lib/NLDM/asap7sc7p5t_${group}_${vt}_${corner}_nldm_"*.lib.gz)
    gzip -dc "$file" > "$out.tmp/lib/$(basename "${file%.gz}")"
done
cp "$src/lib/NLDM/asap7sc7p5t_SEQ_${vt}_${corner}_nldm_220123.lib" "$out.tmp/lib/"
cp "$src/lef/asap7_tech_1x_201209.lef" "$out.tmp/lef/tech.lef"
cp "$src/lef/asap7sc7p5t_28_${tag}_1x_220121a.lef" "$out.tmp/lef/cells.lef"
cp "$src/setRC.tcl" "$src/openRoad/make_tracks.tcl" "$out.tmp/"
{
    echo "repo=$repo"
    echo "commit=$commit"
    echo "vt=$vt"
    echo "corner=$corner"
    echo "cell_suffix=_ASAP7_75t_${tag}"
    (cd "$out.tmp" && sha256sum lib/* lef/* setRC.tcl make_tracks.tcl)
} > "$out.tmp/manifest.txt"
rm -rf "$out"
mv "$out.tmp" "$out"
echo "ASAP7 views ready: $out"
