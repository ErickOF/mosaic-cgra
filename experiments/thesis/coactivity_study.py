"""Score the frozen partition against D0 groupings and stress its assumptions.

Two parts, both computed from always-on traces: the table of the declared
characterization, and a sweep that moves FIR and dot to every other body pair
while AXPY keeps its D0 pair. The sweep reuses each role's observed activity, so
route-length differences between pairs are ignored there.
"""

import argparse
import json
from pathlib import Path

from cases import architecture, campaign
from coactivity import excess, freeze, load, partition, required
from schedule import grouping_candidates


def historical(descriptor):
    return {g["criterion"]: g["groups"] for g in grouping_candidates(descriptor)
            if g["criterion"] != "coactivity"}


def table(workloads, partitions):
    result = {}
    for name, groups in partitions.items():
        value, rows = excess(workloads, groups)
        result[name] = dict(groups=groups, q_exc=float(value), per_workload=rows,
            powered_groups={r["case_id"]: sum(any(w["masks"][i] for i in g) for g in groups)
                            for r, w in zip(rows, workloads, strict=True)})
    return result


def sweep(workloads, pairs, positions, fixed, capacities):
    """Compare partitions on every ordered choice of distinct FIR and dot pairs."""
    kinds = [sorted({p[k] for p in pairs["all"]}) for k in ("bct", "vct")]
    every = [dict(bct=b, vct=v) for b in kinds[0] for v in kinds[1]]
    roles = {w["case_id"]: w for w in workloads}
    def move(w, target):
        source = pairs[w["case_id"]]
        return w | dict(masks={i: 0 for i in positions} |
                        {target[k]: w["masks"][source[k]] for k in ("bct", "vct")})
    names = [*fixed, "coactivity"]
    counts = dict(placements=0, disjoint=0)
    best = {n: 0 for n in names}
    beats = {n: dict(better=0, equal=0, worse=0) for n in fixed}
    disjoint = {n: dict(better=0, equal=0, worse=0) for n in fixed}
    totals = {n: 0 for n in names}
    for first in every:
        for second in every:
            placed = [pairs["axpy_9"], first, second]
            if len({tuple(p.values()) for p in placed}) < 3:
                continue
            loads = [roles["axpy_9"], move(roles["fir_9"], first), move(roles["dot_9"], second),
                     roles["copy_8"]]
            values = {n: excess(loads, g)[0] for n, g in fixed.items()}
            values["coactivity"] = excess(loads, partition(loads, positions, capacities)[0])[0]
            apart = len({i for p in placed for i in p.values()}) == 6
            counts["placements"] += 1
            counts["disjoint"] += apart
            for n in names:
                totals[n] += values[n]
                best[n] += values[n] == min(values.values())
            for n in fixed:
                key = ("better" if values["coactivity"] < values[n] else
                       "equal" if values["coactivity"] == values[n] else "worse")
                beats[n][key] += 1
                disjoint[n][key] += apart
    return counts | dict(coactivity_against=beats, coactivity_against_disjoint_pairs=disjoint,
        lowest_or_tied=best, mean_q_exc={n: float(totals[n]) / counts["placements"] for n in names})


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan = campaign()["coactivity"]
    descriptor = architecture()["cluster"]
    order = [f"{w}_{plan['sizes'][w]}" for w in plan["order"]]
    runs = load(args.evidence)
    record = freeze(runs, descriptor, order, plan["turnaround_cycles"], plan["capacities"])
    positions = {t["id"]: (t["row"], t["col"]) for t in descriptor["tiles"] if t["class"] != "MST"}
    fixed = historical(descriptor)
    workloads = [required(*runs[c], positions, plan["turnaround_cycles"]) for c in order]
    pairs = {r["case_id"]: r["mapping"] for r in record["characterization"]}
    pairs["all"] = [dict(bct=b["id"], vct=v["id"]) for b in descriptor["tiles"] if b["class"] == "BCT"
                    for v in descriptor["tiles"] if v["class"] == "VCT"]
    result = dict(turnaround_cycles=plan["turnaround_cycles"],
        partitions=table(workloads, fixed | dict(coactivity=record["groups"],
            one_domain=[list(positions)], one_body_per_domain=[[i] for i in positions])),
        turnaround_sensitivity=[], placement_sweep=sweep(workloads, pairs, positions, fixed,
                                                         plan["capacities"]))
    # Zero, one body, two and four bodies, and a whole compute array.
    for cycles in (0, 42, 84, 168, plan["turnaround_cycles"], 588):
        loads = [required(*runs[c], positions, cycles) for c in order]
        groups, decisions = partition(loads, positions, plan["capacities"])
        result["turnaround_sensitivity"].append(dict(turnaround_cycles=cycles, groups=groups,
            similarity_decisions=sum(d["by"] == "similarity" for d in decisions),
            q_exc={n: float(excess(loads, g)[0]) for n, g in (fixed | dict(coactivity=groups)).items()}))
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["placement_sweep"], indent=2))


if __name__ == "__main__":
    main()
