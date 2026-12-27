"""Form supply domains from observed coactivity and score frozen partitions.

The rule reads always-on RTL traces only. A body is *required* from the first
packet a context accepts until the packet that empties it leaves. Gaps shorter
than the measured OFF+ON turnaround of one domain cannot be used, so they are
required as well. Every ratio is an exact fraction, so ties are real ties.

Notation, per workload k with a window of T_k cycles and N switchable bodies:
    a_ik(t)  body i is required
    u_i      = sum_k w_k sum_t a_ik(t) / sum_k w_k T_k,               w_k = 1 / T_k
    S_ij     = sum_k w_k sum_t min(a_i, a_j) / sum_k w_k sum_t max(a_i, a_j)
    A_dk(t)  = max of a_ik(t) over the bodies of domain d
    Q_exc    = sum_k w_k sum_t sum_d sum_{i in d} (A_dk(t) - a_ik(t)) / sum_k w_k N T_k
Q_exc is zero for one body per domain: compare partitions of equal capacities
only. It never selects the number of domains, and it is not energy.
"""

import argparse
from fractions import Fraction
import json
from pathlib import Path

SCHEMA = "mosaic-coactivity-partition-v1"
FROZEN = Path(__file__).with_name("coactivity-partition.json")


def intervals(trace, ident, start, stop):
    """Occupied [first accepted input, last accepted output] spans of one body.

    An output empties the body only when every packet of its input ports has been
    consumed; both ports of a two-operand context carry one packet per output.
    """
    events = sorted((e["cycle"], e["direction"]) for e in trace
                    if e["kind"] == "transfer" and e["tile"] == ident and start <= e["cycle"] < stop)
    spans, opened, last = [], None, None
    for cycle, direction in events:
        if direction == "input":
            opened = cycle if opened is None else opened
        elif opened is None:
            raise ValueError(f"Output without accepted input on tile {ident}")
        else:
            spans.append((opened, cycle + 1))
            opened = None
        last = direction
    if last == "input":
        raise ValueError(f"Tile {ident} ends the window with accepted work")
    return spans


def close(spans, turnaround):
    """Join spans whose gap is shorter than one OFF+ON turnaround."""
    result = []
    for start, stop in spans:
        if result and start - result[-1][1] < turnaround:
            result[-1] = result[-1][0], stop
        else:
            result.append((start, stop))
    return result


def required(functional, trace, bodies, turnaround):
    """Return a_ik(t) of one always-on run as one integer bit mask per body."""
    if functional["status"] != "PASS" or functional["job"]["policy"] != "always_on":
        raise ValueError("Required activity comes from passing always-on runs")
    segments = functional["windows"]["kernel_segments"]
    start, stop = segments[0]["start_cycle"], segments[-1]["end_cycle"]
    masks = {}
    for ident in bodies:
        mask = 0
        for a, b in close(intervals(trace, ident, start, stop), turnaround):
            mask |= ((1 << (b - a)) - 1) << (a - start)
        masks[ident] = mask
    return dict(case_id=functional["job"]["case"]["case_id"], cycles=stop - start, masks=masks)


def activity(workloads, ident):
    return sum(Fraction(w["masks"][ident].bit_count(), w["cycles"]) for w in workloads) / len(workloads)


def similarity(workloads, i, j):
    union = sum(Fraction((w["masks"][i] | w["masks"][j]).bit_count(), w["cycles"]) for w in workloads)
    both = sum(Fraction((w["masks"][i] & w["masks"][j]).bit_count(), w["cycles"]) for w in workloads)
    return both / union if union else Fraction(0)


def partition(workloads, positions, capacities):
    """Seed each domain with the most active free body, then grow by mean similarity."""
    if sum(capacities) != len(positions):
        raise ValueError("Capacities must cover every switchable body exactly once")
    use = {i: activity(workloads, i) for i in positions}
    pairs = {(i, j): similarity(workloads, i, j) for i in positions for j in positions if i != j}
    distance = lambda i, j: abs(positions[i][0] - positions[j][0]) + abs(positions[i][1] - positions[j][1])
    free, groups, decisions = set(positions), [], []
    for capacity in capacities:
        group = []
        while len(group) < capacity:
            def order(i):
                if not group:
                    return -use[i], i
                return (-sum(pairs[i, j] for j in group) / len(group),
                        Fraction(sum(distance(i, j) for j in group), len(group)), i)
            chosen = min(free, key=order)
            reason = "seed" if not group else "similarity" if order(chosen)[0] else "distance"
            decisions.append(dict(domain=len(groups), body=chosen, by=reason))
            group.append(chosen)
            free.remove(chosen)
        groups.append(group)
    return groups, decisions


def excess(workloads, groups):
    """Return Q_exc and its raw counts for one partition."""
    bodies = sum(map(len, groups))
    total, rows = Fraction(0), []
    for w in workloads:
        powered = needed = episodes = 0
        for group in groups:
            domain = 0
            for i in group:
                domain |= w["masks"][i]
                needed += w["masks"][i].bit_count()
            powered += len(group) * domain.bit_count()
            episodes += (domain & ~(domain << 1)).bit_count()
        value = Fraction(powered - needed, bodies * w["cycles"])
        total += value
        rows.append(dict(case_id=w["case_id"], cycles=w["cycles"], needed_body_cycles=needed,
            powered_body_cycles=powered, excess_body_cycles=powered - needed,
            wake_episodes=episodes, q_exc=float(value)))
    return total / len(workloads), rows


def candidate(descriptor, path=FROZEN):
    """Frozen partition for exactly the composition it was formed on, if any."""
    if not Path(path).exists():
        return None
    record = json.loads(Path(path).read_text())
    composition = [[t["id"], t["class"], t["row"], t["col"]] for t in descriptor["tiles"]]
    return record if record["composition"] == composition else None


def load(root):
    """Read always-on evidence below one campaign output, in execution order."""
    runs = {}
    for path in sorted(Path(root).rglob("functional.json")):
        functional = json.loads(path.read_text())
        if functional["status"] == "PASS" and functional["job"]["policy"] == "always_on":
            runs[functional["job"]["case"]["case_id"]] = (functional,
                json.loads(path.with_name("trace.json").read_text()))
    return runs


def freeze(runs, descriptor, order, turnaround, capacities=(7, 7)):
    """Create the partition record from the declared characterization order."""
    if set(runs) != set(order):
        raise ValueError(f"Characterization needs exactly {order}, found {sorted(runs)}")
    positions = {t["id"]: (t["row"], t["col"]) for t in descriptor["tiles"]
                 if t["class"] in ("BCT", "VCT")}
    workloads = [required(*runs[case], positions, turnaround) for case in order]
    groups, decisions = partition(workloads, positions, capacities)
    used = {i for w in workloads for i, mask in w["masks"].items() if mask}
    return dict(schema=SCHEMA, criterion="coactivity",
        rule="most active body, mean weighted-Jaccard similarity, mean Manhattan distance, tile ID",
        composition=[[t["id"], t["class"], t["row"], t["col"]] for t in descriptor["tiles"]],
        capacities=list(capacities), groups=groups, decisions=decisions,
        characterization_pairs=[[m["bct"], m["vct"]] for m in (runs[case][0]["schedule"]["mapping"]
            for case in order if runs[case][0]["job"]["case"]["workload"] != "copy")],
        turnaround_cycles=turnaround,
        characterization=[dict(case_id=case, input_sha256=runs[case][0]["job"]["case"]["input_sha256"],
            mapping={k: runs[case][0]["schedule"]["mapping"][k] for k in ("bct", "vct")}
                if runs[case][0]["job"]["case"]["workload"] != "copy" else None,
            window_cycles=w["cycles"]) for case, w in zip(order, workloads, strict=True)],
        activity={str(i): float(activity(workloads, i)) for i in positions},
        similarity=[dict(bodies=[i, j], value=float(similarity(workloads, i, j)))
                    for i in positions for j in positions if i < j and similarity(workloads, i, j)],
        bodies_without_observed_activity=sorted(set(positions) - used),
        q_exc=dict(value=float(excess(workloads, groups)[0]), per_workload=excess(workloads, groups)[1],
            formula="sum_k w_k sum_t sum_d sum_{i in d} (A_dk(t) - a_ik(t)) / sum_k w_k N T_k, w_k = 1/T_k"),
        limits="Equal capacities only: Q_exc does not select the number of domains and is not energy")


def main():
    from cases import architecture, campaign
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("evidence", type=Path, help="Campaign output with the Y1 always-on runs")
    parser.add_argument("--output", type=Path, default=FROZEN)
    args = parser.parse_args()
    plan = campaign()["coactivity"]
    order = [f"{w}_{plan['sizes'][w]}" for w in plan["order"]]
    record = freeze(load(args.evidence), architecture()["cluster"], order,
                    plan["turnaround_cycles"], plan["capacities"])
    args.output.write_text(json.dumps(record, indent=2) + "\n")
    print(record["groups"], record["q_exc"]["value"])


if __name__ == "__main__":
    main()
