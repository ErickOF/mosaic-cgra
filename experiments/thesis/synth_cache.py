"""Persist completed DC handoffs using hardware, flow and technology identities.

Workload, scenario and verification identities deliberately do not enter the
key. Every lookup resolves site libraries again and verifies file contents;
neither build_id alone nor a successful Make timestamp proves compatibility.
Cache metadata contains dependency paths/hashes, never private Tcl contents or
environment values. A per-key lock serializes concurrent synthesis requests.
"""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SCHEMA = "mosaic-thesis-synthesis-cache-v1"


def fingerprint(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def content_key(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def snapshot(paths):
    result = {}
    for path in paths:
        path = Path(path).resolve()
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Synthesis dependency missing or empty: {path}")
        result[str(path)] = fingerprint(path)
    return result


def check_snapshot(hashes):
    return all(Path(p).is_file() and fingerprint(p) == value for p, value in hashes.items())


def identity(variables, bundle, version, dependencies):
    """Hash ordered RTL contents without tying reuse to an export directory."""
    bundle = Path(bundle).resolve()
    sources = (bundle / "sources.f").read_text().splitlines()
    rtl = [[name, fingerprint(bundle / name)] for name in sources]
    # Include headers, including ones not explicitly listed in sources.f.
    headers = [[str(p.relative_to(bundle)), fingerprint(p)] for p in sorted(
        (bundle / "rtl").rglob("*")) if p.suffix in (".vh", ".svh")]
    options = {k: str(v) for k, v in variables.items()
               if k not in ("SYNTH_BUILD", "VERILOG_SOURCES", "VERILOG_INCLUDE_DIRS")}
    options["include_directories"] = [str(Path(p).relative_to(bundle))
                                       for p in variables.get("VERILOG_INCLUDE_DIRS", "").split()]
    # Watch local constraint/setup companions too. Files read by arbitrary site
    # commands outside these trees must be declared with SYNTH_CACHE_INPUTS.
    companions = []
    for name in ("TECH_SETUP_TCL", "DC_SETUP_TCL", "SYNTH_CONSTRAINTS", "SYNTH_BLOCK_CONSTRAINTS"):
        if variables.get(name):
            parent = Path(variables[name]).resolve().parent
            companions += [p for p in parent.rglob("*") if p.suffix in (".tcl", ".sdc")]
    flow = [ROOT / "src/constraints/timing.sdc",
            *sorted((ROOT / "flows/synth").glob("*.py")),
            *sorted((ROOT / "flows/synth").glob("*.tcl")),
            *sorted((ROOT / "flows/lint").glob("presto_unknown*.py")),
            Path(__file__), HERE / "synth_dependencies.tcl"]
    # Setup scripts may consume environment variables. Hash them without
    # storing secrets. Explicitly unrelated test/power controls cannot force
    # another DC compile; actual synthesis options remain in options above.
    unrelated = ("THESIS_", "COCOTB_", "POWER_", "MOSAIC_SAIF_")
    excluded = {"PWD", "OLDPWD", "SHLVL", "_", "MAKEFLAGS", "MFLAGS", "MAKELEVEL",
                "CELL_MODELS", "CELL_MODEL", "PYTHONPATH", "SIM", "SIM_ARGS", "COMPILE_ARGS",
                "VCS_HOME", "VCS_BIN_DIR", "ICARUS_BIN_DIR", "SYNTH_BUILD", "VERILOG_SOURCES",
                "VERILOG_INCLUDE_DIRS"}
    # Updating unrelated app/report Make targets cannot invalidate a mapped
    # design. These markers delimit the actual synthesis recipe and exports.
    makefile = (ROOT / "Makefile").read_text()
    recipe = makefile.split("# Technology scripts stay on the licensed server.", 1)[1].split(
        "# Recovery deliberately bypasses", 1)[0]
    environment = {k: v for k, v in os.environ.items()
                   if k not in excluded and k not in variables and not k.startswith(unrelated)}
    return dict(schema=SCHEMA, rtl=rtl, headers=headers, options=options,
        dc=dict(executable=version.get("executable"),
                version=version.get("version_id") or version.get("version")),
        dependencies=snapshot([*dependencies, *companions]), flow=snapshot(flow),
        make_recipe_sha256=hashlib.sha256(recipe.encode()).hexdigest(),
        environment_sha256=content_key(environment))


@contextmanager
def locked(root, key):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with (root / f"{key}.lock").open("a") as stream:
        announced = False
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not announced:
                    print(f"Waiting for synthesis cache lock {key[:12]}", flush=True)
                    announced = True
                time.sleep(1)
        try:
            yield root / f"{key}.json"
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def lookup(path, request):
    """A damaged, partial or incompatible handoff is always a miss."""
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text())
        if record["request"] != request or record["status"] != "COMPLETE":
            return None
        if not {"netlist", "sdf", "sdc"} <= record["outputs"].keys():
            return None
        if not check_snapshot(record["output_sha256"]):
            print(f"Synthesis cache outputs changed: {path}", flush=True)
            return None
        outputs = {name: Path(value) for name, value in record["outputs"].items()}
        if any(str(p.resolve()) not in record["output_sha256"] for p in outputs.values()):
            return None
        return outputs
    except (OSError, ValueError, KeyError, TypeError):
        return None


def publish(path, request, outputs):
    """Publish only after DC succeeds and all watched inputs remain unchanged."""
    if not check_snapshot(request["dependencies"]) or not check_snapshot(request["flow"]):
        raise ValueError("Synthesis dependencies changed while DC was running; cache not published")
    record = dict(schema=SCHEMA, status="COMPLETE", request=request,
        outputs={name: str(p.resolve()) for name, p in outputs.items()},
        output_sha256=snapshot(outputs.values()))
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(record, indent=2) + "\n")
    temporary.replace(path)
