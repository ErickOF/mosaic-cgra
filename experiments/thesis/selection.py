"""Auditable RTL profiling and model-based selection pilots for E8/E9.

The four native kernels and integrated profile 1 cover the functional protocol.
The reference cost model remains separate from validated physical energy.
"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shlex
import tempfile
import time
from threading import Lock

from cases import campaign, digest, scenarios, workload
from estimate import DEFAULT_MODEL, evaluate, load_model
from flavor.generate import digest as file_digest
from publication import record
from results import collect, finite


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def choose(candidates, criterion):
    """Use the identical exhaustive candidate set and deterministic tie order."""
    if not candidates or criterion not in ("time", "energy"):
        raise ValueError("Selection requires candidates and a known criterion")
    for row in candidates:
        finite(row["kernel_cycles"], "candidate cycles", positive=True)
        finite(row["estimated_kernel_energy_j"], "candidate model energy", positive=True)
    primary, secondary = (("kernel_cycles", "estimated_kernel_energy_j") if criterion == "time"
                          else ("estimated_kernel_energy_j", "kernel_cycles"))
    return min(candidates, key=lambda row: (row[primary], row[secondary], row["route"] != "short"))


def rank_compositions(baseline, candidates):
    """Require every frozen pilot case and all six compositions before ranking."""
    expected = set(baseline)
    required = {f"M{n}_{p}" for n in (2, 4, 6) for p in ("near", "far")}
    if not expected or set(candidates) != required:
        raise ValueError("All six compositions and an H baseline are required")
    ranking = []
    for variant, cases in candidates.items():
        if set(cases) != expected:
            raise ValueError(f"Incomplete characterization: {variant}")
        ratios, times = [], []
        for case in sorted(expected):
            h, m = baseline[case], cases[case]
            if h["input_sha256"] != m["input_sha256"]:
                raise ValueError("Characterization inputs differ")
            ratios.append(finite(m["estimated_kernel_energy_j"], "candidate model energy", positive=True) /
                          finite(h["estimated_kernel_energy_j"], "baseline model energy", positive=True))
            times.append(finite(m["kernel_cycles"], "candidate cycles", positive=True) /
                         finite(h["kernel_cycles"], "baseline cycles", positive=True))
        count, placement = variant.split("_")
        ranking.append(dict(variant=variant, mean_energy_ratio=sum(ratios) / len(ratios),
            mean_time_ratio=sum(times) / len(times), vct_count=int(count[1:]), placement=placement))
    return sorted(ranking, key=lambda r: (r["mean_energy_ratio"], r["mean_time_ratio"],
                                         r["vct_count"], r["placement"] != "near"))


def run_selection(args, output, experiment, origin, execute_batch):
    if args.variant:
        raise ValueError(f"{experiment} freezes its composition set; omit --variant")
    parent = output / "selections" / experiment
    parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="attempt-", dir=parent))
    model, identity = load_model(args.estimate_model or DEFAULT_MODEL)
    model_path = directory / "model.toml"
    model_path.write_bytes(Path(identity["path"]).read_bytes())
    # Reload the exact snapshot used by this attempt, before executing any input.
    model, identity = load_model(model_path)
    characterization = [workload(family, count) for family, settings in campaign()["workloads"].items()
                        for count in settings["characterization_sizes"]]
    reserved = [workload(family, count, role="reserved")
                for family, settings in campaign()["workloads"].items()
                for count in settings["reserved_sizes"]]
    if args.case:
        allowed = {c["case_id"] for c in reserved} if experiment == "E9" else {"axpy_9"}
        if not set(args.case) <= allowed:
            raise ValueError(f"Cases for {experiment}: {sorted(allowed)}")
        reserved = [c for c in reserved if c["case_id"] in args.case]
    variants = [f"M{n}_{p}" for n in (2, 4, 6) for p in ("near", "far")]
    protocol = dict(experiment=experiment, status="FUNCTIONAL_RTL_MODEL",
        activity_profile=1, activity_mask=7,
        provenance=origin, model=identity,
        characterization=characterization if experiment == "E9" else [workload("axpy", 9)],
        reserved=reserved if experiment == "E9" else [],
        variants=variants if experiment == "E9" else ["M"],
        routes=["short", "detour"], budget_per_mapping_search=2,
        tie_break="primary objective, secondary objective, short before detour",
        composition_rule="equal-weight mean model energy/H, time/H, fewer VCT, near",
        missing_requirements=["Calibrated physical costs and gate-level replay"],
        limitation="Exhaustive RTL profiling; costs do not predict unseen execution time. "
                   "The reference model has constant power for a given composition; "
                   "energy and time route choices can coincide by construction.")
    save(directory / "protocol.json", protocol)
    reports, searches = [], []
    extraction_lock = Lock()
    audit = dict(protocol_sha256=file_digest(directory / "protocol.json"),
                 status="RUNNING", searches=searches)

    def profile(variant, jobs):
        batch, passed = execute_batch(args, output, experiment, variant, jobs, origin)
        with extraction_lock:
            reports.extend(batch)
            extracted = {r["report_path"]: r for r in collect(output)}
            values = []
            for path, source in batch:
                row, _ = record(output, extracted[str((path / "summary.json").relative_to(output))])
                if not passed or row["rtl_status"] != "PASS":
                    raise ValueError(f"Unvalidated profiling result: {path}")
                manifest = json.loads((Path(source["artifacts"]["bundle"]) / "manifest.json").read_text())
                costs, _ = evaluate(row, manifest, model)
                if costs["estimate_status"] != "UNVALIDATED_MODEL_ESTIMATE":
                    raise ValueError("Architectural model did not produce a usable estimate")
                values.append(dict(case_id=source["case_id"], input_sha256=source["input_sha256"],
                    variant=variant, route=source["controls"].get("route", "short"),
                    kernel_cycles=row["kernel_cycles"], estimated_kernel_energy_j=costs[
                        "estimated_kernel_energy_j"], report_path=str(path / "summary.json")))
        return values

    def job(case, role, route="short"):
        return dict(case=case, backpressure=False, policy="always_on", route=route,
                    selection_role=role, activity_mask=7, activity_profile="1")

    def mapping_search(variant, case):
        started = time.monotonic()
        candidates = profile(variant, [job(case, "mapping_profile", r) for r in protocol["routes"]])
        time_choice, energy_choice = choose(candidates, "time"), choose(candidates, "energy")
        searches.append(dict(variant=variant, case_id=case["case_id"], candidates=candidates,
            time_choice=time_choice["route"], energy_choice=energy_choice["route"],
            same_selection=time_choice["route"] == energy_choice["route"], candidate_count=2,
            profiling_wall_time_s=time.monotonic() - started))
        return time_choice, energy_choice

    try:
        if experiment == "E8":
            case = scenarios("E5")[0]["case"]
            t, e = mapping_search("M", case)
            profile("M", [job(case, "time_selected", t["route"]),
                          job(case, "energy_selected", e["route"])])
        else:
            def characterize(variant):
                return variant, {r["case_id"]: r for r in profile(variant,
                    [job(c, "characterization") for c in characterization])}
            with ThreadPoolExecutor(max_workers=getattr(args, "jobs", 1)) as pool:
                characterized = dict(pool.map(characterize, ["H", *variants]))
            baseline = characterized.pop("H")
            candidates = characterized
            ranking = rank_compositions(baseline, candidates)
            chosen = ranking[0]["variant"]
            # Seal the composition and scoring inputs before any reserved profiling.
            save(directory / "frozen-selection.json", dict(protocol_sha256=audit["protocol_sha256"],
                selected=chosen, ranking=ranking, baseline=baseline, candidates=candidates,
                status="FUNCTIONAL_RTL_MODEL", missing_kernels=[]))
            audit.update(selected=chosen, ranking=ranking)
            audit["frozen_sha256"] = file_digest(directory / "frozen-selection.json")
            def search(task):
                variant, case = task
                return (variant, case["case_id"]), mapping_search(variant, case)
            tasks = [(v, c) for c in reserved for v in ("H", chosen)]
            with ThreadPoolExecutor(max_workers=getattr(args, "jobs", 1)) as pool:
                choices = dict(pool.map(search, tasks))
            h_jobs, m_jobs = [], []
            for case in reserved:
                h_time, _ = choices["H", case["case_id"]]
                m_time, m_energy = choices[chosen, case["case_id"]]
                h_jobs.append(job(case, "baseline_time_selected", h_time["route"]))
                m_jobs += [job(case, "time_selected", m_time["route"]),
                           job(case, "energy_selected", m_energy["route"])]
            with ThreadPoolExecutor(max_workers=getattr(args, "jobs", 1)) as pool:
                list(pool.map(lambda task: profile(*task), [("H", h_jobs), (chosen, m_jobs)]))
        if file_digest(directory / "protocol.json") != audit["protocol_sha256"]:
            raise ValueError("Frozen selection protocol changed during execution")
        if file_digest(model_path) != identity["sha256"]:
            raise ValueError("Frozen cost model changed during execution")
        if audit.get("frozen_sha256") and file_digest(directory / "frozen-selection.json") != audit["frozen_sha256"]:
            raise ValueError("Frozen composition changed during reserved evaluation")
        audit["status"] = "PASS_FUNCTIONAL_RTL_MODEL"
        passed = True
    except (OSError, ValueError, KeyError) as error:
        audit.update(status="FAIL", reason=str(error))
        print(f"FAIL {experiment} selection: {error}", flush=True)
        passed = False
    searches.sort(key=lambda s: (s["case_id"], s["variant"]))
    save(directory / "selection.json", audit)
    for path, source in reports:
        source.update(selection_status=audit["status"], selection_scope="FUNCTIONAL_RTL_MODEL")
        options = ["--experiment", experiment]
        for case in args.case or []:
            options += ["--case", case]
        source["reproduce"] = (f"make thesis-run SIM={args.sim} THESIS_BUILD={shlex.quote(str(output))} "
            f"THESIS_ESTIMATE_MODEL={shlex.quote(str(model_path))} THESIS_ARGS={shlex.quote(shlex.join(options))}")
        for name, filename in (("selection_protocol", "protocol.json"),
                               ("selection_model", "model.toml"), ("selection_audit", "selection.json"),
                               ("selection_frozen", "frozen-selection.json")):
            artifact = directory / filename
            if artifact.is_file():
                source["artifacts"][name] = str(artifact)
                source.setdefault("artifact_sha256", {})[name] = file_digest(artifact)
        save(path / "summary.json", source)
    print(f"{experiment} {audit['status']}: {directory}", flush=True)
    return passed
