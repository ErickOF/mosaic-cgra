"""Coactivity partition, one request per domain and anticipated wake-up, together.

Every load runs always_on first, from the same arrival and the same position of the
memory hold pattern, and gives the calendar. Then the frozen partition runs with
power_group_controller, on demand and with the calendar. The calendar runs twice:
free to switch a domain off inside a load, and only between loads, which is the
condition the frozen partition was formed under. The evidence is functional; cycles
with the switch closed are not energy.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path

import reserved
from cases import ROOT, campaign, manifest_lanes, scenarios
from results import collect
from run import execute_batch, provenance, save
from mosaic_uvm.regression import simulator_bin_dir

PARTITIONS = ("coactivity", "resource_proximity")
ARRIVALS = dict(cold=dict(scenario="cold", memory_first=True),
                resident=dict(scenario="resident", routes_first=True))
NEVER = 1 << 20


def loads():
    """The four characterization loads on their pairs, then both reserved ones on theirs."""
    result = {f"{job['case']['case_id']}": {k: job[k] for k in ("case", "mapping") if k in job}
              for job in scenarios("Y1", lanes=manifest_lanes("M")) if job["policy"] == "always_on"}
    parts = reserved.partitions()
    lanes = manifest_lanes("M")
    for load, select in (("dot", reserved.select), ("matvec", reserved.select_matrix)):
        case = reserved.reserved_case(load, reserved.seeds(load)[0], lanes)
        chosen = {tuple(m) for roles in select(parts).values() for m in roles.values() if m}
        for flat in sorted(chosen):
            result[f"{case['case_id']}@{'-'.join(map(str, flat))}"] = dict(
                case=case, mapping=reserved.job_mapping(flat))
    return result


def build_batches(parts, chosen=None, alignments=(0,), names=PARTITIONS,
                  arrivals=None):
    """One batch per load, arrival and hold position; the reference is always first."""
    settings = campaign()["wakeup"]
    result = []
    for name, load in loads().items():
        if chosen and name not in chosen:
            continue
        for arrival, options in ARRIVALS.items():
            if arrivals and arrival not in arrivals:
                continue
            for alignment in alignments:
                base = settings | load | options | dict(backpressure=True, alignment=alignment,
                    batch=f"{name}_{arrival}_{alignment}", power_request="group",
                    wake_latency=settings["wake_latency"] + 3)
                jobs = [base | dict(policy="always_on")]
                for partition in names:
                    groups = dict(partition=partition, groups=parts[partition]["groups"])
                    jobs += [base | groups | dict(policy="demand_wake"),
                             base | groups | dict(policy="early_wake"),
                             base | groups | dict(policy="early_wake", minimum_off=NEVER)]
                result.append(jobs)
    return result


def table(output):
    rows = []
    for path in sorted(output.glob("runs/D0W/*/summary.json")):
        summary = json.loads(path.read_text())
        controls, metrics = summary["controls"], summary["metrics"]
        load, arrival, alignment = controls["batch"].rsplit("_", 2)
        policy = summary["policy"]
        if policy == "early_wake":
            policy += "_between_loads" if controls["minimum_off"] == NEVER else "_inside_loads"
        row = dict(load=load, arrival=arrival, alignment=int(alignment), policy=policy,
                   partition=controls.get("partition", ""), rtl=summary["status"]["rtl"])
        if row["rtl"] == "PASS":
            functional = json.loads(Path(summary["artifacts"]["functional"]).read_text())
            wakes = [op for op in functional.get("wake_requests", [])
                     if op["state"] == 0 and not op["error"]]
            domains = metrics["domains"]
            row.update(memory_equal=functional["memory_sha256"]["expected"] ==
                           functional["memory_sha256"]["actual"],
                kernel_cycles=metrics["kernel_cycles"],
                arrival_to_results=metrics["arrival_to_results"],
                wake_stall_cycles=metrics["wake_stall_cycles"],
                domains=len(domains), domains_on=sum(bool(d["powered_cycles"]) for d in domains),
                # Every body of a domain wakes together, so the busiest body counts the domain.
                domain_wakes=sum(max(sum(op["tile"] == t for op in wakes) for t in d["tiles"])
                                 for d in domains),
                powered_body_cycles=metrics["powered_cycles_total"],
                off_after_end=metrics["off_after_end"], off_rejected=metrics["off_rejected"],
                wake_latency_max=metrics["wake_latency_max"],
                off_latency_max=metrics["off_latency_max"])
        rows.append(row)
    key = lambda r: (r["load"], r["arrival"], r["alignment"])
    reference = {key(r): r for r in rows if r["policy"] == "always_on" and r["rtl"] == "PASS"}
    for row in rows:
        base = reference.get(key(row))
        for name in ("kernel_cycles", "arrival_to_results"):
            row["extra_" + name] = (row[name] - base[name] if base and name in row else None)
    rows.sort(key=lambda r: (*key(r), r["partition"], r["policy"]))
    if rows:
        with (output / "combined.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
            writer.writeheader()
            writer.writerows(rows)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run", "report"))
    parser.add_argument("--output", type=Path, default=ROOT / "build/thesis-combined")
    parser.add_argument("--load", action="append", help="Run only this load")
    parser.add_argument("--arrival", action="append", choices=tuple(ARRIVALS),
                        help="Run only this arrival scenario")
    parser.add_argument("--alignment", type=int, action="append",
                        help="Position in the 11-cycle memory hold pattern (default 0)")
    parser.add_argument("--partition", type=Path, action="append", default=[],
                        help="Run these partition JSON files instead of the two default ones")
    parser.add_argument("--sim", choices=("vcs", "icarus"), default="vcs")
    parser.add_argument("--sim-bin-dir", type=Path)
    parser.add_argument("--make", default="make")
    parser.add_argument("--compile-args", default="")
    parser.add_argument("--sim-args", default="")
    parser.add_argument("--jobs", type=int, default=1, help="Concurrent batches")
    args = parser.parse_args()
    args.sim_bin_dir = simulator_bin_dir(args.sim, args.sim_bin_dir)
    output = args.output.resolve()
    parts = reserved.partitions()
    names = PARTITIONS
    if args.partition:
        # The loads and their pairs stay those of the frozen partitions.
        extra = reserved.partitions(args.partition)
        names = tuple(name for name in extra if name not in parts)
        parts |= {name: extra[name] for name in names}
    batches = build_batches(parts, args.load, args.alignment or (0,), names,
                            args.arrival)
    save(output / "combined-plan.json", batches)
    print(f"{len(batches)} batches, {sum(map(len, batches))} cases")
    if args.command == "plan":
        return 0
    failures = 0
    if args.command == "run":
        origin = provenance()
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            failures = sum(not result[1] for result in pool.map(
                lambda jobs: execute_batch(args, output, "D0W", "M", jobs, origin), batches))
        collect(output)
    rows = table(output)
    print(f"{sum(r['rtl'] == 'PASS' for r in rows)}/{len(rows)} PASS | {output / 'combined.csv'}")
    return int(bool(failures) or not rows or any(r["rtl"] != "PASS" for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
