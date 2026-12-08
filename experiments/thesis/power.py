"""Measure passing thesis scenarios with DC, windowed VCS SAIF and PrimeTime.

The ordinary thesis-run target remains a functional RTL campaign. This opt-in
stage reruns its exact job at gate level, discovers gate phase markers, and
replays it with one reset SAIF capture per configuration/kernel segment.
Reports are attached only after the replay, timing and source hashes pass.
"""

import argparse
from copy import copy
from functools import partial
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib

from attach_power import attach
from cases import ROOT, campaign, digest
from flavor.generate import digest as file_digest, verify_bundle
from results import collect, finite
from run import provenance, save, simulator_info, vcs_version
from mosaic_uvm.regression import passed_test, run_simulation, simulator_bin_dir
from mosaic_uvm.process import duration, run_logged
import synth_cache


def progress(args, stage, **options):
    """Keep case identity and heartbeat settings consistent across native tools."""
    context = getattr(args, "progress_context", "preflight")
    return partial(run_logged, stage=f"{context} | {stage}",
                   interval=getattr(args, "progress_interval", 30),
                   stream=not getattr(args, "quiet_tools", False), **options)


def readable(path):
    """Fail before a licensed tool starts when a required input is absent."""
    path = Path(path).expanduser().resolve()
    if not path.is_file() or not path.stat().st_size:
        raise FileNotFoundError(f"Input missing or empty: {path}")
    return path


def dc_version(output):
    """Read the DC release from its explicit product/version line."""
    release = r"([A-Z]-\d{4}\.\d{2}[A-Za-z0-9_.+-]*)"
    match = re.search(rf"^[ \t]*dc_shell[ \t]+version[ \t]*[-:=][ \t]*{release}",
                      output, re.I | re.M)
    return match[1] if match else None


def tool_info(executable, *, timeout=120, no_init=False, arguments="", product=None, log=None,
              progress_interval=30, stage="tool version"):
    """Identify a tool noninteractively, optionally bypassing initialization.

    Metadata probes request no_init; analysis still starts normally and loads
    the configured library/tool setup. Site options such as architecture and
    execution mode must match the actual tool invocation. Each probe owns a
    process group so a timed-out launcher cannot leave its children running.
    Some DC installations return 1 after printing a valid -version response.
    Only that status and an explicit DC identity qualify for this exception;
    synthesis and power-analysis exit codes remain strict.
    """
    finite(timeout, "tool version timeout", positive=True)
    resolved = shutil.which(executable)
    if not resolved:
        raise FileNotFoundError(f"Tool missing: {executable}")
    command = [resolved, *shlex.split(arguments), *(["-no_init"] if no_init else []), "-version"]
    with tempfile.TemporaryDirectory(prefix="mosaic-tool-probe-") as scratch:
        probe_log = Path(log) if log is not None else Path(scratch) / "version.log"
        timed_out = False
        try:
            result = run_logged(command, probe_log, stage=stage, interval=progress_interval,
                                stream=False, timeout=timeout, capture_output=True)
            output, returncode = result.stdout, result.returncode
        except subprocess.TimeoutExpired as error:
            timed_out = True
            output, returncode = error.output or "", "TIMED_OUT"
    if log is not None:
        log = Path(log)
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(f"Command: {shlex.join(command)}\n"
                       f"Timeout: {timeout:g} s\nExit: {returncode}\n" + output)
    diagnostic = f" See {log}." if log is not None else ""
    detail = output.strip()[-1000:] or "The query produced no output."
    if timed_out:
        raise ValueError(f"Tool version query exceeded {timeout:g} s: {resolved}.{diagnostic} "
                         "Increase THESIS_TOOL_TIMEOUT (CLI: --tool-timeout) if startup is slow; "
                         "otherwise check the tool launcher and license environment.\n" + detail)
    release = dc_version(output) if product == "dc" else None
    identified_dc = product == "dc" and release is not None
    status_ok = returncode == 0 or (identified_dc and returncode == 1)
    if (not status_ok or
            not output.strip() or product == "dc" and not identified_dc):
        raise ValueError(f"Cannot identify tool version: {resolved} "
                         f"(exit {returncode}).{diagnostic}\n{detail}")
    if returncode:
        print(f"Design Compiler release {release} identified; version query exited "
              f"{returncode}.{diagnostic}", flush=True)
    return dict(executable=resolved, command=command, returncode=returncode,
                version=release or output.strip(), version_id=release, output=output,
                timeout_s=timeout, log=str(log) if log else None)


def settings(args):
    if not args.config:
        raise FileNotFoundError("Set THESIS_POWER_CONFIG to a site TOML file; see power.example.toml")
    args.config = readable(args.config)
    config = tomllib.loads(args.config.read_text())
    point = config["operating_point"]
    for name in ("technology", "library_corner", "memory_model"):
        if (not isinstance(point.get(name), str) or not point[name].strip() or
                point[name].startswith("SET_TO_")):
            raise ValueError(f"Configure operating_point.{name}")
    finite(point["voltage_v"], "voltage", positive=True)
    if point["clock_period_ns"] != campaign()["clock_period_ns"]:
        raise ValueError("The thesis driver and operating point require a 10 ns clock")
    for name in ("tech_setup", "dc_setup", "power_tech_setup", "power_tool_setup",
                 "synth_block_constraints", "synth_constraints"):
        value = getattr(args, name, "")
        if value:
            setattr(args, name, readable(value))
    args.power_tech_setup = args.power_tech_setup or args.tech_setup
    if not args.power_tech_setup:
        raise FileNotFoundError("Set POWER_TECH_SETUP_TCL (or TECH_SETUP_TCL)")
    args.cell_models = [readable(p) for p in shlex.split(args.cell_models)]
    if not args.cell_models:
        raise FileNotFoundError("Set CELL_MODELS to the mapped standard-cell/memory Verilog models")
    finite(args.tool_timeout, "tool version timeout", positive=True)
    args.sim_bin_dir = simulator_bin_dir("vcs", args.sim_bin_dir)
    checks = args.output.resolve() / "power/tool-checks"
    checks.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="attempt-", dir=checks))
    print(f"Checking VCS and PrimeTime versions (timeout {args.tool_timeout:g} s each): "
          f"{directory}", flush=True)
    simulator = simulator_info(args, process_runner=progress(args, "VCS version",
        log=directory / "vcs-version.log"))
    vcs_record = directory / "vcs-version.json"
    save(vcs_record, simulator)
    release = simulator.get("version_id") or vcs_version(simulator["version"])
    if not release:
        detail = simulator["version"].strip()[-1000:] or "The query produced no output."
        raise ValueError(f"Cannot identify the VCS version: {simulator.get('executable', 'vcs')} "
                         f"(exit {simulator['returncode']}); see {vcs_record}.\n{detail}")
    if simulator["returncode"]:
        print(f"VCS release {release} identified; version query exited "
              f"{simulator['returncode']}. Diagnostics: {vcs_record}", flush=True)
    versions = dict(simulator=simulator, power=tool_info(args.power_shell,
        timeout=args.tool_timeout, no_init=True, arguments=args.power_args,
        progress_interval=getattr(args, "progress_interval", 30), stage="preflight | PrimeTime version",
        log=directory / "primetime-version.log"))
    print(f"Tools identified: VCS {release}; PrimeTime diagnostics: "
          f"{directory / 'primetime-version.log'}", flush=True)
    return config, point | dict(simulator_version=release,
                               power_tool_version=versions["power"]["version"]), versions


def make(args, target, variables, log, *, environment=None):
    """Use argument vectors; paths/options never pass through a new shell."""
    command = [args.make, "--no-print-directory", "-C", str(ROOT), "-f", "Makefile", target,
               f"PYTHON_BIN={sys.executable}", f"PYTHON={sys.executable}",
               *(f"{k}={v}" for k, v in variables.items())]
    stage = "Design Compiler synthesis" if target == "synth" else f"PrimeTime {Path(log).parent.name}"
    result = progress(args, stage)(command, log, env=os.environ | (environment or {}))
    if result.returncode:
        raise RuntimeError(f"{target} failed (exit {result.returncode}); see {log}")


def synthesis_dependencies(args, directory, variables):
    """Ask DC to resolve library names and nested private setup scripts.

    A new probe on every lookup also detects changes to library search order.
    Extra files cover site inputs read by custom Tcl commands rather than source.
    Probe time is independent of the multi-hour compile and has its own timeout.
    """
    script = Path(__file__).with_name("synth_dependencies.tcl")
    listing = directory / "cache-dependencies.json"
    listing.unlink(missing_ok=True)
    environment = os.environ | {k: str(v) for k, v in variables.items()} | dict(
        MOSAIC_CACHE_PROJECT=str(ROOT),
        MOSAIC_CACHE_BUILD=str(directory), MOSAIC_CACHE_TECH=str(args.tech_setup),
        MOSAIC_CACHE_DC=str(args.dc_setup), MOSAIC_CACHE_DEPENDENCIES=str(listing))
    mapping = dict(TOP="COCOTB_TOPLEVEL", TECH_SETUP="TECH_SETUP_TCL", DC_SETUP="DC_SETUP_TCL",
        BUILD="SYNTH_BUILD", CONSTRAINTS="SYNTH_CONSTRAINTS", CLOCK_PORT="SYNTH_CLOCK_PORT",
        CLOCK_PERIOD="SYNTH_CLOCK_PERIOD", CPUS="SYNTH_CPUS", PARAMETERS="SYNTH_PARAMETERS",
        COMPILE_ARGS="SYNTH_COMPILE_ARGS", BLOCK_CONSTRAINTS="SYNTH_BLOCK_CONSTRAINTS")
    environment.update({f"MOSAIC_SYNTH_{name}": str(variables[key])
                        for name, key in mapping.items()})
    environment["MOSAIC_SYNTH_RTL"] = " ".join(
        "{" + p + "}" for p in variables["VERILOG_SOURCES"].split())
    environment["MOSAIC_SYNTH_INCLUDES"] = " ".join(
        "{" + p + "}" for p in variables["VERILOG_INCLUDE_DIRS"].split())
    command = [args.dc_shell, *shlex.split(args.dc_args), "-f", str(script)]
    result = progress(args, "Design Compiler cache dependencies")(
        command, directory / "cache-dependencies.log", cwd=directory,
        env=environment, timeout=args.tool_timeout)
    if result.returncode or not listing.is_file():
        raise ValueError(f"Cannot resolve synthesis cache dependencies; see "
                         f"{directory / 'cache-dependencies.log'}. "
                         "THESIS_SYNTH_CACHE= disables persistent reuse for custom site flows.")
    paths = [Path(p) for p in json.loads(listing.read_text())]
    paths += [readable(p) for p in shlex.split(getattr(args, "synth_cache_inputs", ""))]
    # DC can load startup files before entering our script, outside its source
    # trace. Include the standard home/local/installation setup locations too.
    executable = Path(shutil.which(args.dc_shell) or args.dc_shell).resolve()
    startups = [Path.home() / ".synopsys_dc.setup", directory / ".synopsys_dc.setup",
                executable.parent.parent / "admin/setup/.synopsys_dc.setup"]
    paths += [p for p in startups if p.is_file()]
    paths += [executable]
    if not paths:
        raise ValueError("DC returned no synthesis cache dependencies")
    return paths


def design_inputs(args, config, row, directory):
    """Synthesize the immutable experiment export, or select an exact build handoff.

    External handoffs are indexed by build_id, since D0 and E0 can have the
    same tile composition but different power-control hardware. Never guess
    a physical netlist from a variant name alone.
    """
    handoff = config.get("netlists", {}).get(row["build_id"])
    if handoff is not None:
        inputs = {}
        for name in ("netlist", "sdc", "sdf", "spef"):
            if handoff.get(name):
                path = Path(handoff[name]).expanduser()
                inputs[name] = readable(path if path.is_absolute() else args.config.parent / path)
        if not {"netlist", "sdc"} <= inputs.keys():
            raise ValueError("An external handoff needs netlist and sdc")
        if "spef" in inputs and "sdf" not in inputs:
            raise ValueError("Post-route thesis analysis requires matching SDF and SPEF")
        print(f"Using external handoff {row['build_id'][:12]}: {inputs['netlist']}", flush=True)
        return inputs
    if not args.tech_setup:
        raise FileNotFoundError("Set TECH_SETUP_TCL for synthesis, or configure an exact build netlist")
    bundle = Path(row["artifacts"]["bundle"])
    directory.mkdir(parents=True, exist_ok=True)
    version = getattr(args, "dc_version_info", None)
    if version is None:
        version = tool_info(args.dc_shell, timeout=args.tool_timeout, no_init=True,
            arguments=args.dc_args, product="dc", log=directory / "dc-version.log",
            progress_interval=getattr(args, "progress_interval", 30),
            stage=f"{getattr(args, 'progress_context', 'preflight')} | Design Compiler version")
        args.dc_version_info = version
    save(directory / "tool.json", version)
    sources = [str(bundle / p) for p in (bundle / "sources.f").read_text().splitlines()]
    variables = dict(COCOTB_TOPLEVEL="cluster", SYNTH_BUILD=directory,
        TECH_SETUP_TCL=args.tech_setup,
        DC_SETUP_TCL=args.dc_setup, DC_SHELL=args.dc_shell, DC_ARGS=args.dc_args,
        SYNTH_CLOCK_PORT="i_clk", SYNTH_CLOCK_PERIOD=10, SYNTH_CPUS=args.synth_cpus,
        SYNTH_CONSTRAINTS=args.synth_constraints, SYNTH_COMPILE_ARGS=args.synth_compile_args,
        SYNTH_MODE=getattr(args, "synth_mode", "top-down"),
        SYNTH_BLOCK_CONSTRAINTS=getattr(args, "synth_block_constraints", ""),
        SYNTH_PARAMETERS="",
        VERILOG_INCLUDE_DIRS=" ".join(sorted({str(Path(p).parent) for p in sources})),
        VERILOG_SOURCES=" ".join(sources))
    cache_root = getattr(args, "synth_cache", None)
    if cache_root:
        dependencies = synthesis_dependencies(args, directory, variables)
        request = synth_cache.identity(variables, bundle, version, dependencies)
        key = synth_cache.content_key(request)
        save(directory / "cache-request.json", request)
        with synth_cache.locked(cache_root, key) as entry:
            inputs = (None if getattr(args, "force_synth", False)
                      else synth_cache.lookup(entry, request))
            if inputs is not None:
                print(f"Synthesis cache HIT {key[:12]}: {inputs['netlist']}", flush=True)
            else:
                print(f"Synthesis cache MISS {key[:12]}: {entry}", flush=True)
                inputs = compile_design(args, row, variables, directory)
                if synth_cache.identity(variables, bundle, version, dependencies) != request:
                    raise ValueError("Synthesis inputs changed during compilation; reuse rejected")
                synth_cache.publish(entry, request, inputs)
            save(directory / "cache-use.json", dict(key=key, entry=str(entry),
                outputs={k: str(v) for k, v in inputs.items()}))
            return inputs
    return compile_design(args, row, variables, directory)


def compile_design(args, row, variables, directory):
    """Build a fresh attempt only on a cache miss; never clean a cached build."""
    print(f"Synthesizing {row['variant']} / {row['build_id'][:12]} | "
          f"mode={variables['SYNTH_MODE']} | CPUs={args.synth_cpus} | "
          f"compile_args={args.synth_compile_args or '(default)'}", flush=True)
    make(args, "synth", variables, directory / "make.log")
    inputs = {name: readable(directory / "netlist" / filename) for name, filename in (
        ("netlist", "cluster_syn.v"), ("sdc", "cluster.sdc"), ("sdf", "cluster.sdf"))}
    if variables["SYNTH_MODE"] == "bottom-up":
        inputs["synthesis_manifest"] = readable(directory / "hierarchical/synthesis.json")
    return inputs


def captures(gate):
    """Keep all disjoint intervals; never include host readback between repeats."""
    intervals = []
    for phase in ("configuration", "kernel"):
        windows = gate["windows"][phase + "_segments"]
        if not windows:
            raise ValueError(f"No gate {phase} markers")
        for index, window in enumerate(windows):
            start = finite(window["start_time_ns"], "phase start")
            end = finite(window["end_time_ns"], "phase end", positive=True)
            duration = (window["end_cycle"] - window["start_cycle"]) * window["clock_period_ns"]
            if not math.isclose(end - start, duration, abs_tol=1e-9) or duration <= 0:
                raise ValueError("Inconsistent absolute and cycle gate markers")
            intervals.append(dict(phase=phase, index=index, window=window,
                                  filename=f"{phase}-{index:03d}.saif"))
    intervals.sort(key=lambda item: item["window"]["start_time_ns"])
    previous = 0
    for item in intervals:
        if item["window"]["start_time_ns"] < previous:
            raise ValueError("Phase capture windows overlap")
        previous = item["window"]["end_time_ns"]
    return intervals


def capture_script(intervals, path):
    """Generate numeric UCLI stops; file paths are supplied as environment data.

    power -reset starts fresh counters for each segment. run uses an explicit
    ns suffix, independently of the cell library's simulation timescale.
    """
    commands = ["# Generated phase captures; run with -lca -ucli -ucli2Proc.",
        "config endofsim noexit", "power -gate_level all mda sv",
        "power $env(MOSAIC_SAIF_SCOPE)", "power -disable"]
    cursor = 0
    for item in intervals:
        window = item["window"]
        gap = window["start_time_ns"] - cursor
        if gap:
            commands.append(f"run {gap:.12g}ns")
        commands += ["power -reset", "power -enable",
            f"run {window['end_time_ns'] - window['start_time_ns']:.12g}ns",
            "power -disable", "power -report [file join $env(MOSAIC_THESIS_CAPTURE_DIR) "
            f"{item['filename']}] $env(MOSAIC_SAIF_TIME_UNIT) $env(MOSAIC_SAIF_SCOPE)"]
        cursor = window["end_time_ns"]
    commands += ["run", "quit"]
    Path(path).write_text("\n".join(commands) + "\n")


def gate_run(args, row, inputs, job, directory, *, script=None, intervals=None):
    directory.mkdir(parents=True, exist_ok=True)
    save(directory / "jobs.json", [job])
    variables = dict(NETLIST_FILE=inputs["netlist"], CELL_MODELS=" ".join(map(str, args.cell_models)),
        SDF_FILE=inputs.get("sdf", ""), SDF_SCOPE="cluster", SDF_CORNER="max",
        GATE_SIM_BUILD=directory, GATE_RESULTS_FILE=directory / "results.xml")
    if script:
        variables.update(SAIF_SCRIPT=script, SAIF_SCOPE="cluster",
                         GATE_SAIF_FILE=directory / intervals[0]["filename"])
    gate_args = copy(args)
    gate_args.compile_args += " -lca"
    stage = "VCS SAIF replay" if script else "VCS phase markers"
    result, log, xml, coverage = run_simulation(gate_args, ROOT,
        Path(__file__).parent / "validation", "cluster", "test_thesis", "ThesisTest", directory,
        "", target="gate-saif" if script else "gate-sim", make_variables=variables,
        process_runner=progress(args, stage),
        environment=dict(THESIS_SEED=str(campaign()["seed"]), THESIS_BUNDLE=row["artifacts"]["bundle"],
            THESIS_OUTPUT=str(directory), THESIS_JOBS=str(directory / "jobs.json"),
            THESIS_PROGRESS="1", THESIS_PROGRESS_CONTEXT=stage, PYTHONUNBUFFERED="1",
            MOSAIC_THESIS_CAPTURE_DIR=str(directory)))
    if result.returncode:
        raise RuntimeError(f"Gate PyUVM failed (exit {result.returncode}); see {log}")
    passed_test(xml, "ThesisTest", "test_thesis")
    if json.loads(coverage.read_text())["status"] != "PASS":
        raise ValueError(f"Gate coverage failed: {coverage}")
    raw = directory / "case_00/functional.json"
    gate = json.loads(raw.read_text())
    if gate["status"] != "PASS" or digest(gate["job"]) != row["scenario_id"]:
        raise ValueError("Gate job failed or differs from the functional RTL scenario")
    print(f"Validated {stage}: {gate['metrics']['verified_outputs']} outputs | "
          f"kernel_cycles={gate['metrics']['kernel_cycles']} | {raw}", flush=True)
    return gate, dict(gate_functional=raw, gate_trace=raw.with_name("trace.json"),
                     gate_xml=xml, gate_coverage=coverage, gate_log=log)


def timing_result(directory, period_ns):
    """Require measured setup/hold closure and the same clock as simulation."""
    directory = Path(directory)
    checks = (directory / "check_timing.rpt").read_text()
    if re.search(r"\bWarning\s*:", checks, re.I):
        raise ValueError(f"PrimeTime check_timing has warnings; review {directory / 'check_timing.rpt'}")
    raw = json.loads((directory / "timing_raw.json").read_text())
    text = (directory / "units.rpt").read_text()
    match = re.search(r"Time\s+Unit\s*[:=]?\s*([\d.eE+-]+)\s*(ns|ps|us|fs|s)\b", text, re.I)
    if not match:
        raise ValueError("PrimeTime report_units has no recognized time unit")
    scale = float(match[1]) * dict(s=1e9, us=1e3, ns=1, ps=1e-3, fs=1e-6)[match[2].lower()]
    finite(scale, "library time scale", positive=True)
    actual = finite(raw["clock_period"], "timing clock", positive=True) * scale
    if not math.isclose(actual, period_ns, rel_tol=1e-8):
        raise ValueError(f"SDC clock {actual} ns differs from gate clock {period_ns} ns")
    setup = finite(raw["setup_slack"], "setup slack") * scale
    hold = finite(raw["hold_slack"], "hold slack") * scale
    return dict(status="PASS", worst_slack_ns=min(setup, hold),
                setup_slack_ns=setup, hold_slack_ns=hold, clock_period_ns=actual)


def artifacts(paths):
    return {name: dict(path=str(readable(path)), sha256=file_digest(path))
            for name, path in paths.items()}


def measure(args, row, job, inputs, point, directory):
    baseline, _ = gate_run(args, row, inputs, job, directory / "markers")
    intervals = captures(baseline)
    print(f"Gate markers found: {len(intervals)} configuration/kernel segments; "
          "starting SAIF replay", flush=True)
    script = directory / "capture.tcl"
    capture_script(intervals, script)
    gate, common = gate_run(args, row, inputs, job, directory / "capture",
                            script=script, intervals=intervals)
    if gate != baseline:
        raise ValueError("Gate replay differs from the marker run; phase activity cannot be attached")
    print("Gate replay matches markers; starting PrimeTime segment analysis", flush=True)
    common.update(inputs, site_config=args.config, capture_script=script)
    save(directory / "verification.json", provenance())
    common["verification"] = directory / "verification.json"
    if (directory / "tools.json").exists():
        common["tools"] = directory / "tools.json"
    for name in ("tech_setup", "dc_setup", "power_tech_setup", "power_tool_setup",
                 "synth_block_constraints"):
        if getattr(args, name, ""):
            common[name] = getattr(args, name)
    for name, path in (("synth_script", "flows/synth/run.tcl"),
                       ("power_script", "flows/power/run.tcl"),
                       ("summary_script", "flows/power/summarize.py"),
                       ("process_runner", "src/val/lib/mosaic_uvm/process.py"),
                       ("simulation_runner", "src/val/lib/mosaic_uvm/regression.py")):
        common[name] = ROOT / path
    for path in (ROOT / "flows/synth").iterdir():
        if path.name in ("hierarchical.py", "hierarchical.tcl", "block_constraints.tcl"):
            common[path.name] = path
    for index, model in enumerate(args.cell_models):
        common[f"cell_model_{index}"] = model
    proofs = {}
    for phase in ("configuration", "kernel"):
        proofs[phase] = {key: row[key] for key in ("build_id", "input_sha256", "scenario_id")}
        proofs[phase].update(schema="mosaic-thesis-gate-evidence-v2", phase=phase,
                             operating_point=point, artifacts=artifacts(common), segments=[])
    for segment_number, item in enumerate(intervals, 1):
        saif = readable(directory / "capture" / item["filename"])
        build = directory / "analysis" / item["filename"].removesuffix(".saif")
        build.mkdir(parents=True)
        window = item["window"]
        print(f"PrimeTime segment {segment_number}/{len(intervals)}: {item['phase']} "
              f"#{item['index']} | {window['start_time_ns']:g}–{window['end_time_ns']:g} ns | "
              f"SAIF={saif}", flush=True)
        make(args, "power-report", dict(COCOTB_TOPLEVEL="cluster", NETLIST_FILE=inputs["netlist"],
            POWER_SDC_FILE=inputs["sdc"], SDF_FILE=inputs.get("sdf", ""),
            SPEF_FILE=inputs.get("spef", ""), POWER_BUILD=build, POWER_SAIF_FILE=saif,
            POWER_SAIF_STRIP_PATH="cluster", POWER_TECH_SETUP_TCL=args.power_tech_setup,
            POWER_TOOL_SETUP_TCL=args.power_tool_setup, POWER_SHELL=args.power_shell,
            POWER_ARGS=args.power_args, COCOTB_TEST_MODULES="test_thesis",
            COCOTB_TEST_FILTER=r"^test_thesis\.ThesisTest$"), build / "make.log",
            environment=dict(MOSAIC_POWER_TIMING_EVIDENCE="1"))
        timing = timing_result(build / "reports", point["clock_period_ns"])
        print(f"Segment reports collected | setup_slack={timing['setup_slack_ns']:g} ns | "
              f"hold_slack={timing['hold_slack_ns']:g} ns | {build / 'summary.json'}", flush=True)
        paths = dict(saif=saif, power_summary=build / "summary.json")
        paths.update({name: build / "reports" / filename for name, filename in (
            ("timing_report", "timing_raw.json"), ("timing_units", "units.rpt"),
            ("timing_setup", "timing_setup.rpt"), ("timing_hold", "timing_hold.rpt"),
            ("timing_checks", "check_timing.rpt"), ("activity_report", "activity.rpt"),
            ("unannotated_report", "activity_unannotated.rpt"), ("power_report", "power.rpt"))})
        proofs[item["phase"]]["segments"].append(dict(index=item["index"], window=item["window"],
                                                     timing=timing, artifacts=artifacts(paths)))
    for phase, proof in proofs.items():
        proof["timing"] = min((s["timing"] for s in proof["segments"]),
                              key=lambda timing: timing["worst_slack_ns"])
        save(directory / f"{phase}-evidence.json", proof)
    return {phase: directory / f"{phase}-evidence.json" for phase in proofs}


def invalidate(row):
    """A failed new attempt cannot leave old energy labeled as current."""
    row["status"]["energy"] = "BLOCKED"
    row["operating_point"] = None
    row.pop("power_evidence", None)
    for name in ("energy_kernel_j", "energy_per_output_j", "energy_config_j", "annotation_pct",
                 "average_power_w", "power_analysis"):
        row["metrics"][name] = None
    for name in ("power_kernel_evidence", "power_configuration_evidence"):
        row["artifacts"].pop(name, None)
        row.get("artifact_sha256", {}).pop(name, None)


def synthesis_profile(args, config, row):
    """Prevent energy comparisons across different mapping strategies/options."""
    if row["build_id"] in config.get("netlists", {}):
        return dict(mode="external_handoff")
    mode = getattr(args, "synth_mode", "top-down")
    constraints = getattr(args, "synth_block_constraints", "") if mode == "bottom-up" else ""
    return dict(mode=mode, compile_args=args.synth_compile_args, dc_args=args.dc_args,
                cpus=args.synth_cpus,
                block_constraints_sha256=file_digest(constraints) if constraints else None)


def run(args):
    finite(getattr(args, "progress_interval", 30), "progress interval", positive=True)
    started = time.monotonic()
    output = args.output.resolve()
    extracted = collect(output)
    selected = [r for r in extracted if r.get("scope") != "common_activity"
                and r["rtl_status"] == "PASS" and all(
        not getattr(args, flag) or r[field] in getattr(args, flag)
        for flag, field in (("experiment", "experiment"), ("variant", "variant"), ("case", "case_id")))]
    if not selected:
        raise ValueError("No passing recorded scenarios match; run make thesis-run first")
    print(f"Power campaign: {len(selected)} passing scenarios, "
          f"{len({r['build_id'] for r in selected})} distinct designs | "
          f"heartbeat={getattr(args, 'progress_interval', 30):g} s", flush=True)
    failures, designs = 0, {}
    origin = provenance()
    try:
        configuration, configuration_error = settings(args), None
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        configuration, configuration_error = None, error
    for case_number, extracted_row in enumerate(selected, 1):
        case_started = time.monotonic()
        path = output / extracted_row["report_path"]
        row = json.loads(path.read_text())
        invalidate(row)
        label = f"{row['experiment']}/{row['variant']}/{row['case_id']}/{row['scenario_id'][:8]}"
        args.progress_context = f"case {case_number}/{len(selected)} {label}"
        print(f"[CASE] {args.progress_context} | build={row['build_id'][:12]}", flush=True)
        try:
            if configuration_error:
                raise configuration_error
            config, point, versions = configuration
            verify_bundle(row["artifacts"]["bundle"])
            parent = output / "power" / row["experiment"] / row["scenario_id"] / row["variant"]
            parent.mkdir(parents=True, exist_ok=True)
            directory = Path(tempfile.mkdtemp(prefix="attempt-", dir=parent))
            save(directory / "tools.json", versions)
            row["power_attempt"] = str(directory)
            print(f"Attempt artifacts: {directory}", flush=True)
            save(path, row)
            watched = artifacts({f"model_{i}": p for i, p in enumerate(args.cell_models)} |
                {name: getattr(args, name) for name in ("tech_setup", "dc_setup", "power_tech_setup",
                    "power_tool_setup", "config", "synth_block_constraints", "synth_constraints")
                    if getattr(args, name, "")})
            if row["build_id"] not in designs:
                try:
                    designs[row["build_id"]] = design_inputs(args, config, row, directory / "synth")
                except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
                    designs[row["build_id"]] = error
            inputs = designs[row["build_id"]]
            if isinstance(inputs, Exception):
                print(f"Synthesis unavailable for build {row['build_id'][:12]}; "
                      "dependent cases retain the original failure", flush=True)
                raise inputs
            print(f"Mapped design ready: {inputs['netlist']}", flush=True)
            watched.update(artifacts(inputs))
            job = json.loads(Path(row["artifacts"]["functional"]).read_text())["job"]
            print(f"Measuring {label}: gate markers, replay, phase power", flush=True)
            measured_point = point | dict(synthesis_profile=synthesis_profile(args, config, row))
            proofs = measure(args, row, job, inputs, measured_point, directory)
            print(f"Validating source hashes, timing and phase evidence: {label}", flush=True)
            for name, record in watched.items():
                if file_digest(record["path"]) != record["sha256"]:
                    raise ValueError(f"Power input changed during analysis: {name}")
            if provenance() != origin:
                raise ValueError("Verification sources changed during power analysis")
            # Validate both records before publishing either phase to this row.
            from attach_power import evaluate
            for phase, evidence in proofs.items():
                evaluate(row, evidence, phase=phase)
            for phase, evidence in proofs.items():
                row = attach(path, evidence, phase=phase)
            print(f"PASS {label}: {row['metrics']['energy_kernel_j']:.6g} J "
                  f"({row['metrics']['power_analysis']}) | "
                  f"elapsed={duration(time.monotonic() - case_started)}", flush=True)
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
            invalidate(row)
            row["reason"] = str(error)
            failures += 1
            save(path, row)
            print(f"BLOCKED {label} | elapsed={duration(time.monotonic() - case_started)}: "
                  f"{error}", file=sys.stderr, flush=True)
    collect(output)
    print(f"Power campaign finished: {len(selected) - failures}/{len(selected)} measured, "
          f"{failures} blocked | elapsed={duration(time.monotonic() - started)}\n"
          f"Reports: {output / 'thesis-summary.md'}", flush=True)
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/thesis")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--sim", choices=("vcs",), default="vcs")
    parser.add_argument("--sim-bin-dir", type=Path)
    parser.add_argument("--make", default="make")
    for flag in ("compile-args", "sim-args", "cell-models", "tech-setup", "dc-setup",
                 "power-tech-setup", "power-tool-setup", "dc-args", "power-args",
                 "synth-constraints", "synth-compile-args", "synth-block-constraints"):
        parser.add_argument("--" + flag, default="")
    parser.add_argument("--dc-shell", default="dc_shell")
    parser.add_argument("--power-shell", default="pt_shell")
    parser.add_argument("--tool-timeout", type=float, default=120,
                        help="Maximum seconds per tool version query (default: 120)")
    parser.add_argument("--progress-interval", type=float, default=30,
                        help="Seconds between tool heartbeats (default: 30)")
    parser.add_argument("--quiet-tools", action="store_true",
                        help="Keep native tool output in logs; still print stages and heartbeats")
    parser.add_argument("--synth-cpus", type=int, default=4)
    parser.add_argument("--synth-mode", choices=("top-down", "bottom-up"), default="top-down")
    parser.add_argument("--synth-cache", type=Path, default=ROOT / "build/cache/thesis-synth",
                        help="Persistent synthesis index; --no-synth-cache disables it")
    parser.add_argument("--no-synth-cache", action="store_const", const=None, dest="synth_cache")
    parser.add_argument("--synth-cache-inputs", default="",
                        help="Additional site synthesis inputs, quoted as a shell file list")
    parser.add_argument("--force-synth", action="store_true",
                        help="Compile a new handoff even if a compatible cache entry exists")
    for flag in ("experiment", "variant", "case"):
        parser.add_argument("--" + flag, action="append")
    args = parser.parse_args()
    try:
        return run(args)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f"Thesis power: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
