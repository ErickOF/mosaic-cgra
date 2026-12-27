"""Held-out workloads over frozen power-domain partitions (D0 hardware).

The partition is an input. Pairs follow a fixed rule: lexicographic (BCT, VCT)
order over the pairs that no characterization used, one inside a domain and one
across domains, plus the pair a domain-aware mapper would choose. Every selected
pair runs with every partition and with always_on, so comparisons share the work,
the mapping and the inputs. The evidence is functional; no energy is derived.

The second load is a matrix-vector product whose rows alternate two body pairs,
so it keeps four bodies in use. A mapping is written flat: (BCT, VCT) for the dot
product, (BCT, VCT, BCT, VCT) for the matrix.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from itertools import combinations
import json
from math import comb
from pathlib import Path

from cases import ROOT, architecture, campaign, digest, manifest_lanes, matvec, workload
from coactivity import FROZEN, excess as required_excess, required
from results import collect
from run import execute_batch, provenance, save
from schedule import grouping_candidates
from mosaic_uvm.regression import simulator_bin_dir

COUNT = 17
D0_PAIR = (3, 0)
SEEDS = 5
MATRICES = {"matvec": (4, 5), "matvec-long": (4, 13)}
D0_RULES = ("resource_proximity", "simultaneous_dependencies")


def tiles():
    return {t["id"]: t for t in architecture("M")["cluster"]["tiles"]}


def seeds(load="dot"):
    """Consecutive seeds after the campaign seed, which characterization uses."""
    first = campaign()["seed"] + (1 if load == "dot" else 1 + SEEDS)
    return [first + index for index in range(1 if load == "matvec-long" else SEEDS)]


def reserved_case(load, seed, lanes):
    if load == "dot":
        return workload("dot", COUNT, role="reserved", seed=seed, lanes=lanes)
    return matvec(*MATRICES[load], seed=seed, lanes=lanes)


def partitions(files=(FROZEN,)):
    """Return the two D0 groupings and every frozen partition read from JSON."""
    result = {g["criterion"]: dict(groups=g["groups"], characterization_pairs=[list(D0_PAIR)],
                                   source="schedule.grouping_candidates")
              for g in grouping_candidates(architecture("M")["cluster"])
              if g["criterion"] in D0_RULES}
    compute = sorted(i for i, t in tiles().items() if t["class"] in ("BCT", "VCT"))
    for path in files:
        data = json.loads(Path(path).read_text())
        name, groups = data["criterion"], data["groups"]
        if sorted(i for group in groups for i in group) != compute:
            raise ValueError(f"{path}: the partition must cover every BCT/VCT body exactly once")
        if name in result:
            raise ValueError(f"{path}: duplicated partition name {name}")
        result[name] = dict(groups=groups, source=str(path), sha256=digest(data),
                            characterization_pairs=data["characterization_pairs"])
    return result


def domains_of(pair, groups):
    return [index for index, group in enumerate(groups) if set(pair) & set(group)]


def packets(lanes, count=COUNT):
    offset = result = 0
    while offset < count:
        active = min(lanes, count - offset)
        offset += 1 << (active.bit_length() - 1)
        result += 1
    return result


def hops(pair, lanes=4):
    """Routed hops of the whole kernel, with the shortest routes of the executor."""
    table = tiles()
    first, second = (i for i, t in table.items() if t["class"] == "MST")
    distance = lambda a, b: (abs(table[a]["row"] - table[b]["row"]) +
                             abs(table[a]["col"] - table[b]["col"]))
    bct, vct = pair
    vector = (distance(first, bct) + distance(bct, vct) + distance(second, vct) +
              distance(vct, first))
    scalar = distance(first, bct) + distance(second, bct) + distance(bct, first)
    return packets(lanes) * (vector + scalar)


def eligible(parts):
    used = {D0_PAIR} | {tuple(p) for part in parts.values()
                        for p in part["characterization_pairs"]}
    table = tiles()
    return [(b, v) for b in sorted(i for i, t in table.items() if t["class"] == "BCT")
            for v in sorted(i for i, t in table.items() if t["class"] == "VCT")
            if (b, v) not in used]


def matrix_mappings(pairs):
    """Unordered couples of eligible pairs that share no body, in lexicographic order."""
    return [a + b for a, b in combinations(pairs, 2) if not set(a) & set(b)]


def select_matrix(parts):
    """The matrix rule: first inside, first across, aware, aware with an untouched pair."""
    pairs = eligible(parts)
    touched = {i for part in parts.values() for p in part["characterization_pairs"] for i in p}
    untouched = {i for p in pairs for i in p} - touched
    mappings = matrix_mappings(pairs)
    fresh = [m for m in mappings if set(m[:2]) <= untouched or set(m[2:]) <= untouched]
    selection = {}
    for name, part in parts.items():
        spans = {m: len(domains_of(m, part["groups"])) for m in mappings}
        cost = lambda m: (spans[m], hops(m[:2]) + hops(m[2:]), m)
        selection[name] = dict(
            inside=next((m for m in mappings if spans[m] == 1), None),
            across=next((m for m in mappings if spans[m] > 1), None),
            aware=min(mappings, key=cost), aware_untouched=min(fresh, key=cost))
    return selection


def select(parts):
    """Apply the frozen pair rule; the measured results never enter here."""
    pairs = eligible(parts)
    selection = {}
    for name, part in parts.items():
        spans = {pair: len(domains_of(pair, part["groups"])) for pair in pairs}
        selection[name] = dict(
            inside=next((p for p in pairs if spans[p] == 1), None),
            across=next((p for p in pairs if spans[p] > 1), None),
            aware=min(pairs, key=lambda p: (spans[p], hops(p), p)))
    return selection


def static_table(parts, load="dot"):
    """Powered bodies outside the mapping, over all eligible mappings, without simulation."""
    pairs = eligible(parts) if load == "dot" else matrix_mappings(eligible(parts))
    size = len(pairs[0])
    bodies = sum(t["class"] in ("BCT", "VCT") for t in tiles().values())
    rows = []
    for name, part in parts.items():
        excess = [sum(len(part["groups"][d]) for d in domains_of(p, part["groups"])) - size
                  for p in pairs]
        inside = sum(len(domains_of(p, part["groups"])) == 1 for p in pairs)
        sets = lambda groups: {frozenset(group) for group in groups}
        same = [other for other in parts if other != name and
                sets(parts[other]["groups"]) == sets(part["groups"])]
        rows.append(dict(partition=name, same_domains_as="; ".join(same), eligible_pairs=len(pairs), inside_pairs=inside,
                         across_pairs=len(pairs) - inside,
                         # Mean over every partition with these capacities.
                         random_inside_pairs=len(pairs) * sum(
                             comb(len(g), size) for g in part["groups"]) / comb(bodies, size),
                         mean_excess_bodies=sum(excess) / len(excess),
                         min_excess_bodies=min(excess), max_excess_bodies=max(excess)))
    return rows


def job_mapping(flat):
    mapping = dict(bct=flat[0], vct=flat[1])
    return mapping if len(flat) == 2 else mapping | dict(more_pairs=[list(flat[2:])])


def flat_mapping(controls):
    mapping = controls["mapping"]
    return (mapping["bct"], mapping["vct"], *sum(mapping.get("more_pairs", []), []))


def build_jobs(parts, mappings, seed_list, load="dot", power_request="serial"):
    lanes = manifest_lanes("M")
    # The serial default adds no key, so earlier scenarios keep their identity.
    extra = {} if power_request == "serial" else dict(power_request=power_request)
    result = {}
    for flat in mappings:
        jobs = []
        for seed in seed_list:
            base = dict(case=reserved_case(load, seed, lanes), backpressure=True,
                        mapping=job_mapping(flat))
            if power_request == "serial":
                jobs.append(base | dict(policy="always_on"))
            jobs += [base | dict(policy="phase_aware", grouping=name, groups=part["groups"]) | extra
                     for name, part in parts.items()]
        result[flat] = jobs
    return result


def measure(functional, trace):
    """Domain counters from the observed power state of every body.

    The window starts after the initial configuration and ends with the kernel
    (last completion or, with domains, the final OFF), the same end as D0.
    """
    compute = [i for i, t in tiles().items() if t["class"] in ("BCT", "VCT")]
    pair = flat_mapping(functional["job"])
    windows = functional["windows"]
    start = windows["configuration"]["end_cycle"]
    begin = windows["kernel_segments"][0]["start_cycle"]
    end = windows["kernel_segments"][-1]["end_cycle"]
    groups = functional["job"].get("groups") or [compute]
    changes = {i: [(e["cycle"], e["state"][1]) for e in trace
                   if e["kind"] == "power" and e["tile"] == i] for i in compute}

    def powered(ident, a, b):
        total = 0
        entries = changes[ident]
        for index, (cycle, on) in enumerate(entries):
            stop = entries[index + 1][0] if index + 1 < len(entries) else end
            total += on * max(0, min(stop, b) - max(cycle, a))
        return total

    def switches(ident, target):
        values = changes[ident]
        return sum(old[1] != new[1] == target and new[0] >= begin
                   for old, new in zip(values, values[1:]))

    kernel = {i: powered(i, begin, end) for i in compute}
    whole = {i: powered(i, start, end) for i in compute}
    transfers = [e["cycle"] for e in trace if e["kind"] == "transfer" and e["tile"] in pair]
    lit = [index for index, group in enumerate(groups) if any(kernel[i] for i in group)]
    pair_cycles = sum(kernel[i] for i in pair)
    return dict(domains=len(groups), domains_on=len(lit),
        bodies_on=sum(bool(v) for v in kernel.values()),
        domain_wakes=sum(max(switches(i, 1) for i in group) for group in groups),
        domain_offs=sum(max(switches(i, 0) for i in group) for group in groups),
        body_wakes=sum(switches(i, 1) for i in compute),
        window_cycles=end - begin, busy_cycles=max(transfers) - min(transfers) + 1,
        body_cycles_on=sum(kernel.values()), pair_body_cycles_on=pair_cycles,
        excess_body_cycles=sum(kernel.values()) - pair_cycles,
        job_window_cycles=end - start, job_body_cycles_on=sum(whole.values()),
        job_excess_body_cycles=sum(v for i, v in whole.items() if i not in pair))


def score(output, parts):
    """Q_exc of every partition on the reserved always-on traces (coactivity.excess).

    The measured OFF+ON turnaround of the characterization is one row. The other
    row keeps a body required from its first to its last packet, which is what the
    D0 schedule does: domains never switch inside a workload.
    """
    bodies = [i for i, t in tiles().items() if t["class"] in ("BCT", "VCT")]
    rows = []
    for label, turnaround in (("measured", campaign()["coactivity"]["turnaround_cycles"]),
                              ("between_workloads", 1 << 30)):
        groups = {}
        for path in sorted(output.glob("runs/D0/*/summary.json")):
            summary = json.loads(path.read_text())
            if summary["status"]["rtl"] != "PASS" or summary["policy"] != "always_on":
                continue
            functional = json.loads(Path(summary["artifacts"]["functional"]).read_text())
            trace = json.loads(Path(summary["artifacts"]["trace"]).read_text())
            pair = flat_mapping(summary["controls"])
            groups.setdefault(pair, []).append(required(functional, trace, bodies, turnaround))
        for pair, loads in sorted(groups.items()):
            for name, part in parts.items():
                value, counts = required_excess(loads, part["groups"])
                rows.append(dict(mapping=",".join(map(str, pair)), partition=name, turnaround=label,
                    cases=len(loads), q_exc=float(value),
                    excess_body_cycles=sum(c["excess_body_cycles"] for c in counts) / len(counts),
                    wake_episodes=sum(c["wake_episodes"] for c in counts) / len(counts)))
    return rows


def write(path, rows):
    if not rows:
        return
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)


def table(output, parts, selection, load="dot"):
    rows = []
    for path in sorted(output.glob("runs/D0/*/summary.json")):
        summary = json.loads(path.read_text())
        files = summary["artifacts"]
        pair = flat_mapping(summary["controls"])
        row = dict(case_id=summary["case_id"], mapping=",".join(map(str, pair)),
            partition=summary["controls"].get("grouping", "always_on"), seed=summary["seed"],
            power_request=summary["controls"].get("power_request", "serial"),
            rtl=summary["status"]["rtl"],
            chosen_by="; ".join(f"{name}:{role}" for name, chosen in selection.items()
                                for role, value in chosen.items() if value and tuple(value) == pair))
        if row["rtl"] == "PASS":
            functional = json.loads(Path(files["functional"]).read_text())
            trace = json.loads(Path(files["trace"]).read_text())
            row.update(expected=" ".join(map(str, functional["expected"])),
                observed=" ".join(map(str, functional["observed"])),
                memory_equal=functional["memory_sha256"]["expected"] ==
                    functional["memory_sha256"]["actual"],
                **{k: functional["metrics"].get(k) for k in (
                    "kernel_cycles", "wake_cycles", "drain_cycles", "route_hops")},
                **measure(functional, trace))
        rows.append(row)
    rows.sort(key=lambda r: (r["mapping"], r["partition"], r["seed"], r["power_request"]))
    reference = {(r["mapping"], r["seed"]): r.get("kernel_cycles") for r in rows
                 if r["partition"] == "always_on"}
    for row in rows:
        base = reference.get((row["mapping"], row["seed"]))
        row["extra_cycles"] = (row["kernel_cycles"] - base
                               if base is not None and row.get("kernel_cycles") else None)
    write(output / "reserved.csv", rows)
    write(output / "reserved-static.csv", static_table(parts, load))
    write(output / "reserved-qexc.csv", score(output, parts))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run", "report"))
    parser.add_argument("--output", type=Path, default=ROOT / "build/thesis-reserved")
    parser.add_argument("--partition", type=Path, action="append", default=[],
                        help="Frozen partition JSON (default: coactivity-partition.json)")
    parser.add_argument("--load", choices=("dot", *MATRICES), default="dot",
                        help="dot: 17 elements, one pair; matvec: two pairs, 4x5; "
                             "matvec-long: 4x13, one input, aware mappings only")
    parser.add_argument("--power-request", choices=("serial", "parallel", "group"),
                        default="serial", help="Domain request style; the last two need the "
                        "one-request-per-domain patch and skip always_on")
    parser.add_argument("--only", action="append", help="Run only this partition name or always_on")
    parser.add_argument("--pair", action="append", help="Run only this selected mapping, as BCT,VCT[,BCT,VCT]")
    parser.add_argument("--seed", type=int, action="append", help="Run only this planned seed")
    parser.add_argument("--sim", choices=("vcs", "icarus"), default="vcs")
    parser.add_argument("--sim-bin-dir", type=Path)
    parser.add_argument("--make", default="make")
    parser.add_argument("--compile-args", default="")
    parser.add_argument("--sim-args", default="")
    parser.add_argument("--jobs", type=int, default=1, help="Concurrent batches")
    parser.add_argument("--batch", type=int, default=8, help="Largest number of cases per simulation")
    args = parser.parse_args()
    args.sim_bin_dir = simulator_bin_dir(args.sim, args.sim_bin_dir)
    output = args.output.resolve()
    parts = partitions(args.partition or (FROZEN,))
    if args.power_request != "serial":
        executor = Path(__file__).with_name("validation") / "executor.py"
        if "async def power_group(" not in executor.read_text():
            parser.error("This tree has no parallel or group power request")
    load = args.load
    selection = select(parts) if load == "dot" else select_matrix(parts)
    roles = ("aware",) if load == "matvec-long" else None
    pairs = sorted({tuple(p) for chosen in selection.values() for role, p in chosen.items()
                    if p and (roles is None or role in roles)})
    static = static_table(parts, load)
    save(output / "reserved-plan.json", dict(schema="mosaic-thesis-reserved-v2", load=load,
        size=COUNT if load == "dot" else MATRICES[load], seeds=seeds(load), partitions=parts,
        selection=selection, mappings=pairs, static=static))
    if args.command == "plan":
        print(json.dumps(dict(selection=selection, mappings=pairs, static=static), indent=1))
        return 0
    failures = 0
    if args.command == "run":
        origin = provenance()
        chosen = [p for p in pairs if not args.pair or ",".join(map(str, p)) in args.pair]
        batches = []
        for jobs in build_jobs(parts, chosen, args.seed or seeds(load), load,
                               args.power_request).values():
            jobs = [job for job in jobs if not args.only or
                    job.get("grouping", "always_on") in args.only]
            batches += [jobs[i:i + args.batch] for i in range(0, len(jobs), args.batch)]
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            failures = sum(not result[1] for result in pool.map(
                lambda jobs: execute_batch(args, output, "D0", "M", jobs, origin), batches))
        collect(output)
    rows = table(output, parts, selection, load)
    print(f"{sum(r['rtl'] == 'PASS' for r in rows)}/{len(rows)} PASS | {output / 'reserved.csv'}")
    return int(bool(failures) or any(r["rtl"] != "PASS" for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
