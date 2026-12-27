"""Deterministic hardware, workloads and independent integer references."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import random
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/gen"))
from flavor.model import starter


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def campaign():
    return tomllib.loads(Path(__file__).with_name("campaign.toml").read_text())


def architecture(variant="M", *, rows=4, cols=4):
    """Rank VCT positions by distance to the nearest fixed MST, then row/column.

    H and every M candidate have identical memory and effective link widths.
    BCT payloads are explicitly 128 bits so a packed vector can traverse a BCT
    pass context without truncation. This differs from the preliminary 32-bit BCT.
    """
    plan = campaign()
    msts = [tuple(p) for p in plan["mst_positions"]] if (rows, cols) == (4, 4) else [
        (0, 0), (rows - 1, cols - 1)]
    if rows * cols < 4 or len(set(msts)) != 2:
        raise ValueError("The diagnostic grid needs at least four positions and two MSTs")
    positions = [(r, c) for r in range(rows) for c in range(cols) if (r, c) not in msts]
    count, placement = (0, "near") if variant == "H" else (4, "near") if variant == "M" else (
        int(variant.split("_")[0][1:]), variant.split("_")[1])
    if count > len(positions) - 1 or placement not in ("near", "far"):
        raise ValueError("Composition must retain at least one BCT and a valid placement")
    distance = lambda p: min(abs(p[0] - m[0]) + abs(p[1] - m[1]) for m in msts)
    ranked = sorted(positions, key=lambda p: (
        distance(p) if placement == "near" else -distance(p), *p))
    vectors = set(ranked[:count])
    document = starter()
    document["name"] = f"thesis_{variant.lower()}_{rows}x{cols}"
    d = document["cluster"]
    d.update(rows=rows, cols=cols, scratchpad_banks=plan["scratchpad_banks"],
             scratchpad_bank_words=plan["scratchpad_bank_words"])
    d["tiles"] = []
    for r in range(rows):
        for c in range(cols):
            kind = "MST" if (r, c) in msts else "VCT" if (r, c) in vectors else "BCT"
            params = dict(DATA_WIDTH=128, FU_PROFILE=2) if kind == "BCT" else (
                dict(FU_PROFILE=2) if kind == "VCT" else {})
            d["tiles"].append(dict(id=r * cols + c, row=r, col=c,
                                   **{"class": kind}, parameters=params))
    return document


def wrap(value, width):
    return value & ((1 << width) - 1)


def manifest_lanes(variant):
    """Read effective VCT geometry; H retains its paired M's logical input size."""
    from flavor.model import resolve
    _, geometry = resolve(architecture("M" if variant == "H" else variant))
    widths = {n["parameters"]["NUM_LANES"] for n in geometry["native"] if n["tile"]["class"] == "VCT"}
    if len(widths) != 1:
        raise ValueError("The thesis mapping requires one uniform native VCT lane count")
    return widths.pop()


def reference(workload, x, y=(), *, coefficient=-3, coefficients=(2, -1, 3)):
    """Unbounded integer arithmetic followed by declared 32-bit wrap semantics."""
    if workload == "axpy":
        if len(x) != len(y):
            raise ValueError("AXPY requires equally sized arrays")
        return [wrap(coefficient * a + b, 32) for a, b in zip(x, y, strict=True)]
    if workload == "copy":
        return [wrap(a, 32) for a in x]
    if workload == "dot":
        if len(x) != len(y):
            raise ValueError("Dot product requires equally sized arrays")
        return [wrap(sum(a * b for a, b in zip(x, y, strict=True)), 32)]
    if workload == "fir":
        return [wrap(sum(k * x[i - j] for j, k in enumerate(coefficients) if i >= j), 32)
                for i in range(len(x))]
    if workload == "matvec":
        columns = len(x)
        if not columns or len(y) % columns:
            raise ValueError("Matrix-vector product requires complete rows")
        return [wrap(sum(a * b for a, b in zip(y[i:i + columns], x, strict=True)), 32)
                for i in range(0, len(y), columns)]
    raise ValueError(f"Unknown workload: {workload}")


def workload(family, count, *, role="characterization", seed=None, lanes=4,
             source_stride=8, destination_stride=12):
    plan = campaign()
    seed = plan["seed"] if seed is None else seed
    rng = random.Random(seed)
    x = [rng.randrange(-16, 16) for _ in range(count)]
    y = [rng.randrange(-1000, 1000) for _ in range(count)]
    if family == "dot":
        y = [rng.randrange(-16, 16) for _ in range(count)]
    spec = plan["workloads"][family]
    result = dict(case_id=f"{family}_{count}", workload=family, case_role=role, seed=seed,
        count=count, x=x, y=y if family in ("axpy", "dot") else [], lanes=lanes,
        element_width=spec.get("element_width", 32), signed=True, accumulator_width=32,
        overflow="wrap", coefficient=spec.get("coefficient", -3),
        coefficients=spec.get("coefficients", [2, -1, 3]),
        memory=dict(x_base=64, y_base=512, output_base=1024, sentinel=0xA5,
                    source_stride=source_stride, destination_stride=destination_stride))
    result["expected"] = reference(family, x, y, coefficient=result["coefficient"],
                                    coefficients=result["coefficients"])
    # Input identity excludes hardware, policy, placement and observed results.
    result["input_sha256"] = digest(result)
    return result


def matvec(rows, columns, *, seed, role="reserved", lanes=4):
    """Row-major matrix-vector product; count is the length of one row.

    It is a held-out workload only, so it has no characterization sizes in the
    campaign table. The bounds are those of the native scratchpad layout.
    """
    if not 1 <= rows <= 32 or not 1 <= columns <= 64 or rows * columns > 256:
        raise ValueError("The matrix must fit its scratchpad region")
    rng = random.Random(seed)
    x = [rng.randrange(-16, 16) for _ in range(columns)]
    y = [rng.randrange(-16, 16) for _ in range(rows * columns)]
    result = dict(case_id=f"matvec_{rows}x{columns}", workload="matvec", case_role=role, seed=seed,
        count=columns, rows=rows, x=x, y=y, lanes=lanes, element_width=8, signed=True,
        accumulator_width=32, overflow="wrap", coefficient=-3, coefficients=[2, -1, 3],
        memory=dict(x_base=64, y_base=512, output_base=1024, sentinel=0xA5,
                    source_stride=8, destination_stride=12))
    result["expected"] = reference("matvec", x, y)
    result["input_sha256"] = digest(result)
    return result


def characterization_pairs(document):
    """Place each compute kernel of the coactivity study on its own body pair.

    AXPY stays on the first BCT and VCT, as in D0. Every later kernel takes the
    free pair with the fewest route hops, then the lowest BCT and VCT identities.
    An optional [coactivity.pairs] table overrides it to study another placement.
    """
    tiles = document["cluster"]["tiles"]
    where = {t["id"]: (t["row"], t["col"]) for t in tiles}
    kinds = {kind: [t["id"] for t in tiles if t["class"] == kind] for kind in ("BCT", "VCT", "MST")}
    first, second = kinds["MST"]
    hops = lambda *path: sum(abs(where[a][0] - where[b][0]) + abs(where[a][1] - where[b][1])
                             for a, b in path)
    placed = {}
    for family in campaign()["coactivity"]["order"]:
        if family == "copy":
            continue
        used = {i for pair in placed.values() for i in pair.values()}
        def cost(pair):
            b, v = pair
            total = hops((first, b), (b, v), (second, v), (v, first))
            if family == "dot":
                total += hops((first, b), (second, b), (b, first))
            return total, b, v
        chosen = campaign()["coactivity"].get("pairs", {}).get(family)
        b, v = chosen if chosen else ((kinds["BCT"][0], kinds["VCT"][0]) if family == "axpy" else
                min(((b, v) for b in kinds["BCT"] for v in kinds["VCT"]
                     if not used & {b, v}), key=cost))
        placed[family] = dict(bct=b, vct=v)
    return placed


def wake_scenarios(lanes):
    """D0W: one always-on reference per batch, then every policy on the same arrival."""
    settings = campaign()["wakeup"]
    axpy = workload("axpy", 2 * lanes + 1, lanes=lanes)
    others = [workload(family, 2 * lanes, lanes=lanes) for family in ("fir", "dot", "copy")]
    result = []

    def batch(name, case, options, policies):
        base = settings | dict(case=case, backpressure=True, batch=name) | options
        result.extend(deepcopy(base | policy) for policy in (dict(policy="always_on"), *policies))

    demand = dict(policy="demand_wake")
    early = dict(policy="early_wake")
    policies = [demand | dict(partition="all", parallel=1), demand | dict(partition="all"),
                demand | dict(partition="simultaneous_dependencies"), demand | dict(partition="tile"),
                early | dict(partition="all", parallel=1), early | dict(partition="all"),
                early | dict(partition="resource_proximity"),
                early | dict(partition="simultaneous_dependencies"), early | dict(partition="tile")]
    cold = dict(scenario="cold", memory_first=True)
    batch("axpy_cold", axpy, cold, policies)
    batch("axpy_cold_compute_first", axpy, dict(scenario="cold"), policies)
    batch("axpy_resident", axpy, dict(scenario="resident"), policies)
    batch("axpy_resident_routes_first", axpy, dict(scenario="resident", routes_first=True), policies)
    batch("axpy_resident_twice", axpy, dict(scenario="resident", routes_first=True, repetitions=2),
          policies[4:])
    for case in others:
        batch(case["workload"] + "_cold", case, cold, policies)
    # The same calendar with one request per domain instead of one per tile.
    single = dict(power_request="group", wake_latency=settings["wake_latency"] + 3)
    for name, options in (("cold", cold), ("resident_routes_first",
                                           dict(scenario="resident", routes_first=True))):
        batch(f"axpy_{name}_group", axpy, options | single,
              [policy | dict(partition=partition) for policy in (demand, early)
               for partition in ("simultaneous_dependencies", "tile")])
    # Fewer bodies waking at once need an earlier request for the same deadline.
    batch("axpy_cold_staggered", axpy, cold, [
        early | dict(partition="simultaneous_dependencies", parallel=limit) for limit in (1, 2, 4)])
    # A calendar that is wrong may cost cycles, never results.
    tile = early | dict(partition="tile")
    batch("axpy_wrong_calendar", axpy, cold, [
        tile | dict(wake_shift=40), tile | dict(wake_shift=400), tile | dict(wake_shift=-60),
        tile | dict(off_shift=-20), tile | dict(minimum_off=0), tile | dict(minimum_off=100000)])
    foreign = cold | dict(backpressure=False)
    batch("axpy_foreign_calendar", axpy, foreign, [tile, tile | dict(
        backpressure=True, calendar_backpressure=False)])
    # Slower supplies: the same calendar rule with a longer measured latency.
    for delay in (24, 48):
        slow = dict(supply_ramp=delay, wake_latency=settings["wake_latency"] + delay - 3,
                    off_latency=settings["off_latency"] + delay - 3, prelude_cycles=192)
        for name, options in (("cold", cold), ("resident_routes_first",
                                               dict(scenario="resident", routes_first=True))):
            batch(f"axpy_{name}_supply_{delay}", axpy, options | slow, [
                demand | dict(partition="simultaneous_dependencies"),
                early | dict(partition="simultaneous_dependencies"), tile])
    for alignment in range(1, 11):
        batch(f"axpy_cold_alignment_{alignment}", axpy, cold | dict(alignment=alignment), [tile])
    return result


def scenarios(experiment, *, lanes=4):
    full = workload("axpy", 2 * lanes, lanes=lanes)
    tail = workload("axpy", 2 * lanes + 1, lanes=lanes)
    copy = workload("copy", 8, lanes=lanes)
    if experiment == "E0":
        kernels = [workload(family, n, lanes=lanes) for family in ("dot", "fir")
                   for n in (2 * lanes, 2 * lanes + 1)]
        return [dict(case=deepcopy(case), policy="always_on", backpressure=stalled)
                for case in (full, tail, copy, *kernels) for stalled in (False, True)]
    if experiment == "D0W":
        return wake_scenarios(lanes)
    if experiment == "D0":
        base = [dict(case=deepcopy(case), policy=policy, backpressure=True)
                for case in (copy, tail) for policy in ("always_on", "phase_aware")]
        return base + [dict(case=deepcopy(case), policy="phase_aware", backpressure=True,
                           grouping=grouping) for case in (copy, tail) for grouping in
                       ("resource_proximity", "simultaneous_dependencies")]
    if experiment == "Y1":
        from schedule import grouping_candidates
        document = architecture()
        pairs = characterization_pairs(document)
        plan = campaign()["coactivity"]
        jobs = [dict(case=workload(family, plan["sizes"][family], lanes=lanes), backpressure=True)
                | (dict(mapping=pairs[family]) if family in pairs else {})
                for family in plan["order"]]
        criteria = [g["criterion"] for g in grouping_candidates(document["cluster"])]
        # Before the partition is frozen only its characterization can run.
        return [job | dict(policy="always_on") for job in jobs] + [
            deepcopy(job) | dict(policy="phase_aware", grouping=criterion)
            for job in jobs for criterion in criteria if "coactivity" in criteria]
    if experiment in ("E1", "E2"):
        return [dict(case=deepcopy(tail), policy="always_on", backpressure=True,
                     activity_mask=mask, activity_pattern=pattern,
                     activity_profile=str(int(mask == 7)) if experiment == "E1" else f"{mask:03b}")
                for mask in ((0, 7) if experiment == "E1" else range(8))
                for pattern in (("bursty",) if experiment == "E1" else
                                ("continuous", "bursty", "waiting"))]
    if experiment == "E3":
        return [dict(case=case, policy="always_on", backpressure=False) for case in (full, tail)]
    if experiment == "E4":
        # bank = floor(byte_address / 8) mod 8 for this physical SRAM geometry.
        return [dict(case=workload("copy", 8, source_stride=stride,
                                  destination_stride=stride), policy="always_on",
                     bank_pattern=label, backpressure=True)
                for label, stride in (("distributed", 8), ("concentrated", 64))]
    if experiment == "E5":
        return [dict(case=deepcopy(tail), policy="always_on", route=route, backpressure=True)
                for route in ("short", "detour")]
    if experiment == "E6":
        return [dict(case=deepcopy(tail), policy="always_on", monitor=enabled,
                     backpressure=False) for enabled in (False, True)]
    if experiment == "E7":
        return [dict(case=deepcopy(tail), policy="always_on", residency=mode,
                     repetitions=3, backpressure=False) for mode in ("reload", "resident")]
    return []
