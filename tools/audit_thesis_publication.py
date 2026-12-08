"""Audit a portable thesis export without original server paths or EDA tools."""

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/thesis"))
from cases import digest, reference
from integrated import validate_evidence
from packets import validate
from publication import phase_time
from selection import rank_compositions


def read(path):
    return json.loads(path.read_text())


def audit(directory, require_complete=False):
    manifest = read(directory / "manifest.json")
    for name, expected in manifest["files"].items():
        path = (directory / name).resolve()
        if not path.is_relative_to(directory.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Publication artifact mismatch: {name}")
    inventory = defaultdict(dict)
    with (directory / "artifacts.csv").open() as stream:
        for entry in csv.DictReader(stream):
            if entry["status"] != "COPIED":
                raise ValueError(f"Missing/changed exported evidence: {entry['source']}")
            if entry["snapshot"] not in manifest["files"]:
                raise ValueError("Evidence is absent from the publication manifest")
            inventory[entry["report_path"]][entry["kind"]] = directory / entry["snapshot"]
    records = read(directory / "records.json")["records"]
    counts = Counter()
    negatives = 0
    utilization = []
    for row in records:
        counts[row["experiment"], row["rtl_status"]] += 1
        if row["rtl_status"] != "PASS":
            continue
        files = inventory[row["report_path"]]
        source, raw = read(files["source_summary"]), read(files["functional"])
        if raw["status"] != "PASS" or digest(raw["job"]) != source["scenario_id"]:
            raise ValueError("Functional identity/status mismatch")
        cases = ET.parse(files["xml"]).findall(".//testcase")
        if len(cases) != 1 or any(cases[0].find(k) is not None for k in ("failure", "error", "skipped")):
            raise ValueError("Simulator suite did not pass")
        if row.get("scope") == "common_activity":
            from activity import validate as validate_activity
            validate_activity(raw)
            continue
        case = raw["job"]["case"]
        if digest({k:v for k,v in case.items() if k != "input_sha256"}) != case["input_sha256"]:
            raise ValueError("Input checksum differs from its numeric contract")
        if case["input_sha256"] != source["input_sha256"] or source["build_id"] != read(files["bundle/generation.json"])["build_id"]:
            raise ValueError("Summary input/hardware identity mismatch")
        expected = reference(case["workload"], case["x"], case["y"],
                             coefficient=case["coefficient"], coefficients=case["coefficients"])
        if raw["expected"] != expected or raw["observed"] != expected:
            raise ValueError("Independent integer reference mismatch")
        if any(values != expected for values in raw["verified_repetitions"]):
            raise ValueError("A repeated execution differs from the reference")
        if raw["memory_sha256"]["actual"] != raw["memory_sha256"]["expected"]:
            raise ValueError("SRAM guard image mismatch")
        hardware, trace = read(files["bundle/manifest.json"]), read(files["trace"])
        validate(hardware, raw, trace)
        validate_evidence(hardware, raw, trace)
        compute = [t for t in hardware["tile_parameter_table"] if t["module"] in ("bct","vct")]
        retired = [e for e in trace if e["kind"] == "transfer" and e["direction"] == "output"
                   and e["tile"] in {t["id"] for t in compute}]
        active = slots = 0
        for tile in (t for t in compute if t["module"] == "vct"):
            p = tile["parameters"]
            ci = max(1,(p["CONTEXT_DEPTH"]-1).bit_length())
            base, lanes = ci+p["CONTEXT_VERSION_WIDTH"],p["NUM_LANES"]
            for event in trace:
                if (event["kind"] == "transfer" and event["tile"] == tile["id"] and
                        event["direction"] == "input" and event["port"] == 0):
                    mask = (event["metadata"] >> (base+4+lanes)) & ((1 << lanes)-1)
                    active += mask.bit_count()
                    slots += lanes
        utilization.append(dict(report_path=row["report_path"],experiment=row["experiment"],
            case_id=row["case_id"],variant=row["variant"],
            mapped_compute_tiles=sorted({e["tile"] for e in retired}),
            available_compute_tiles=len(compute),
            retired_packets_per_execution_cycle=len(retired)/raw["metrics"]["kernel_cycles"],
            vector_active_lanes=active if slots else None, vector_lane_slots=slots if slots else None,
            vector_lane_occupancy_pct=100*active/slots if slots else None))
        for phase in ("kernel", "configuration"):
            phase_time(raw["windows"], phase, raw["metrics"][phase + "_cycles"])
        if raw["job"].get("activity_mask") is not None:
            tampered = deepcopy(raw)
            tampered["metrics"]["clock_pulses"] += 1
            try:
                validate_evidence(hardware, tampered, trace)
            except ValueError:
                negatives += 1
            else:
                raise ValueError("Activity counter tampering was accepted")
        if row["energy_status"] != "PASS" and any(row.get(k) is not None for k in
                ("energy_kernel_j", "energy_per_output_j", "energy_config_j", "average_power_w")):
            raise ValueError("Unvalidated energy values were published")
    selections = []
    frozen_paths = {files["selection_frozen"] for files in inventory.values() if "selection_frozen" in files}
    for path in sorted(frozen_paths):
        frozen = read(path)
        ranking = rank_compositions(frozen["baseline"], frozen["candidates"])
        if frozen["selected"] != ranking[0]["variant"] or frozen["ranking"] != ranking:
            raise ValueError("Frozen selection differs from its characterization scores")
        ratios = {variant: {case: dict(
            energy_ratio=value["estimated_kernel_energy_j"] / frozen["baseline"][case]["estimated_kernel_energy_j"],
            time_ratio=value["kernel_cycles"] / frozen["baseline"][case]["kernel_cycles"])
            for case,value in values.items()} for variant,values in frozen["candidates"].items()}
        selections.append(dict(selected=frozen["selected"], ranking=ranking, per_case_ratios=ratios,
                               energy_basis="UNVALIDATED_REFERENCE model"))
    expected = {"E0": 28, "D0": 8, "E1": 4, "E2": 24, "E3": 2, "E4": 2,
                "E5": 2, "E6": 2, "E7": 2, "E8": 4, "E9": 70}
    complete = (len(records) == 149 and all(counts[k, "PASS"] == v for k, v in expected.items())
                and counts["E10", "BLOCKED"] == 1 and not any(r["rtl_status"] == "FAIL" for r in records))
    if require_complete and not complete:
        raise ValueError("The full 148-case functional matrix plus pending E10 is incomplete")
    return dict(status="PASS", scenarios=len(records), full_functional_matrix=complete,
        files_verified=len(manifest["files"]), negative_activity_checks=negatives,
        coverage={k:dict((status,counts[k,status]) for status in ("PASS","FAIL","BLOCKED","NOT_RUN"))
                  for k in (*expected,"E10")},
        validated_energy=sum(r["energy_status"] == "PASS" for r in records),
        selections=selections,
        observed_utilization=utilization,
        limitations=["Copied metadata identifies RTL sources; the export does not contain every RTL file or a gate-level implementation.",
                     "Raw SRAM contents are represented by the recorded whole-image hashes and observed outputs."])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("--require-complete", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--utilization-csv", type=Path)
    args = parser.parse_args()
    result = audit(args.export.resolve(), args.require_complete)
    text = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(text)
    if args.utilization_csv and result["observed_utilization"]:
        with args.utilization_csv.open('w',newline='') as stream:
            rows=result["observed_utilization"]
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows({k:json.dumps(v) if isinstance(v,list) else v for k,v in row.items()} for row in rows)
    print(json.dumps({k:v for k,v in result.items() if k not in ("observed_utilization","selections")},indent=2))


if __name__ == "__main__":
    main()
