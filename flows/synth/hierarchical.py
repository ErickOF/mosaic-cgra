#!/usr/bin/env python3
"""Run DC partition mapping sequentially in independent processes.

DC, rather than a Python RTL parser, discovers the elaborated references and
their parameter specializations. Only mapped DDCs are loaded for integration.
The enclosing Make process owns the process group, including every DC child,
so interruption by the thesis runner also terminates an active partition.
"""

import argparse
import codecs
from collections import deque
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent


def save(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def readable(path):
    path = Path(path).resolve()
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Missing or empty synthesis artifact: {path}")
    return path


def fingerprint(path):
    with readable(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tcl_value(value):
    """Encode Tcl data, including nested lists, without command substitution."""
    if isinstance(value, list):
        return "[list " + " ".join(tcl_value(item) for item in value) + "]"
    text = str(value)
    for source, replacement in (("\\", "\\\\"), ('"', '\\"'), ("$", "\\$"),
                                ("[", "\\["), ("]", "\\]"), ("\n", "\\n"),
                                ("\r", "\\r"), ("\t", "\\t")):
        text = text.replace(source, replacement)
    return '"' + text + '"'


def error_excerpt(log):
    """Retain the root error even when a long native crash trace follows it."""
    diagnostics = deque(maxlen=4)
    with log.open(errors="replace") as stream:
        for line in stream:
            if re.match(r"^(?:Error|Fatal)(?:\s*:|-\[)|^Bottom-up synthesis failed:", line):
                diagnostics.append(line.strip()[:1000])
    return "\n".join(diagnostics)


def run_stage(command, directory, values, label):
    """Tee bytes immediately; keep children in the enclosing Make process group.

    The outer thesis runner supplies quiet-process heartbeats. This inner
    runner records the actual DC PID and retains a separate log per partition.
    It deliberately does not create another session that could survive an
    interruption of the enclosing Make invocation.
    """
    directory.mkdir(parents=True, exist_ok=True)
    job = directory / "job.tcl"
    job.write_text("# Generated Tcl data; not an RTL or technology replacement.\n" +
                   "".join(f"set {name} {tcl_value(value)}\n" for name, value in values.items()))
    log = directory / "dc.log"
    record = dict(stage=label, state="STARTING", command=command, cwd=str(directory),
                  job=str(job), log=str(log), started_at=datetime.now(timezone.utc).isoformat())
    status = directory / "status.json"
    save(status, record)
    started = time.monotonic()
    process = None
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    try:
        with log.open("wb", buffering=0) as stream:
            process = subprocess.Popen(command, cwd=directory,
                env=os.environ | dict(MOSAIC_SYNTH_JOB=str(job)), stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            record.update(state="RUNNING", pid=process.pid)
            save(status, record)
            print(f"[DC START] {label} | pid={process.pid} | log={log}", flush=True)
            with process.stdout:
                while chunk := os.read(process.stdout.fileno(), 65536):
                    stream.write(chunk)
                    sys.stdout.write(decoder.decode(chunk))
                    sys.stdout.flush()
            sys.stdout.write(decoder.decode(b"", final=True))
            process.wait()
        record.update(state="EXITED", returncode=process.returncode)
    except BaseException as error:
        if process is not None:
            process.kill()
            process.wait()
        record.update(state="FAILED", error=str(error),
                      returncode=process.returncode if process else None)
        raise
    finally:
        record.update(elapsed_s=time.monotonic() - started,
                      finished_at=datetime.now(timezone.utc).isoformat())
        save(status, record)
    print(f"[DC EXIT] {label} | exit={process.returncode} | "
          f"elapsed={record['elapsed_s']:.1f}s | log={log}", flush=True)
    if process.returncode:
        raise RuntimeError(f"{label} failed (exit {process.returncode}); see {log}\n" +
                           error_excerpt(log))


def validate_plan(plan, directory, sources):
    """Reject stale, duplicate or incomplete planner output before mapping."""
    if plan.get("schema") != "mosaic-dc-partitions-v1" or not plan.get("top"):
        raise ValueError("Invalid DC partition plan")
    if [str(Path(path).resolve()) for path in plan.get("sources", [])] != list(map(str, sources)):
        raise ValueError("DC analyzed a different source list than the synthesis request")
    if Path(plan["top_ddc"]).resolve() != directory / "top.ddc":
        raise ValueError("DC plan has an unexpected top DDC path")
    readable(plan["top_ddc"])
    identifiers, references, instances = set(), set(), set()
    for part in plan["partitions"]:
        ident, reference = part["id"], part["reference"]
        if (not re.fullmatch(r"p\d{4,}", ident) or ident in identifiers or
                not reference or reference in references or reference == plan["top"]):
            raise ValueError("Duplicate or invalid partition reference")
        if not part["instances"] or any(name in instances for name in part["instances"]):
            raise ValueError("Duplicate or missing partition instances")
        if len(set(part["instances"])) != len(part["instances"]):
            raise ValueError("Duplicate partition instances")
        if Path(part["input_ddc"]).resolve() != directory / f"{ident}.ddc":
            raise ValueError("DC plan has an unexpected partition DDC path")
        readable(part["input_ddc"])
        identifiers.add(ident)
        references.add(reference)
        instances.update(part["instances"])


def run(args):
    build = Path(os.environ["MOSAIC_SYNTH_BUILD"]).resolve()
    work = build / "hierarchical"
    # Each invocation gets fresh generic/mapped DDCs. Never resume a partition
    # by its name alone: RTL, technology and synthesis options may have changed.
    work.mkdir(parents=True, exist_ok=True)
    if any(work.iterdir()):
        raise ValueError(f"Hierarchical workspace is not empty: {work}; use a fresh SYNTH_BUILD")
    executable = shutil.which(args.dc_shell)
    if not executable:
        raise ValueError(f"Design Compiler missing: {args.dc_shell}")
    # Workers change directory, so use an absolute path without dereferencing
    # symlinks. Vendor launchers may dispatch by their invocation name/path;
    # calling the shared dispatcher directly can reject dc_shell's arguments.
    command = [str(Path(executable).absolute()), *shlex.split(args.dc_args),
               "-f", str(HERE / "hierarchical.tcl")]
    sources = [readable(path) for path in args.rtl]
    if not sources:
        raise ValueError("No synthesis RTL sources")
    watched = sources + [HERE / name for name in (
        "hierarchical.py", "hierarchical.tcl", "block_constraints.tcl")]
    for key in ("MOSAIC_SYNTH_TECH_SETUP", "MOSAIC_SYNTH_DC_SETUP",
                "MOSAIC_SYNTH_CONSTRAINTS", "MOSAIC_SYNTH_BLOCK_CONSTRAINTS"):
        if os.environ.get(key):
            watched.append(readable(os.environ[key]))
    hashes = {str(path): fingerprint(path) for path in watched}
    request = dict(schema="mosaic-dc-bottom-up-request-v1", command=command,
        environment={k: v for k, v in os.environ.items() if k.startswith("MOSAIC_SYNTH_")},
        input_sha256=hashes)
    save(work / "request.json", request)
    plan_dir = work / "plan"
    run_stage(command, plan_dir, dict(JOB_STAGE="plan", JOB_BUILD=str(plan_dir)), "partition plan")
    plan = json.loads(readable(plan_dir / "plan.json").read_text())
    validate_plan(plan, plan_dir, sources)
    mapped, mapped_hashes = [], {}
    count = len(plan["partitions"])
    print(f"Bottom-up plan: {count} distinct elaborated references for "
          f"{sum(len(p['instances']) for p in plan['partitions'])} instances", flush=True)
    for number, part in enumerate(plan["partitions"], 1):
        directory = work / part["id"]
        label = f"block {number}/{count} {part['id']} {part['reference']}"
        run_stage(command, directory, dict(JOB_STAGE="block", JOB_BUILD=str(directory),
            BLOCK_ID=part["id"], BLOCK_REFERENCE=part["reference"],
            BLOCK_INSTANCES=part["instances"], BLOCK_PORTS=part["ports"],
            BLOCK_CLOCK_PORTS=part["clock_ports"], INPUT_DDC=part["input_ddc"]), label)
        path = readable(directory / "db/mapped.ddc")
        mapped.append(str(path))
        mapped_hashes[str(path)] = fingerprint(path)
    # Integration never reads the generic subdesign DDCs. An absent mapped
    # partition fails before launching a process that could elaborate it again.
    instance_pairs = [(name, p["reference"]) for p in plan["partitions"] for name in p["instances"]]
    run_stage(command, work / "assemble", dict(JOB_STAGE="assemble", JOB_BUILD=str(build),
        INPUT_DDC=plan["top_ddc"], ASSEMBLY_TOP=plan["top"], MAPPED_DDCS=mapped,
        INSTANCE_NAMES=[pair[0] for pair in instance_pairs],
        INSTANCE_REFERENCES=[pair[1] for pair in instance_pairs]), "top integration")
    for path, expected in (hashes | mapped_hashes).items():
        if fingerprint(path) != expected:
            raise ValueError(f"Synthesis input changed during compilation: {path}")
    top = os.environ["MOSAIC_SYNTH_TOP"]
    outputs = [build / "netlist" / f"{top}{suffix}" for suffix in ("_syn.v", ".sdc", ".sdf")]
    outputs.append(build / "db" / f"{top}.ddc")
    save(work / "synthesis.json", dict(schema="mosaic-dc-bottom-up-v1", status="PASS",
        request=request, plan=plan, mapped_sha256=mapped_hashes,
        output_sha256={str(path): fingerprint(path) for path in outputs}))
    print(f"Bottom-up synthesis handoff: {work / 'synthesis.json'}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dc-shell", default="dc_shell")
    parser.add_argument("--dc-args", default="")
    parser.add_argument("--rtl", action="append", default=[])
    args = parser.parse_args()
    try:
        run(args)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        # Do not publish a partial top-level handoff, even when DC wrote some
        # output files before failing a later check or an input hash changed.
        if os.environ.get("MOSAIC_SYNTH_BUILD") and os.environ.get("MOSAIC_SYNTH_TOP"):
            build = Path(os.environ["MOSAIC_SYNTH_BUILD"])
            top = os.environ["MOSAIC_SYNTH_TOP"]
            for path in [build / "netlist" / f"{top}{s}" for s in ("_syn.v", ".sdc", ".sdf")] + [
                    build / "db" / f"{top}.ddc", build / "hierarchical/synthesis.json"]:
                path.unlink(missing_ok=True)
        parser.exit(2, f"Bottom-up synthesis: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
