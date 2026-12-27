"""Plan, execute and collect the thesis experiment campaign (Python/PyUVM only)."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from cases import ROOT, architecture, campaign, digest, manifest_lanes, scenarios, workload
from bundle import generate
from results import collect
from schedule import grouping_candidates
from flavor.generate import digest as file_digest, verify_bundle
from flavor.model import dumps

sys.path.insert(0, str(ROOT / "src/val/lib"))
from mosaic_uvm.regression import (passed_test, require_simulator, run_simulation,
                                   simulator_bin_dir)
from mosaic_uvm.process import run_logged


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix=".record-", delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(json.dumps(value, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def vcs_version(output):
    """Extract an actual VCS release identifier, independently of exit status.

    -ID can print a product identity and still fail a later launcher check.
    Preserve that failure in the raw record; compilation/simulation validate
    tool readiness separately. Host IDs and installation directory names alone
    cannot identify a simulator release.
    """
    release = r"([A-Z]-\d{4}\.\d{2}[A-Za-z0-9_.+-]*)"
    patterns = (
        rf"^\s*VCS(?:[- ]MX)?(?:\s+compiler)?\s+version\s*[:=]\s*"
        rf"(?:VCS(?:[- ]MX)?\s+)?{release}",
        rf"^\s*Compiler\s+version\s*[:=]\s*VCS(?:[- ]MX)?\s+{release}",
        rf"^\s*VCS(?:[- ]MX)?\s+{release}",
    )
    for pattern in patterns:
        match = re.search(pattern, output, re.I | re.M)
        if match:
            return match[1]
    # The compiler banner puts the product and release on separate lines.
    if re.search(r"^\s*(?:Chronologic\s+)?VCS\b.*(?:\(TM\)|\(R\)|®|™)", output, re.I | re.M):
        match = re.search(rf"^\s*Version\s+{release}", output, re.I | re.M)
        if match:
            return match[1]
    return None


def simulator_info(args, *, process_runner=None):
    """Check and query the same executable directory used by the simulation."""
    require_simulator(args)
    name = "iverilog" if args.sim == "icarus" else "vcs"
    executable = shutil.which(name, path=str(args.sim_bin_dir) if args.sim_bin_dir else None)
    # cocotb's VCS backend compiles in 64-bit mode. Query the same executable
    # mode rather than depending on the site's default architecture.
    command = [executable, *(["-V"] if args.sim == "icarus" else ["-full64", "-ID"])]
    if process_runner is None:
        version = subprocess.run(command, text=True, capture_output=True, stdin=subprocess.DEVNULL,
                                 timeout=getattr(args, "tool_timeout", 30))
    else:
        version = process_runner(command, timeout=getattr(args, "tool_timeout", 30),
                                 capture_output=True)
    stdout, stderr = version.stdout or "", version.stderr or ""
    output = stdout + stderr
    return dict(executable=executable, command=command, returncode=version.returncode,
                version=output, version_id=vcs_version(output) if args.sim == "vcs" else None,
                stdout=stdout, stderr=stderr)


def provenance():
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    paths = [*Path(__file__).parent.rglob("*.py"), Path(__file__).with_name("campaign.toml"),
             *Path(__file__).parent.glob("coactivity-partition.json"),
             ROOT / "Makefile", *list((ROOT / "src/val/mosaic_blocks").glob("*/model.py")),
             *list((ROOT / "src/val/lib/mosaic_uvm").glob("*.py")),
             *list((ROOT / "flows/synth").glob("*.py")),
             *list((ROOT / "flows/synth").glob("*.tcl")),
             *list((ROOT / "src/val/mosaic_blocks").glob("*/layout.py")),
             ROOT / "src/val/mosaic_blocks/flavor/driver.py",
             Path(__file__).parent / "validation/activity_tb.sv",
             *(ROOT / "src/rtl/common" / name for name in
               ("clock_gate.sv", "operand_isolation.sv", "write_gate.sv"))]
    return dict(git_revision=revision, verification_sha256={str(p.relative_to(ROOT)): file_digest(p)
                for p in sorted(paths)}, dirty=bool(subprocess.check_output(
                    ["git", "status", "--porcelain"], cwd=ROOT, text=True)))


def plan(output):
    config = campaign()
    variants = ("H", "M", *(f"M{n}_{place}" for n in config["candidate_vct_counts"]
                            for place in config["candidate_placements"]))
    records = []
    from flavor.model import resolve
    for name in variants:
        document = architecture(name)
        resolved, geometry = resolve(document)
        path = output / "descriptors" / f"{name}.toml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dumps(document))
        records.append(dict(variant=name, descriptor=str(path.relative_to(output)),
            architecture_sha256=digest(resolved), geometry={k: v for k, v in geometry.items()
                                                           if k != "native"},
            tiles=resolved["cluster"]["tiles"],
            grouping_candidates=grouping_candidates(resolved["cluster"])))
    cases = [workload(family, count, role=role)
        for family, settings in config["workloads"].items()
        for role, key in (("characterization", "characterization_sizes"),
                          ("reserved", "reserved_sizes")) for count in settings[key]]
    frozen = {case["input_sha256"]: case for case in cases}
    for experiment in ("E0", "D0", "Y1", "E1", "E2", "E3", "E4", "E5", "E6", "E7"):
        frozen.update({job["case"]["input_sha256"]: job["case"] for job in scenarios(experiment)})
    cases = sorted(frozen.values(), key=lambda c: (c["case_id"], c["input_sha256"]))
    record = dict(schema=config["schema"], provenance=provenance(), variants=records,
        cases=cases, experiments=config["experiments"],
        tools={name: shutil.which(name) for name in ("iverilog", "vvp", "vcs", "dc_shell", "pt_shell")},
        thesis_sources="MastersDegreeThesis was not found locally; scope follows "
                       "doc/tesis-pruebas-y-resultados.md; external comparison awaits its artifact")
    save(output / "plan.json", record)
    print(f"Planned {len(records)} compositions, {len(cases)} frozen inputs and E0–E10: {output}")
    return record


def summary(experiment, variant, job, record, bundle, origin):
    case = job["case"]
    manifest = json.loads((bundle / "manifest.json").read_text())
    tiles = manifest["descriptor"]["tiles"]
    return dict(experiment=experiment, case_id=case["case_id"], workload=case["workload"],
        workload_count=case["count"], expected_outputs=len(case["expected"]) * job.get("repetitions", 1),
        tile_positions={kind.lower(): [[t["row"], t["col"]] for t in tiles if t["class"] == kind]
                        for kind in ("BCT", "VCT", "MST")},
        case_role=case["case_role"], variant=variant, policy=job["policy"],
        build_id=record["build_id"], git_revision=origin["git_revision"], seed=case["seed"],
        input_sha256=case["input_sha256"], numeric_contract={k: case[k] for k in (
            "element_width", "accumulator_width", "signed", "overflow")},
        operating_point=None, provenance=origin, scenario_id=digest(job),
        controls={k: v for k, v in job.items() if k != "case"},
        contrast=", ".join(f"{k}={v}" for k, v in job.items() if k not in ("case", "policy")),
        composition={kind.lower(): sum(t["class"] == kind for t in tiles)
                     for kind in ("BCT", "VCT", "MST")},
        scope="full_cgra", selection_role=job.get("selection_role", ""),
        geometry=manifest["geometry"],
        domain_model="RTL with delayed supply peers" if experiment in ("D0", "D0W", "Y1")
            else "not exercised",
        status=dict(generation="PASS", rtl="NOT_RUN", domains="NOT_RUN",
                    power_intent="NOT_RUN", energy="BLOCKED"),
        metrics=dict(kernel_cycles=None, kernel_time_s=None, verified_outputs=None,
            energy_kernel_j=None, energy_per_output_j=None, energy_config_j=None,
            annotation_pct=None), windows={}, artifacts=dict(bundle=str(bundle)),
        reason="No phase-matched gate-level activity/power report; technology and operating "
               "point must be configured on the licensed server.")


def execute_batch(args, output, experiment, variant, jobs, origin, *, activity=False):
    """Run an immutable PyUVM suite and retain one report for every requested job."""
    if not jobs:
        raise ValueError(f"No matching runnable cases for {experiment}/{variant}")
    print(f"Preparing {experiment}/{variant}: simulator={args.sim}", flush=True)
    bundle = None
    record = None
    if not activity:
        masks = {job.get("activity_mask") for job in jobs}
        if len(masks) != 1:
            raise ValueError("Each immutable native bundle needs one activity mask")
        bundle, record = generate(architecture(variant), output / "bundles",
                                  power=experiment in ("D0", "D0W", "Y1"), activity_mask=masks.pop(),
                                  power_group=dict(STAGGER_CYCLES=jobs[0].get("power_stagger", 0))
                                  if jobs[0].get("power_request") == "group" else None)
    from activity import summary as activity_summary

    failures = 0
    parent = output / "simulation" / experiment / variant
    parent.mkdir(parents=True, exist_ok=True)
    # Never overwrite raw evidence referenced by an earlier comparison.
    suite = Path(tempfile.mkdtemp(prefix="attempt-", dir=parent))
    jobfile = suite / "jobs.json"
    save(jobfile, jobs)
    reports = []
    for index, job in enumerate(jobs):
        row = (activity_summary(experiment, variant, job, origin) if activity else
               summary(experiment, variant, job, record, bundle, origin))
        path = output / "runs" / experiment / (
            f"{variant}_{job.get('case', job)['case_id']}_{digest(job)[:12]}")
        save(path / "summary.json", row)
        reports.append((path, row))
        for name in ("functional.json", "trace.json"):
            (suite / f"case_{index:02d}" / name).unlink(missing_ok=True)
    started = time.monotonic()
    try:
        save(suite / "tool.json", simulator_info(args))
        sources = (" ".join(str(ROOT / "src/rtl/common" / name) for name in
            ("clock_gate.sv", "operand_isolation.sv", "write_gate.sv")) + " " +
            str(Path(__file__).parent / "validation/activity_tb.sv") if activity else
            " ".join(str(bundle / p) for p in (bundle / "sources.f").read_text().splitlines()))
        print(f"Running {experiment}/{variant}: {len(jobs)} PyUVM cases", flush=True)
        result, log, xml, coverage = run_simulation(args, ROOT,
            Path(__file__).parent / "validation", "activity_tb" if activity else "cluster",
            "test_activity" if activity else "test_thesis",
            "ActivityTest" if activity else "ThesisTest",
            suite, sources, environment=dict(THESIS_SEED=str(campaign()["seed"]),
                THESIS_BUNDLE=str(bundle), THESIS_OUTPUT=str(suite), THESIS_JOBS=str(jobfile)),
            process_runner=lambda command, log, **kwargs: run_logged(command, log,
                stage=f"RTL {experiment}/{variant}", stream=False, **kwargs))
        passed = result.returncode == 0
        if passed:
            passed_test(xml, "ActivityTest" if activity else "ThesisTest",
                        "test_activity" if activity else "test_thesis")
            assert json.loads(coverage.read_text())["status"] == "PASS"
        if not activity:
            verify_bundle(bundle)
        if provenance() != origin:
            raise ValueError("Experiment verification sources changed during execution")
        for index, (path, row) in enumerate(reports):
            raw = suite / f"case_{index:02d}" / "functional.json"
            if raw.exists():
                data = json.loads(raw.read_text())
                row["status"]["rtl"] = data["status"]
                row["status"]["domains"] = (data["status"] if experiment in ("D0", "D0W", "Y1")
                                            else "NOT_RUN")
                row["metrics"].update(data["metrics"])
                row["windows"] = data.get("windows", {})
                row["artifacts"]["functional"] = str(raw)
                if not activity:
                    row["artifacts"]["trace"] = str(raw.with_name("trace.json"))
                if data["status"] != "PASS":
                    row["reason"] = f"Functional failure during {data.get('phase', 'activity')}; see simulation log"
            else:
                row["status"]["rtl"] = "NOT_RUN"
                row["reason"] = "Earlier case failed; inspect suite log"
            row["artifacts"].update(log=str(log), xml=str(xml))
            for name in ("command", "status"):
                metadata = log.with_name(log.name + f".{name}.json")
                if metadata.is_file():
                    row["artifacts"][f"process_{name}"] = str(metadata)
            row["artifact_sha256"] = {name: file_digest(file)
                for name, file in row["artifacts"].items() if Path(file).is_file()}
            row.update(simulator=args.sim, wall_time_s=time.monotonic() - started,
                reproduce=f"make thesis-run SIM={args.sim} THESIS_ARGS='--experiment "
                          f"{experiment} --variant {variant}"
                          f"{' --component-activity' if activity else ''}'")
            save(path / "summary.json", row)
        if not passed:
            failures += 1
            print(f"FAIL {experiment}/{variant}: {log}", flush=True)
        else:
            print(f"PASS {experiment}/{variant}: {len(jobs)} cases | {log}", flush=True)
    except (FileNotFoundError, subprocess.TimeoutExpired) as error:
        for path, row in reports:
            row["status"]["rtl"] = "BLOCKED"
            row["reason"] = str(error)
            save(path / "summary.json", row)
        failures += 1
        print(f"BLOCKED {experiment}/{variant}: {error}", file=sys.stderr, flush=True)
        if isinstance(error, FileNotFoundError):
            hint = ("Set VCS_HOME to the VCS installation root or VCS_BIN_DIR "
                    "to its executable directory." if args.sim == "vcs" else
                    "Check PATH or set ICARUS_BIN_DIR to the directory "
                    "containing iverilog and vvp.")
            print(hint, file=sys.stderr, flush=True)
        print(f"Case summaries: {output / 'runs' / experiment}",
              file=sys.stderr, flush=True)
    except Exception as error:
        for path, row in reports:
            row["status"]["rtl"] = "FAIL"
            row["reason"] = str(error)
            save(path / "summary.json", row)
        failures += 1
        print(f"FAIL {experiment}/{variant}: {error}", flush=True)
    return reports, not failures


def run(args, output):
    from activity import jobs as activity_jobs
    from selection import run_selection

    planned = plan(output)
    definitions = {item["id"]: item for item in planned["experiments"]}
    experiments = (list(definitions) if getattr(args, "all", False) else
                   args.experiment or ["E0", "D0"])
    origin = provenance()
    failures = 0
    for experiment in experiments:
        definition = definitions[experiment]
        if definition["executor"] == "pending":
            path = output / "runs" / experiment / "pending"
            save(path / "summary.json", dict(experiment=experiment, variant="external",
                scope="external_comparison", case_id="pending",
                status=dict(generation="NOT_RUN", rtl="BLOCKED", domains="NOT_RUN",
                            power_intent="NOT_RUN", energy="BLOCKED"), metrics={},
                reason="; ".join(definition.get("requires", []))))
            print(f"PENDING {experiment}: external reference implementation unavailable", flush=True)
            continue
        if experiment in ("E8", "E9"):
            failures += not run_selection(args, output, experiment, origin, execute_batch)
            continue
        if experiment in ("E1", "E2") and getattr(args, "component_activity", False):
            jobs = activity_jobs(experiment, args.variant)
            if args.case:
                jobs = [job for job in jobs if job["case_id"] in args.case]
            for variant in sorted({job["variant"] for job in jobs}):
                _, passed = execute_batch(args, output, experiment, variant,
                    [job for job in jobs if job["variant"] == variant], origin, activity=True)
                failures += not passed
            if not jobs:
                raise ValueError(f"No matching runnable cases for {experiment}")
            continue
        variants = args.variant or (["H", "M"] if experiment in ("E0", "E1") else ["M"])
        tasks = []
        for variant in variants:
            jobs = scenarios(experiment, lanes=manifest_lanes(variant))
            if args.case:
                jobs = [job for job in jobs if job["case"]["case_id"] in args.case]
            if not jobs:
                raise ValueError(f"No matching runnable cases for {experiment}/{variant}")
            if experiment in ("D0", "Y1") and getattr(args, "power_request", None):
                # Defaults add no key, so the historical D0 scenarios keep their identity.
                extra = {key: value for key, value in (("supply_delay", args.supply_delay),
                    ("power_stagger", args.power_stagger)) if value is not None}
                jobs = [job | extra | ({} if mode == "serial" else dict(power_request=mode))
                        for mode in args.power_request for job in jobs
                        if mode == "serial" or job["policy"] == "phase_aware"]
            if getattr(args, "batch", None):
                jobs = [job for job in jobs if job.get("batch") in args.batch]
            # One immutable bundle per activity mask and power request hardware.
            split = lambda job: (job.get("activity_mask"), job.get("batch"),
                                 job.get("power_request") == "group")
            for key in dict.fromkeys(map(split, jobs)):
                tasks.append((variant, [job for job in jobs if split(job) == key]))
        def execute(task):
            variant, jobs = task
            return execute_batch(args, output, experiment, variant, jobs, origin)[1]
        with ThreadPoolExecutor(max_workers=getattr(args, "jobs", 1)) as pool:
            failures += sum(not passed for passed in pool.map(execute, tasks))
    collect(output)
    print(f"Reports: {output / 'thesis-summary.md'}", flush=True)
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run", "report"))
    parser.add_argument("--output", type=Path, default=ROOT / "build/thesis")
    parser.add_argument("--sim", choices=("vcs", "icarus"), default="vcs")
    parser.add_argument("--sim-bin-dir", type=Path,
                        help="Simulator executable directory (otherwise use the environment/PATH)")
    parser.add_argument("--make", default="make")
    parser.add_argument("--compile-args", default="")
    parser.add_argument("--sim-args", default="")
    parser.add_argument("--experiment", action="append",
                        choices=[e["id"] for e in campaign()["experiments"]])
    parser.add_argument("--variant", action="append", choices=("H", "M", *(
        f"M{n}_{p}" for n in (2, 4, 6) for p in ("near", "far"))))
    parser.add_argument("--case", action="append")
    parser.add_argument("--batch", action="append",
                        help="D0W only: run the named batches with their always-on reference")
    parser.add_argument("--all", action="store_true", help="Run all available simulation scenarios")
    parser.add_argument("--component-activity", action="store_true",
                        help="Run the auxiliary common-cell E1/E2 harness instead of the native grid")
    parser.add_argument("--power-request", action="append",
                        choices=("serial", "parallel", "group"),
                        help="D0 and Y1: one native request per tile (default), the same requests "
                             "offered in one cycle, or one request per domain")
    parser.add_argument("--supply-delay", type=int,
                        help="D0 and Y1 with --power-request: modeled supply/isolation delay in cycles")
    parser.add_argument("--power-stagger", type=int,
                        help="D0 and Y1 with --power-request group: cycles between tile wake-ups")
    parser.add_argument("--jobs", type=int, default=1, help="Concurrent independent RTL batches; default 1 for license limits")
    parser.add_argument("--estimate-model", type=Path,
                        help="Architectural cost model for E8/E9; never physical power evidence")
    args = parser.parse_args()
    if not 1 <= args.jobs <= 8:
        parser.error("--jobs must be between 1 and 8")
    args.sim_bin_dir = simulator_bin_dir(args.sim, args.sim_bin_dir)
    if campaign()["clock_period_ns"] != 10:
        parser.error("The portable native driver uses a 10 ns reference period")
    output = args.output.resolve()
    if args.command == "plan":
        plan(output)
    elif args.command == "run":
        return run(args, output)
    else:
        collect(output)
        print(output / "thesis-summary.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
