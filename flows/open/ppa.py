#!/usr/bin/env python3
"""Open-source synthesis and PPA characterization for MOSAIC designs.

The flow runs entirely on open tools:

1. ``yosys-slang`` (through YoWASP) elaborates the SystemVerilog to RTLIL.
2. Native Yosys synthesizes the elaborated design flat and maps it to the
   ASAP7 standard cells with ``dfflibmap`` and ``abc``.
3. OpenROAD/OpenSTA reports timing, vectorless power and area on the mapped
   netlist. An optional placement step adds wire parasitics estimated from a
   global placement.

Each run writes ``metrics.json`` with area, cell and flop counts, setup and
hold slack, the estimated maximum frequency, the power breakdown, runtimes and
peak memory per stage. ``summary`` gathers several runs into CSV and Markdown.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import fnmatch
import json
import os
import re
import resource
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

FLOW_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = FLOW_DIR.parents[1]

# ASAP7 cells that ORFS also excludes: fractional-drive variants, scan flops
# and integrated clock gates. Clock gates stay as the RTL describes them.
ASAP7_DONT_USE = ("*x1p*_ASAP7*", "*xp*_ASAP7*", "SDF*", "ICG*")

# A constant function declared inside a generate block cannot initialize a
# localparam (IEEE 1800-2017 13.4.3). Design Compiler accepts it; slang does not.
GENERATE_FUNCTION_ERROR = "cannot call a function declared inside a generate block in a constant expression"
SEQUENTIAL_CELL = re.compile(r"^(DFF|DHL|DLL|ICG|SDF)", re.IGNORECASE)


class FlowError(RuntimeError):
    """A stage failed; the message names the stage and its log."""


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def parse_parameters(values: list[str]) -> dict[str, str]:
    """Accept NAME=VALUE items, each optionally comma-separated like SYNTH_PARAMETERS."""
    parameters: dict[str, str] = {}
    for value in values:
        for item in value.split(","):
            item = item.strip()
            if not item:
                continue
            if "=" not in item:
                raise FlowError(f"Parameter override {item!r} must be NAME=VALUE.")
            name, setting = item.split("=", 1)
            if not re.fullmatch(r"[A-Za-z_]\w*", name.strip()):
                raise FlowError(f"Invalid parameter name {name!r}.")
            parameters[name.strip()] = setting.strip()
    return parameters


def read_sources(paths: list[str], sources_file: str | None) -> list[Path]:
    sources = [Path(path) for path in paths]
    if sources_file:
        text = Path(sources_file).read_text()
        sources.extend(Path(token) for token in shlex.split(text, comments=True))
    resolved = []
    for source in sources:
        source = source if source.is_absolute() else PROJECT_ROOT / source
        if not source.is_file():
            raise FlowError(f"RTL source not found: {source}")
        resolved.append(source.resolve())
    if not resolved:
        raise FlowError("No RTL sources were given.")
    return resolved


def run_stage(name: str, command: list[str], log: Path, cwd: Path,
              memory_limit_gb: float | None, timeout_s: float | None) -> dict:
    """Run one tool, keeping its output in ``log``; return runtime and peak RSS."""

    def limit_memory() -> None:
        if memory_limit_gb:
            limit = int(memory_limit_gb * 1024 ** 3)
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))

    start = time.monotonic()
    with log.open("w") as handle:
        process = subprocess.Popen(command, cwd=cwd, stdout=handle, stderr=subprocess.STDOUT,
                                   preexec_fn=limit_memory)
        try:
            deadline = None if timeout_s is None else start + timeout_s
            while True:
                pid, status, usage = os.wait4(process.pid, os.WNOHANG)
                if pid:
                    break
                if deadline is not None and time.monotonic() > deadline:
                    process.kill()
                    pid, status, usage = os.wait4(process.pid, 0)
                    raise FlowError(f"{name} exceeded {timeout_s:.0f} s; see {log}")
                time.sleep(0.5)
        finally:
            process.returncode = 0  # reaped by os.wait4
    seconds = time.monotonic() - start
    code = os.waitstatus_to_exitcode(status)
    result = {"seconds": round(seconds, 1), "peak_rss_mb": round(usage.ru_maxrss / 1024, 1),
              "exit_code": code}
    if code != 0:
        result["error"] = f"{name} failed with exit code {code}; see {log}"
    return result


def liberty_units(liberty: Path) -> tuple[float, float]:
    """Return (time unit in ns, capacitance unit in pF) from a liberty header."""
    text = liberty.read_text(errors="replace")[:20000]
    time_match = re.search(r'time_unit\s*:\s*"1(ps|ns)"', text)
    cap_match = re.search(r"capacitive_load_unit\s*\(\s*1\s*,\s*(ff|pf)\s*\)", text, re.IGNORECASE)
    time_ns = 0.001 if time_match and time_match.group(1) == "ps" else 1.0
    cap_pf = 0.001 if cap_match and cap_match.group(1).lower() == "ff" else 1.0
    return time_ns, cap_pf


class Pdk:
    """The library views written by fetch_asap7.sh."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        manifest = self.root / "manifest.txt"
        if not manifest.is_file():
            raise FlowError(f"PDK views missing: {manifest}. Run `make open-pdk` first.")
        self.manifest = dict(line.split("=", 1) for line in manifest.read_text().splitlines()
                             if "=" in line and not line.startswith(" "))
        self.libs = sorted((self.root / "lib").glob("*.lib"))
        self.seq_lib = next(lib for lib in self.libs if "_SEQ_" in lib.name)
        self.tech_lef = self.root / "lef" / "tech.lef"
        self.cell_lef = self.root / "lef" / "cells.lef"
        self.suffix = self.manifest.get("cell_suffix", "_ASAP7_75t_R")
        self.time_unit_ns, self.cap_unit_pf = liberty_units(self.seq_lib)

    def cell(self, base: str) -> str:
        return f"{base}x1{self.suffix}" if not base.endswith(self.suffix) else base

    def identity(self) -> dict:
        return {key: self.manifest[key] for key in ("repo", "commit", "vt", "corner") if key in self.manifest}


# --------------------------------------------------------------------------
# Stage 1: elaboration with yosys-slang
# --------------------------------------------------------------------------

def slang_command(tools: dict, top: str, sources: list[Path], includes: list[Path],
                  defines: list[str], parameters: dict[str, str], output: Path, log: Path,
                  unroll_limit: int = 1_000_000) -> list[str]:
    options = ["-j", "1", "--top", top, "--ignore-assertions", "--compat", "vcs",
               "--allow-use-before-declare", "--no-proc", f"--unroll-limit={unroll_limit}"]
    options += [f"-I{path}" for path in includes]
    options += [f"-D{define}" for define in defines]
    options += [f"-G{name}={value}" for name, value in parameters.items()]
    script = ("read_slang " + " ".join(shlex.quote(str(item)) for item in options + [str(s) for s in sources])
              + f"; write_rtlil {shlex.quote(str(output))}")
    return [tools["yowasp"], "-q", "-l", str(log), "-p", script]


def generate_function_sites(log_text: str) -> list[tuple[str, int]]:
    sites = []
    for match in re.finditer(r"^(\S+?):(\d+): ERROR: (.*)$", log_text, re.MULTILINE):
        if GENERATE_FUNCTION_ERROR in match.group(3):
            sites.append((match.group(1), int(match.group(2))))
    return sites


def neutralize_line(line: str) -> tuple[str, str]:
    """Replace ``localparam logic [31:0] X = f();`` by a zero constant."""
    pattern = re.compile(r"^(\s*localparam\s+logic\s*\[\s*31\s*:\s*0\s*\]\s*(\w+)\s*=\s*)(\w+)\s*\(\s*\)\s*;")
    match = pattern.match(line)
    if not match:
        raise FlowError(f"Cannot neutralize unsupported constant-function call: {line.strip()}")
    new = f"{match.group(1)}32'h0; // open flow: {match.group(3)}() is in a generate block\n"
    return new, match.group(2)


def elaborate(args, tools: dict, build: Path, sources: list[Path], parameters: dict[str, str]) -> tuple[dict, list]:
    """Elaborate to RTLIL. Constant calls slang rejects are replaced in staged copies."""
    staged_dir = build / "rtl"
    output = build / "elab.il"
    log = build / "elab.log"
    rewrites: list[dict] = []
    current = list(sources)
    for attempt in range(4):
        command = slang_command(tools, args.top, current, [Path(p).resolve() for p in args.include],
                                args.define, parameters, output, log, args.unroll_limit)
        # The WASM runtime reserves a large address space, so no memory limit here.
        result = run_stage("elaboration", command, log, PROJECT_ROOT, None, args.timeout)
        if result["exit_code"] == 0:
            result["attempts"] = attempt + 1
            return result, rewrites
        sites = list(dict.fromkeys(generate_function_sites(log.read_text(errors="replace"))))
        if not sites or not args.allow_generate_function_rewrite:
            raise FlowError(result["error"])
        for name, line_number in sites:
            # YoWASP prints absolute paths without their leading slash.
            candidates = [Path(name), Path("/" + name), PROJECT_ROOT / name]
            path = next((c for c in candidates if c.is_absolute() and c.is_file()), candidates[-1]).resolve()
            index = next((i for i, (source, staged_source) in enumerate(zip(sources, current))
                          if path in (source, staged_source)), None)
            if index is None:
                raise FlowError(f"slang reported {path}, which is not in the source list.")
            original = sources[index]
            staged = staged_dir / original.relative_to(PROJECT_ROOT)
            if path != staged:
                staged.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(original, staged)
                current[index] = staged
            lines = staged.read_text().splitlines(keepends=True)
            if "open flow:" in lines[line_number - 1]:
                continue
            lines[line_number - 1], constant = neutralize_line(lines[line_number - 1])
            staged.write_text("".join(lines))
            rewrites.append({"file": str(original.relative_to(PROJECT_ROOT)), "line": line_number,
                             "constant": constant, "value": "32'h0"})
    raise FlowError(f"Elaboration still fails after constant rewrites; see {log}")


# --------------------------------------------------------------------------
# Stage 2: synthesis and technology mapping with native Yosys
# --------------------------------------------------------------------------

def write_latch_map(pdk: Pdk, path: Path) -> None:
    path.write_text(
        "module \\$_DLATCH_P_ (input E, input D, output Q);\n"
        f"    DHLx1{pdk.suffix} _TECHMAP_REPLACE_ (.D(D), .CLK(E), .Q(Q));\n"
        "endmodule\n"
        "module \\$_DLATCH_N_ (input E, input D, output Q);\n"
        f"    DLLx1{pdk.suffix} _TECHMAP_REPLACE_ (.D(D), .CLK(E), .Q(Q));\n"
        "endmodule\n")


def synthesis_script(args, pdk: Pdk, build: Path) -> str:
    libs = " ".join(f"-liberty {lib}" for lib in pdk.libs)
    dont_use = " ".join(f"-dont_use {pattern}" for pattern in ASAP7_DONT_USE)
    delay = args.period / pdk.time_unit_ns
    constr = build / "abc.constr"
    # Drive and load seen by abc match the SDC budget (BUFx2 driver, output load).
    constr.write_text(f"set_driving_cell BUFx2{pdk.suffix}\nset_load {args.output_load / pdk.cap_unit_pf:g}\n")
    write_latch_map(pdk, build / "latch_map.v")
    # abc runs once, after technology mapping. The generic abc pass inside
    # `synth` splits the design per clock-enable domain, which takes hours on
    # designs with thousands of enables (the SFT lookup tables).
    synth = f"synth -top {args.top} -flatten -noabc" + (" -noshare" if args.no_share else "")
    # Optional clock gating: each set of enable flops sharing clock and enable
    # gets an ASAP7 ICG (latch-based, SE tied low) instead of a feedback mux.
    clock_gating = (f"clockgate -pos ICGx1{pdk.suffix} ENA:CLK:GCLK -tie_lo SE "
                    f"-min_net_size {args.clock_gating}\n") if getattr(args, "clock_gating", 0) else ""
    abc_script = "-script +strash;dretime;map,{D} " if getattr(args, "abc_fast", False) else ""
    return f"""
read_rtlil {build / 'elab.il'}
hierarchy -check -top {args.top}
{synth}
opt_clean -purge
tee -q -o {build / 'generic_stat.json'} stat -json
{clock_gating}techmap -map {build / 'latch_map.v'}
techmap
opt -fast
dfflibmap -liberty {pdk.seq_lib} {dont_use}
opt
abc {abc_script}-D {delay:g} -constr {constr} {libs} {dont_use}
opt_clean
setundef -zero
splitnets
hilomap -singleton -hicell TIEHIx1{pdk.suffix} H -locell TIELOx1{pdk.suffix} L
insbuf -buf BUFx2{pdk.suffix} A Y
opt_clean -purge
tee -q -o {build / 'check.txt'} check
tee -q -o {build / 'mapped_stat.json'} stat -json {libs}
tee -q -o {build / 'mapped_stat.txt'} stat {libs}
write_verilog -noattr -noexpr -nohex -nodec {build / 'netlist.v'}
"""


def synthesize(args, tools: dict, pdk: Pdk, build: Path) -> dict:
    script = build / "synth.ys"
    script.write_text(synthesis_script(args, pdk, build))
    log = build / "synth.log"
    result = run_stage("synthesis", [tools["yosys"], "-q", "-l", str(log), "-s", str(script)],
                       log, build, args.memory_limit_gb, args.timeout)
    if result["exit_code"] != 0:
        raise FlowError(result["error"])
    return result


def design_stat(path: Path) -> dict:
    data = json.loads(path.read_text())
    design = data.get("design") or next(iter(data.get("modules", {}).values()))
    return design


def synthesis_metrics(build: Path) -> dict:
    generic = design_stat(build / "generic_stat.json")
    mapped = design_stat(build / "mapped_stat.json")
    by_type = mapped.get("num_cells_by_type", {})
    sequential = {cell: count for cell, count in by_type.items() if SEQUENTIAL_CELL.match(cell)}
    flops = sum(count for cell, count in sequential.items() if cell.upper().startswith("DFF"))
    latches = sum(count for cell, count in sequential.items() if cell.upper().startswith(("DHL", "DLL")))
    check_text = (build / "check.txt").read_text(errors="replace") if (build / "check.txt").exists() else ""
    loops = len(re.findall(r"found logic loop", check_text))
    return {
        "generic_cells": generic.get("num_cells"),
        "cells": mapped.get("num_cells"),
        "area_um2": round(float(mapped.get("area", 0.0)), 3),
        "flops": flops,
        "latches": latches,
        "sequential_cells": sum(sequential.values()),
        "logic_loop_warnings": loops,
        "top_cell_types": dict(sorted(by_type.items(), key=lambda item: -item[1])[:12]),
    }


# --------------------------------------------------------------------------
# Stage 3: timing, power and area with OpenROAD / OpenSTA
# --------------------------------------------------------------------------

def characterize(args, tools: dict, pdk: Pdk, build: Path, placed: bool) -> dict:
    reports = build / ("reports_placed" if placed else "reports")
    reports.mkdir(exist_ok=True)
    env = os.environ.copy()
    env.update({
        "MOSAIC_OPEN_TOP": args.top,
        "MOSAIC_OPEN_NETLIST": str(build / "netlist.v"),
        "MOSAIC_OPEN_LIBS": " ".join(str(lib) for lib in pdk.libs),
        "MOSAIC_OPEN_TECH_LEF": str(pdk.tech_lef),
        "MOSAIC_OPEN_CELL_LEF": str(pdk.cell_lef),
        "MOSAIC_OPEN_SET_RC": str(pdk.root / "setRC.tcl"),
        "MOSAIC_OPEN_TRACKS": str(pdk.root / "make_tracks.tcl"),
        "MOSAIC_OPEN_SDC": str(Path(args.sdc).resolve()),
        "MOSAIC_OPEN_REPORTS": str(reports),
        "MOSAIC_OPEN_PLACE": "1" if placed else "0",
        "MOSAIC_OPEN_UTILIZATION": str(args.utilization),
        "MOSAIC_OPEN_DENSITY": str(args.place_density),
        "MOSAIC_OPEN_CTS": "1" if getattr(args, "cts", False) and placed else "0",
        "MOSAIC_OPEN_ACTIVITY": str(args.activity),
        "MOSAIC_OPEN_VCD": str(Path(args.vcd).resolve()) if args.vcd else "",
        "MOSAIC_OPEN_VCD_SCOPE": args.vcd_scope or "",
        "CLOCK_PORT": args.clock_port,
        "CLOCK_PERIOD": str(args.period),
        "OUTPUT_LOAD": str(args.output_load),
        "DRIVING_CELL": f"BUFx2{pdk.suffix}",
    })
    log = reports / "openroad.log"
    command = [tools["openroad"], "-no_init", "-exit", str(FLOW_DIR / "characterize.tcl")]
    start = time.monotonic()
    with log.open("w") as handle:
        process = subprocess.Popen(command, cwd=build, env=env, stdout=handle, stderr=subprocess.STDOUT)
        _, status, usage = os.wait4(process.pid, 0)
        process.returncode = 0
    code = os.waitstatus_to_exitcode(status)
    runtime = {"seconds": round(time.monotonic() - start, 1), "peak_rss_mb": round(usage.ru_maxrss / 1024, 1),
               "exit_code": code}
    if code != 0:
        raise FlowError(f"OpenROAD characterization failed with exit code {code}; see {log}")
    metrics = parse_characterization(reports, args.period,
        args.vcd_period if getattr(args, 'vcd', None) else None)
    metrics["runtime"] = runtime
    return metrics


def _number(pattern: str, text: str) -> float | None:
    match = re.search(pattern, text, re.MULTILINE)
    try:
        return float(match.group(1)) if match else None
    except ValueError:
        return None


def parse_power(text: str) -> dict:
    groups = {}
    for match in re.finditer(r"^(Sequential|Combinational|Clock|Macro|Pad|Total)\s+"
                             r"([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)", text, re.MULTILINE):
        groups[match.group(1).lower()] = {
            "internal_w": float(match.group(2)), "switching_w": float(match.group(3)),
            "leakage_w": float(match.group(4)), "total_w": float(match.group(5))}
    return groups


def parse_path(text: str) -> dict:
    """Summarize the path with the smallest slack in a report_checks listing."""
    worst = None
    for block in re.split(r"(?m)^(?=Startpoint: )", text):
        slack = re.search(r"^\s*([-\d.]+)\s+slack \(", block, re.MULTILINE)
        if not slack:
            continue
        value = float(slack.group(1))
        if worst is None or value < worst[0]:
            worst = (value, block)
    if worst is None:
        return {}
    block = worst[1]
    start = re.search(r"^Startpoint: (\S+)", block, re.MULTILINE)
    end = re.search(r"^Endpoint: (\S+)", block, re.MULTILINE)
    group = re.search(r"^Path Group: (\S+)", block, re.MULTILINE)
    arrival = _number(r"^\s*([-\d.]+)\s+data arrival time", block)
    stages = len(re.findall(r"^\s+\d*\s*[-\d.]+\s+[-\d.]+\s+[-\d.]+\s+[\^v] \S+/\S+ \(\S+\)", block, re.MULTILINE))
    return {"startpoint": start.group(1) if start else None, "endpoint": end.group(1) if end else None,
            "path_group": group.group(1) if group else None, "slack_ns": worst[0],
            "data_arrival_ns": arrival, "logic_stages": stages or None}


def parse_characterization(reports: Path, period: float, activity_period: float | None = None) -> dict:
    summary = (reports / "summary.txt").read_text()
    setup = _number(r"^setup_ws\s+(\S+)", summary)
    hold = _number(r"^hold_ws\s+(\S+)", summary)
    metrics = {
        "setup_wns_ns": setup if setup is None else min(setup, 0.0),
        "setup_worst_slack_ns": setup,
        "setup_tns_ns": _number(r"^setup_tns\s+(\S+)", summary),
        "hold_worst_slack_ns": hold,
        "hold_tns_ns": _number(r"^hold_tns\s+(\S+)", summary),
        "path_class_slack_ns": {name: _number(rf"^{name}_ws\s+(\S+)", summary)
                                for name in ("reg2reg", "in2reg", "reg2out", "in2out")},
        "design_area_um2": _number(r"^design_area\s+(\S+)", summary),
        "utilization": _number(r"^utilization\s+(\S+)", summary),
        "max_slew_violations": _number(r"^max_slew_violations\s+(\S+)", summary),
        "max_cap_violations": _number(r"^max_cap_violations\s+(\S+)", summary),
        "power_activity": (re.search(r"^activity\s+(.+)$", summary, re.MULTILINE) or [None, None])[1],
    }
    if setup is not None and period - setup > 0:
        metrics["fmax_mhz"] = round(1000.0 / (period - setup), 1)
    metrics["critical_path"] = parse_path((reports / "setup_paths.rpt").read_text(errors="replace"))
    metrics["power"] = parse_power((reports / "power.rpt").read_text(errors="replace"))
    total = metrics["power"].get("total", {}).get("total_w")
    if total is not None:
        metrics["energy_per_cycle_pj"] = round(total * (activity_period or period) * 1e3, 4)
    return metrics


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------

def tool_paths(root: Path) -> dict:
    tools = {
        "yowasp": os.environ.get("YOWASP_YOSYS") or str(root / "yowasp" / "bin" / "yowasp-yosys"),
        "yosys": os.environ.get("YOSYS") or str(root / "yosys" / "bin" / "yosys"),
        "openroad": os.environ.get("OPENROAD") or str(root / "openroad" / "bin" / "openroad"),
    }
    for name, path in tools.items():
        if not (shutil.which(path) or Path(path).is_file()):
            raise FlowError(f"{name} not found at {path}. Run `make open-tools` or set its variable.")
    return tools


def tool_versions(tools: dict) -> dict:
    versions = {}
    for name, flag in (("yowasp", "-V"), ("yosys", "-V"), ("openroad", "-version")):
        try:
            out = subprocess.run([tools[name], flag], capture_output=True, text=True, timeout=120).stdout
            versions[name] = out.strip().splitlines()[-1][:120] if out.strip() else "unknown"
        except (OSError, subprocess.TimeoutExpired):
            versions[name] = "unknown"
    return versions


def command_run(args) -> int:
    build = Path(args.build).resolve()
    stages = {stage.strip() for stage in args.stages.split(",") if stage.strip()}
    unknown = stages - {"synth", "sta", "place"}
    if unknown:
        raise FlowError(f"Unknown stages: {', '.join(sorted(unknown))}")
    tools = tool_paths(Path(args.tools).resolve())
    pdk = Pdk(Path(args.pdk))
    parameters = parse_parameters(args.parameter)
    metrics_path = build / "metrics.json"
    metrics = json.loads(metrics_path.read_text()) if metrics_path.exists() and "synth" not in stages else {}
    if "synth" in stages:
        sources = read_sources(args.source, args.sources_file)
        if build.exists():
            shutil.rmtree(build)
        build.mkdir(parents=True)
        metrics = {
            "top": args.top,
            "parameters": parameters,
            "clock_period_ns": args.period,
            "clock_port": args.clock_port,
            "pdk": {"name": "asap7", **pdk.identity()},
            "started": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "tools": tool_versions(tools),
            "runtime": {},
            "status": "running",
        }
        try:
            metrics["git"] = subprocess.run(["git", "-C", str(PROJECT_ROOT), "rev-parse", "HEAD"],
                                            capture_output=True, text=True).stdout.strip()
        except OSError:
            pass
        (build / "sources.f").write_text("".join(f"{s}\n" for s in sources))
        metrics_path.write_text(json.dumps(metrics, indent=2))
        try:
            elab, rewrites = elaborate(args, tools, build, sources, parameters)
            metrics["runtime"]["elaboration"] = elab
            metrics["source_rewrites"] = rewrites
            metrics["runtime"]["synthesis"] = synthesize(args, tools, pdk, build)
            metrics["synthesis"] = synthesis_metrics(build)
        except FlowError as error:
            metrics["status"] = "failed"
            metrics["error"] = str(error)
            metrics_path.write_text(json.dumps(metrics, indent=2))
            raise
    if not (build / "netlist.v").exists():
        raise FlowError(f"No netlist in {build}; run the synth stage first.")
    for placed, stage in ((False, "sta"), (True, "place")):
        if stage in stages:
            key = "placed" if placed else "netlist"
            try:
                metrics.setdefault("characterization", {})[key] = characterize(args, tools, pdk, build, placed)
            except FlowError as error:
                metrics.setdefault("characterization", {})[key] = {"error": str(error)}
                metrics["status"] = "failed"
                metrics_path.write_text(json.dumps(metrics, indent=2))
                raise
    metrics["status"] = "ok"
    metrics["finished"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    metrics_path.write_text(json.dumps(metrics, indent=2))
    print(format_row(metrics))
    return 0


SUMMARY_COLUMNS = (
    ("case", "Case"), ("top", "Design"), ("status", "Status"), ("cells", "Cells"), ("flops", "Flops"),
    ("area_um2", "Area (um2)"), ("setup_worst_slack_ns", "Setup slack (ns)"),
    ("fmax_mhz", "Fmax (MHz)"), ("reg2reg_slack_ns", "Reg-reg slack (ns)"),
    ("hold_worst_slack_ns", "Hold slack (ns)"),
    ("total_mw", "Power (mW)"), ("leakage_uw", "Leakage (uW)"),
    ("energy_per_cycle_pj", "Energy/cycle (pJ)"),
    ("placed_setup_worst_slack_ns", "Placed slack (ns)"), ("placed_fmax_mhz", "Placed Fmax (MHz)"),
    ("placed_total_mw", "Placed power (mW)"),
    ("synth_minutes", "Synth (min)"), ("synth_peak_gb", "Synth peak (GB)"),
)


def flatten(metrics: dict) -> dict:
    synthesis = metrics.get("synthesis", {})
    runtime = metrics.get("runtime", {})
    row = {"top": metrics.get("top"), "status": metrics.get("status"),
           "parameters": ",".join(f"{k}={v}" for k, v in metrics.get("parameters", {}).items()),
           "cells": synthesis.get("cells"), "flops": synthesis.get("flops"),
           "latches": synthesis.get("latches"), "area_um2": synthesis.get("area_um2"),
           "clock_period_ns": metrics.get("clock_period_ns")}
    elab = runtime.get("elaboration", {})
    synth = runtime.get("synthesis", {})
    if synth:
        row["synth_minutes"] = round((elab.get("seconds", 0) + synth.get("seconds", 0)) / 60, 1)
        row["synth_peak_gb"] = round(max(elab.get("peak_rss_mb", 0), synth.get("peak_rss_mb", 0)) / 1024, 2)
    for key, prefix in (("netlist", ""), ("placed", "placed_")):
        char = metrics.get("characterization", {}).get(key)
        if not char or "error" in char:
            continue
        row[prefix + "setup_worst_slack_ns"] = char.get("setup_worst_slack_ns")
        row[prefix + "fmax_mhz"] = char.get("fmax_mhz")
        if not prefix:
            row["hold_worst_slack_ns"] = char.get("hold_worst_slack_ns")
            row["setup_tns_ns"] = char.get("setup_tns_ns")
            for name, value in (char.get("path_class_slack_ns") or {}).items():
                row[f"{name}_slack_ns"] = value
            row["energy_per_cycle_pj"] = char.get("energy_per_cycle_pj")
            row["critical_endpoint"] = char.get("critical_path", {}).get("endpoint")
        total = char.get("power", {}).get("total", {})
        if total:
            row[prefix + "total_mw"] = round(total["total_w"] * 1e3, 4)
            if not prefix:
                row["leakage_uw"] = round(total["leakage_w"] * 1e6, 3)
                row["internal_mw"] = round(total["internal_w"] * 1e3, 4)
                row["switching_mw"] = round(total["switching_w"] * 1e3, 4)
    if metrics.get("error"):
        row["error"] = metrics["error"]
    return row


def format_row(metrics: dict) -> str:
    row = flatten(metrics)
    return " ".join(f"{key}={row[key]}" for key, _ in SUMMARY_COLUMNS if row.get(key) is not None)


def command_summary(args) -> int:
    rows = []
    for root in args.builds:
        for path in sorted(Path(root).glob("**/metrics.json")):
            row = {"case": path.parent.name}
            row.update(flatten(json.loads(path.read_text())))
            rows.append(row)
    if not rows:
        raise FlowError("No metrics.json files found.")
    fields = []
    for row in rows:
        fields.extend(key for key in row if key not in fields)
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "summary.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    lines = ["| " + " | ".join(title for _, title in SUMMARY_COLUMNS) + " |",
             "|" + "|".join("---" if i < 2 else "---:" for i in range(len(SUMMARY_COLUMNS))) + "|"]
    for row in rows:
        lines.append("| " + " | ".join("" if row.get(key) is None else str(row[key])
                                        for key, _ in SUMMARY_COLUMNS) + " |")
    (output / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


def campaign_jobs(args) -> list[dict]:
    """Cases to run: a plain top list, or the tile cases of a DC campaign plan."""
    if args.plan:
        plan = json.loads(Path(args.plan).read_text())
        jobs, skipped = [], 0
        for case in plan["cases"]:
            if case.get("scope") != "tile":
                skipped += 1
                continue
            jobs.append({"name": case["id"], "top": case["top"],
                         "parameters": ",".join(f"{k}={v}" for k, v in case["parameters"].items())})
        if skipped:
            print(f"[campaign] skipping {skipped} non-tile cases of {args.plan}")
    else:
        jobs = [{"name": top, "top": top, "parameters": ""} for top in args.tops.split(",") if top]
    if args.pattern:
        patterns = args.pattern.split(",")
        jobs = [job for job in jobs if any(fnmatch.fnmatch(job["name"], p) for p in patterns)]
    return jobs


def command_campaign(args) -> int:
    """Run `make open-ppa` for several cases, a few at a time, then summarize."""
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    pending = campaign_jobs(args)
    running: dict[str, subprocess.Popen] = {}
    failed = []
    while pending or running:
        while pending and len(running) < args.jobs:
            job = pending.pop(0)
            name = job["name"]
            build = output / name
            if not args.force and (build / "metrics.json").exists() and \
                    json.loads((build / "metrics.json").read_text()).get("status") == "ok":
                print(f"[campaign] {name}: already done")
                continue
            command = [args.make, "--no-print-directory", "-C", str(PROJECT_ROOT), "open-ppa",
                       f"COCOTB_TOPLEVEL={job['top']}", f"OPEN_BUILD={build}", f"OPEN_STAGES={args.stages}",
                       f"SYNTH_PARAMETERS={job['parameters']}"]
            if args.open_args:
                command.append(f"OPEN_ARGS={args.open_args}")
            print(f"[campaign] {name}: start", flush=True)
            log = (output / f"{name}.log").open("w")
            running[name] = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        for name, process in list(running.items()):
            if process.poll() is not None:
                del running[name]
                if process.returncode:
                    failed.append(name)
                status = "ok" if process.returncode == 0 else f"failed ({process.returncode})"
                print(f"[campaign] {name}: {status}", flush=True)
        time.sleep(2)
    command_summary(argparse.Namespace(builds=[str(output)], output=str(output)))
    return 1 if failed else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="synthesize one design and characterize it")
    run.add_argument("--top", required=True)
    run.add_argument("--source", action="append", default=[])
    run.add_argument("--sources-file")
    run.add_argument("--include", action="append", default=[])
    run.add_argument("--define", action="append", default=[])
    run.add_argument("--parameter", action="append", default=[],
                     help="NAME=VALUE, comma-separated lists accepted (as SYNTH_PARAMETERS)")
    run.add_argument("--build", required=True)
    run.add_argument("--pdk", required=True, help="directory written by fetch_asap7.sh")
    run.add_argument("--tools", default=str(PROJECT_ROOT / "build" / "open" / "tools"))
    run.add_argument("--stages", default="synth,sta", help="comma list of synth, sta, place")
    run.add_argument("--period", type=float, default=4.0, help="clock period in ns")
    run.add_argument("--clock-port", default="i_clk")
    run.add_argument("--output-load", type=float, default=0.004, help="output load in pF")
    run.add_argument("--sdc", default=str(FLOW_DIR / "timing.sdc"))
    run.add_argument("--activity", type=float, default=0.1,
                     help="vectorless toggle activity of the inputs and registers")
    run.add_argument("--vcd", help="optional gate-level VCD for activity-based power")
    run.add_argument("--vcd-period", type=float,
                     help="clock period of the VCD testbench in ns; energy/cycle uses it instead of the SDC period")
    run.add_argument("--vcd-scope", help="instance path of the top in the VCD")
    run.add_argument("--utilization", type=float, default=50.0, help="placement core utilization in percent")
    run.add_argument("--place-density", type=float, default=0.6)
    run.add_argument("--cts", action="store_true",
                     help="run clock tree synthesis in the placed stage (propagated clock, clock-tree power)")
    run.add_argument("--no-share", action="store_true", help="skip Yosys resource sharing (faster on MST)")
    run.add_argument("--clock-gating", type=int, default=0, metavar="N",
                     help="insert ICG clock gating for enable groups of at least N flops (0 = off)")
    run.add_argument("--abc-fast", action="store_true", help="use abc -fast (shorter script, for the SFT)")
    run.add_argument("--unroll-limit", type=int, default=1_000_000,
                     help="slang loop unroll limit (its default of 4000 is too low for the SFT)")
    run.add_argument("--memory-limit-gb", type=float, default=None)
    run.add_argument("--timeout", type=float, default=None, help="per-stage limit in seconds")
    run.add_argument("--no-generate-function-rewrite", dest="allow_generate_function_rewrite",
                     action="store_false",
                     help="fail instead of zeroing constants slang cannot evaluate")
    run.set_defaults(handler=command_run)

    summary = sub.add_parser("summary", help="collect metrics.json files into CSV and Markdown")
    summary.add_argument("builds", nargs="+")
    summary.add_argument("--output", required=True)
    summary.set_defaults(handler=command_summary)

    campaign = sub.add_parser("campaign", help="run several tops through make open-ppa")
    campaign.add_argument("--tops", default="bct,sft,cpt,vct,mst")
    campaign.add_argument("--plan", help="plan.json from flows/synth/campaign.py; runs its tile cases")
    campaign.add_argument("--pattern", help="comma list of shell patterns on case names")
    campaign.add_argument("--open-args", default="", help="OPEN_ARGS passed to every case")
    campaign.add_argument("--output", default=str(PROJECT_ROOT / "build" / "open" / "campaign"))
    campaign.add_argument("--stages", default="synth,sta")
    campaign.add_argument("--jobs", type=int, default=1)
    campaign.add_argument("--force", action="store_true")
    campaign.add_argument("--make", default=os.environ.get("MAKE", "make"))
    campaign.set_defaults(handler=command_campaign)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except FlowError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
