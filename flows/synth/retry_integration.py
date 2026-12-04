#!/usr/bin/env python3
"""Retry only DC top integration using a finished bottom-up partition plan.

The original build, mapping settings and private setup paths remain in place.
Each retry writes to a new directory; it never cleans or overwrites the source
attempt. Older failed attempts have no completion-time DDC hashes, so their
successful stage records establish eligibility and recovery records a new hash
baseline. Native link, instance and unmapped-cell checks still apply.
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile

import hierarchical as dc


def read_json(path):
    return json.loads(dc.readable(path).read_text())


def check_hashes(hashes):
    for path, expected in hashes.items():
        if dc.fingerprint(path) != expected:
            raise ValueError(f"Synthesis input changed; cannot reuse partitions: {path}")


def check_stage(directory, command, values, label):
    """Require a successful native stage for the exact saved job and command."""
    record = read_json(directory / "status.json")
    if (record.get("state") != "EXITED" or type(record.get("returncode")) is not int or
            record["returncode"] != 0 or not record.get("finished_at")):
        raise ValueError(f"Stage did not finish successfully: {directory}")
    if (record["command"] != command or record["stage"] != label or
            Path(record["cwd"]).resolve() != directory or
            Path(record["job"]).resolve() != directory / "job.tcl" or
            Path(record["log"]).resolve() != directory / "dc.log"):
        raise ValueError(f"Stage does not match the saved synthesis request: {directory}")
    expected = "# Generated Tcl data; not an RTL or technology replacement.\n" + "".join(
        f"set {name} {dc.tcl_value(value)}\n" for name, value in values.items())
    if dc.readable(directory / "job.tcl").read_text() != expected:
        raise ValueError(f"Stage job changed; cannot reuse partitions: {directory}")
    return [directory / name for name in ("status.json", "job.tcl")]


def checkpoint(build):
    """Validate saved inputs and every mapped partition before starting DC."""
    work = build / "hierarchical"
    request = read_json(work / "request.json")
    if request.get("schema") != "mosaic-dc-bottom-up-request-v1":
        raise ValueError("Unsupported bottom-up synthesis request")
    environment = request["environment"]
    if (not all(key.startswith("MOSAIC_SYNTH_") and isinstance(value, str)
                for key, value in environment.items()) or
            Path(environment["MOSAIC_SYNTH_BUILD"]).resolve() != build):
        raise ValueError("Recovery must use the original synthesis build directory")
    top = environment["MOSAIC_SYNTH_TOP"]
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9$]*", top):
        raise ValueError("Invalid saved top module name")
    command = request["command"]
    if (not isinstance(command, list) or len(command) < 3 or
            not all(isinstance(value, str) for value in command) or
            command[-2:] != ["-f", str(dc.HERE / "hierarchical.tcl")] or
            not Path(command[0]).is_absolute() or not os.access(command[0], os.X_OK)):
        raise ValueError("The original DC launcher and flow must still be available")
    hashes = request["input_sha256"]
    if not hashes or not all(str(dc.HERE / name) in hashes for name in (
            "hierarchical.py", "hierarchical.tcl", "block_constraints.tcl")):
        raise ValueError("Missing original synthesis input fingerprints")
    plan_dir = work / "plan"
    plan = read_json(plan_dir / "plan.json")
    sources = [dc.readable(path) for path in plan["sources"]]
    if not sources or any(str(path) not in hashes for path in sources):
        raise ValueError("Missing original RTL fingerprints")
    for name in ("TECH_SETUP", "DC_SETUP", "CONSTRAINTS", "BLOCK_CONSTRAINTS"):
        if environment.get(f"MOSAIC_SYNTH_{name}"):
            path = dc.readable(environment[f"MOSAIC_SYNTH_{name}"])
            if str(path) not in hashes:
                raise ValueError(f"Missing original setup fingerprint: {path}")
    check_hashes(hashes)
    dc.validate_plan(plan, plan_dir, sources)
    if plan["top"] != top:
        raise ValueError("Partition plan top differs from the synthesis request")
    watched = [Path(__file__).resolve(), work / "request.json", plan_dir / "plan.json",
               Path(plan["top_ddc"])]
    watched += check_stage(plan_dir, command, dict(JOB_STAGE="plan", JOB_BUILD=str(plan_dir)),
                           "partition plan")
    mapped = []
    count = len(plan["partitions"])
    for number, part in enumerate(plan["partitions"], 1):
        directory = work / part["id"]
        watched += check_stage(directory, command, dict(JOB_STAGE="block", JOB_BUILD=str(directory),
            BLOCK_ID=part["id"], BLOCK_REFERENCE=part["reference"],
            BLOCK_INSTANCES=part["instances"], BLOCK_PORTS=part["ports"],
            BLOCK_CLOCK_PORTS=part["clock_ports"], INPUT_DDC=part["input_ddc"]),
            f"block {number}/{count} {part['id']} {part['reference']}")
        path = dc.readable(directory / "db/mapped.ddc")
        mapped.append(str(path))
        watched += [Path(part["input_ddc"]), path]
    assembly = work / "assemble/status.json"
    if assembly.exists():
        record = read_json(assembly)
        if record.get("state") not in ("EXITED", "FAILED") or not record.get("finished_at"):
            raise ValueError("Original integration has not stopped; do not retry a running build")
        watched.append(assembly)
    completed = work / "synthesis.json"
    if completed.exists():
        record = read_json(completed)
        if record.get("status") != "PASS" or record.get("request") != request:
            raise ValueError("Completed synthesis manifest does not match the saved request")
        if set(record["mapped_sha256"]) != set(mapped):
            raise ValueError("Completed synthesis manifest has a different partition set")
        check_hashes(record["mapped_sha256"])
        watched.append(completed)
    # Older requests did not fingerprint the default top SDC. Include its
    # present contents in the recovery baseline without claiming historical proof.
    if not environment.get("MOSAIC_SYNTH_CONSTRAINTS"):
        watched.append(dc.HERE.parents[1] / "src/constraints/timing.sdc")
    baseline = hashes | {str(path): dc.fingerprint(path) for path in watched}
    return request, plan, mapped, baseline, completed.exists()


def run(args):
    build = args.build.resolve()
    request, plan, mapped, baseline, completed = checkpoint(build)
    print(f"Validated {len(mapped)} mapped partitions: {build}", flush=True)
    if not completed:
        print("No completed synthesis manifest: DDC hashes are established at recovery time.",
              flush=True)
    if args.check_only:
        print("Checkpoint check complete; no DC process started and no files changed.", flush=True)
        return
    root = build / "hierarchical/integration-retries"
    root.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="attempt-", dir=root))
    record_path = output / "recovery.json"
    record = dict(schema="mosaic-dc-integration-retry-v1", status="RUNNING",
        source_build=str(build), output_build=str(output),
        started_at=datetime.now(timezone.utc).isoformat(),
        original_completion_hashes=completed, input_sha256=baseline)
    dc.save(record_path, record)
    print(f"Integration retry artifacts: {output}", flush=True)
    # Inherited Make defaults must not replace the original mapping contract.
    # Keep the common setup directory even though JOB_BUILD selects new outputs.
    for key in list(os.environ):
        if key.startswith("MOSAIC_SYNTH_"):
            del os.environ[key]
    os.environ.update(request["environment"])
    pairs = [(name, part["reference"]) for part in plan["partitions"] for name in part["instances"]]
    top = request["environment"]["MOSAIC_SYNTH_TOP"]
    outputs = [output / "netlist" / f"{top}{suffix}" for suffix in ("_syn.v", ".sdc", ".sdf")]
    outputs.append(output / "db" / f"{top}.ddc")
    manifest = output / "hierarchical/synthesis.json"
    try:
        dc.run_stage(request["command"], output / "assemble", dict(JOB_STAGE="assemble",
            JOB_BUILD=str(output), INPUT_DDC=plan["top_ddc"], ASSEMBLY_TOP=plan["top"],
            MAPPED_DDCS=mapped, INSTANCE_NAMES=[p[0] for p in pairs],
            INSTANCE_REFERENCES=[p[1] for p in pairs]), "top integration retry")
        check_hashes(baseline)
        output_hashes = {str(path): dc.fingerprint(path) for path in outputs}
        manifest.parent.mkdir()
        dc.save(manifest, dict(schema="mosaic-dc-bottom-up-v1", status="PASS", request=request,
            plan=plan, mapped_sha256={path: baseline[path] for path in mapped},
            output_sha256=output_hashes, recovery=str(record_path)))
        record.update(status="PASS", synthesis_manifest=str(manifest), output_sha256=output_hashes)
        print(f"Integration handoff: {manifest}", flush=True)
        print(f"Synthesized netlist: {outputs[0]}", flush=True)
    except BaseException as error:
        for path in [*outputs, manifest]:
            path.unlink(missing_ok=True)
        record.update(status="FAIL", error=str(error))
        raise
    finally:
        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        dc.save(record_path, record)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path,
                        help="Original SYNTH_BUILD with completed hierarchical partitions")
    parser.add_argument("--check-only", action="store_true",
                        help="Validate the checkpoint without launching DC or writing files")
    try:
        run(parser.parse_args())
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        parser.exit(2, f"Integration retry: {error}\n")


if __name__ == "__main__":
    main()
