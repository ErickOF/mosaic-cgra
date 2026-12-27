"""Export validated thesis data and publication tables without launching EDA tools.

Each export is a separate snapshot. Raw evidence keeps its recorded identities;
derived RTL times use the test clock and never claim an achievable frequency.
"""

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import csv
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile

from cases import ROOT, campaign
from results import collect, finite
import estimate

SCHEMA = "mosaic-thesis-publication-v1"
IDENTITY = ("experiment", "case_id", "variant", "scenario_id", "report_path")
POWER = ("average_power_w", "energy_kernel_j", "energy_per_output_j", "energy_config_j",
         "annotation_pct", "power_analysis")
TABLES = {
    "functional": ("experiment", "case_id", "variant", "scope", "contrast", "rtl_status", "simulator",
        "tile_positions", "workload_count", "verified_outputs", "expected_outputs", "kernel_cycles", "clock_period_ns", "rtl_kernel_time_s",
        "cycles_per_output", "outputs_per_cycle", "committed_bytes", "transfers"),
    "memory": ("experiment", "case_id", "variant", "contrast", "rtl_status",
        "committed_bytes", "memory_wait_cycles", "bank_conflict_cycles", "route_hops"),
    "activity": ("experiment", "case_id", "variant", "contrast", "rtl_status",
        "active_lanes", "masked_lanes", "lane_occupancy_pct", "transfers"),
    "configuration": ("experiment", "case_id", "variant", "contrast", "rtl_status",
        "repetitions", "reuses", "configuration_cycles", "amortized_configuration_cycles",
        "rtl_configuration_time_s", "kernel_cycles"),
    "domains": ("experiment", "case_id", "variant", "policy", "rtl_status", "domain_model",
        "power_intent_status", "wake_cycles", "off_cycles", "drain_cycles"),
    "power": ("experiment", "case_id", "variant", "contrast", "energy_status", *POWER),
    "activity-controls": ("experiment", "case_id", "variant", "scope", "controls", "rtl_status",
        "verified_outputs", "kernel_cycles", "clock_pulses", "write_events", "register_writes", "operand_bit_transitions",
        "activity_wait_cycles", "resume_cycles"),
    "groupings": ("experiment", "case_id", "variant", "grouping", "power_groups", "group_wake_tiles",
        "group_crossings", "rtl_status", "kernel_cycles", "wake_cycles", "energy_status"),
    "selection": ("experiment", "case_id", "variant", "selection_role", "selection_status",
        "selection_scope", "controls", "rtl_status", "kernel_cycles"),
}


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def flatten(value, prefix=""):
    """Retain every nested metric, including per-bank and per-tile counters."""
    result = {}
    for key, item in value.items():
        name = f"{prefix}.{key}" if prefix else key
        if isinstance(item, dict):
            result.update(flatten(item, name))
        else:
            result[name] = item
    return result


def cell(value):
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, ensure_ascii=False)
    return str(value)


def write_csv(path, rows, fields):
    with Path(path).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows({key: cell(value) for key, value in row.items()} for row in rows)


def latex(value):
    substitutions = {"\\": r"\textbackslash{}", "_": r"\_", "%": r"\%", "&": r"\&",
                     "#": r"\#", "$": r"\$", "{": r"\{", "}": r"\}",
                     "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    text = f"{value:.6g}" if isinstance(value, float) else cell(value)
    return "".join(substitutions.get(char, char) for char in text)


def write_table(directory, name, rows, fields):
    """Write machine precision to CSV and display precision to a plain LaTeX tabular."""
    write_csv(directory / f"{name}.csv", rows, fields)
    lines = [r"\begin{tabular}{" + "l" * len(fields) + "}", r"\hline",
             " & ".join(map(latex, fields)) + r" \\", r"\hline"]
    lines += [" & ".join(latex(row.get(key)) for key in fields) + r" \\" for row in rows]
    lines += [r"\hline", r"\end{tabular}", ""]
    (directory / f"{name}.tex").write_text("\n".join(lines))


def phase_time(windows, phase, cycles):
    """Sum disjoint phase segments; gaps between repetitions are not execution time."""
    segments = windows.get(f"{phase}_segments")
    if segments is None:
        segments = [windows[phase]] if windows.get(phase) else []
    if not segments:
        return None, None
    total = 0
    duration = 0
    periods = set()
    previous = None
    for segment in segments:
        start = finite(segment["start_cycle"], "phase start")
        end = finite(segment["end_cycle"], "phase end")
        if end < start or previous is not None and start < previous:
            raise ValueError("Phase segments overlap or have negative duration")
        period = finite(segment["clock_period_ns"], "reference period", positive=True)
        total += end - start
        duration += (end - start) * period * 1e-9
        periods.add(period)
        previous = end
    if cycles is not None and not math.isclose(total, cycles):
        raise ValueError(f"{phase} cycles do not match measurement windows")
    return duration, next(iter(periods)) if len(periods) == 1 else None


def simulator_identity(source):
    """Use the recorded tool release; exporting never invokes a version query."""
    functional = source.get("artifacts", {}).get("functional")
    if not functional:
        return None
    path = Path(functional).parent.parent / "tool.json"
    if not path.is_file():
        return None
    tool = read(path)
    version = tool.get("version_id") or tool.get("version", "")
    return version.strip().splitlines()[0] if version.strip() else None


def record(root, extracted):
    """Accept metrics only after the existing raw-evidence checks have passed."""
    source = read(root / extracted["report_path"])
    row = dict(extracted)
    raw = None
    if row["rtl_status"] == "PASS":
        functional = source.get("artifacts", {}).get("functional")
        if functional:
            raw = read(functional)
        else:
            row.update(rtl_status="FAIL", energy_status="BLOCKED",
                       reason="Missing raw functional evidence")
    metrics = deepcopy(raw["metrics"]) if raw else {}
    windows = deepcopy(raw["windows"]) if raw else {}
    if raw:
        try:
            for phase in ("kernel", "configuration"):
                seconds, period = phase_time(windows, phase, metrics.get(f"{phase}_cycles"))
                metrics[f"rtl_{phase}_time_s"] = seconds
                if phase == "kernel":
                    metrics["clock_period_ns"] = period
            cycles = finite(metrics["kernel_cycles"], "kernel cycles", positive=True)
            outputs = finite(metrics["verified_outputs"], "verified outputs", positive=True)
            metrics.update(cycles_per_output=cycles / outputs, outputs_per_cycle=outputs / cycles)
            active = metrics.get("active_lanes")
            masked = metrics.get("masked_lanes")
            if active is not None and masked is not None:
                slots = finite(active, "active lanes") + finite(masked, "masked lanes")
                metrics["lane_occupancy_pct"] = 100 * active / slots if slots else None
        except (KeyError, ValueError) as error:
            row.update(rtl_status="FAIL", energy_status="BLOCKED", reason=str(error))
            metrics = {}
    # An inherited PASS label alone is insufficient to publish energy values.
    if row["rtl_status"] != "PASS" or not source.get("power_evidence"):
        row["energy_status"] = "BLOCKED"
    for name in POWER:
        metrics[name] = row.get(name) if row["energy_status"] == "PASS" else None
    for name in source.get("metrics", {}):
        row.pop(name, None)
    row.update(flatten(metrics))
    if row["rtl_status"] != "PASS":
        for name in source.get("metrics", {}):
            row[name] = None
    row.update(simulator=source.get("simulator"), simulator_version=simulator_identity(source),
               git_revision=source.get("git_revision"),
               controls=source.get("controls", {}), numeric_contract=source.get("numeric_contract"),
               provenance=source.get("provenance", {}), metrics=metrics, windows=windows,
               geometry=source.get("geometry", {}))
    return row, source


def e0_pairs(records):
    """Pair by work and controls; retain missing or incompatible pairs as exclusions."""
    groups = defaultdict(lambda: defaultdict(list))
    for row in records:
        if row["experiment"] == "E0" and row["variant"] in ("H", "M"):
            key = row["case_id"], json.dumps(row["controls"], sort_keys=True)
            groups[key][row["variant"]].append(row)
    pairs = []
    for (case_id, controls), group in sorted(groups.items()):
        pair = dict(case_id=case_id, controls=controls, status="EXCLUDED", reason="")
        try:
            if len(group["H"]) != 1 or len(group["M"]) != 1:
                raise ValueError("Exactly one H and one M result are required")
            h, m = group["H"][0], group["M"][0]
            pair.update(h_report=h["report_path"], m_report=m["report_path"])
            for row in (h, m):
                if row["rtl_status"] != "PASS":
                    raise ValueError("Both functional results must pass evidence validation")
            for name in ("input_sha256", "numeric_contract", "simulator", "simulator_version",
                         "clock_period_ns",
                         "verified_outputs", "scratchpad_bytes", "data_width", "metadata_width"):
                if h.get(name) is None or h.get(name) != m.get(name):
                    raise ValueError(f"Incomparable pair: {name}")
            if not h["numeric_contract"] or not h["input_sha256"]:
                raise ValueError("Missing numerical/input identity")
            for key in ("verification_sha256", "git_revision"):
                if not h["provenance"].get(key) or h["provenance"][key] != m["provenance"].get(key):
                    raise ValueError(f"Incomparable verification provenance: {key}")
            if not h["geometry"] or h["geometry"] != m["geometry"]:
                raise ValueError("Hardware geometries differ")
            hc, mc = h["kernel_cycles"], m["kernel_cycles"]
            pair.update(status="PASS", h_cycles=hc, m_cycles=mc, cycle_speedup=hc / mc,
                        cycle_reduction_pct=100 * (hc - mc) / hc,
                        h_rtl_time_s=h["rtl_kernel_time_s"], m_rtl_time_s=m["rtl_kernel_time_s"])
        except ValueError as error:
            pair["reason"] = str(error)
        pairs.append(pair)
    return pairs


def profile_effects(records):
    """Paired changes and H/M interaction for the integrated E1 experiment."""
    grouped = defaultdict(dict)
    for row in records:
        if row["experiment"] == "E1" and row.get("scope") == "full_cgra" and row["rtl_status"] == "PASS":
            mask = row["controls"].get("activity_mask")
            grouped[row["case_id"], row["input_sha256"], row["variant"]][mask] = row
    rows = []
    for (case, inputs, variant), profiles in sorted(grouped.items()):
        if not {0, 7} <= profiles.keys():
            continue
        before, after = profiles[0], profiles[7]
        if before["verified_outputs"] != after["verified_outputs"]:
            raise ValueError("Integrated profiles perform different useful work")
        row = dict(case_id=case, input_sha256=inputs, variant=variant,
            profile0_report=before["report_path"], profile1_report=after["report_path"],
            energy_status="BLOCKED", status="PASS")
        for metric in ("kernel_cycles", "clock_pulses", "register_writes", "operand_bit_transitions"):
            row[metric + "_0"] = before[metric]
            row[metric + "_1"] = after[metric]
            row[metric + "_change"] = after[metric] - before[metric]
        rows.append(row)
    for (case, inputs, variant), profiles in sorted(grouped.items()):
        if variant != "H":
            continue
        paired = {r["variant"]: r for r in rows if r["case_id"] == case and r["input_sha256"] == inputs}
        if {"H", "M"} <= paired.keys():
            interaction = dict(case_id=case, input_sha256=inputs, variant="M_change_minus_H_change",
                               status="PASS", energy_status="BLOCKED")
            for metric in ("kernel_cycles", "clock_pulses", "register_writes", "operand_bit_transitions"):
                interaction[metric + "_change"] = paired["M"][metric + "_change"] - paired["H"][metric + "_change"]
            rows.append(interaction)
    return rows


def evidence(root, directory, sources):
    """Snapshot functional files and bundle metadata; keep large power inputs referenced."""
    entries = []
    watched = {}

    def copy(path, label, report, expected=None):
        path = Path(path)
        entry = dict(report_path=report, kind=label, source=str(path), expected_sha256=expected)
        if path.is_file():
            actual = sha256(path)
            target = Path("evidence") / actual / path.name
            (directory / target).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, directory / target)
            if sha256(directory / target) != actual:
                raise ValueError(f"Evidence changed while copying: {path}")
            watched[path] = actual
            entry.update(sha256=actual, snapshot=str(target),
                         status="CHANGED" if expected and actual != expected else "COPIED")
        else:
            entry["status"] = "MISSING"
        entries.append(entry)

    for report, source in sources:
        copy(root / report, "source_summary", report)
        for name, path in source.get("artifacts", {}).items():
            expected = source.get("artifact_sha256", {}).get(name)
            if name == "bundle":
                for filename in ("flavor.toml", "manifest.json", "ports.json", "generation.json",
                                 "sources.f"):
                    copy(Path(path) / filename, f"bundle/{filename}", report)
            elif name in ("functional", "trace", "log", "xml") or name.startswith(("power_", "selection_", "process_")):
                copy(path, name, report, expected)
        if source.get("artifacts", {}).get("functional"):
            tool = Path(source["artifacts"]["functional"]).parent.parent / "tool.json"
            if tool.exists():
                copy(tool, "simulator_identity", report)
    if (root / "plan.json").exists():
        copy(root / "plan.json", "recorded_plan", "")
    return entries, watched


def export(root, destination=None, model_path=None):
    root = Path(root).resolve()
    if not list(root.glob("runs/*/*/summary.json")):
        raise ValueError(f"No recorded scenarios in {root}; run make thesis-run first")
    destination = Path(destination).resolve() if destination else root / "publication"
    raw_directories = ("runs", "bundles", "simulation", "power")
    if root.is_relative_to(destination) or any(
            destination.is_relative_to(root / name) for name in raw_directories):
        raise ValueError("Publication destination must be separate from raw evidence directories")
    # Freeze input identities before validation and rereading metrics. An active
    # campaign must not replace a functional result between those operations.
    summaries = set(root.glob("runs/*/*/summary.json"))
    inputs = {path: sha256(path) for path in summaries}
    model, model_identity = (estimate.load_model(model_path) if model_path else (None, None))
    if model_identity:
        inputs[Path(model_identity["path"])] = model_identity["sha256"]
        inputs[Path(estimate.__file__)] = sha256(estimate.__file__)
    for path in summaries:
        source = read(path)
        for name, value in source.get("artifacts", {}).items():
            artifact = Path(value)
            if name == "bundle":
                for filename in ("manifest.json", "generation.json", "ports.json", "flavor.toml"):
                    metadata = artifact / filename
                    if metadata.is_file():
                        inputs.setdefault(metadata, sha256(metadata))
            elif artifact.is_file():
                inputs.setdefault(artifact, sha256(artifact))
            if name == "functional":
                tool = artifact.parent.parent / "tool.json"
                if tool.is_file():
                    inputs.setdefault(tool, sha256(tool))
    if (root / "plan.json").is_file():
        inputs[root / "plan.json"] = sha256(root / "plan.json")
    extracted = collect(root)
    records, sources = [], []
    for row in extracted:
        item, source = record(root, row)
        if model and item.get("scope") != "common_activity":
            manifest = {}
            if item["rtl_status"] == "PASS":
                manifest = read(Path(source["artifacts"]["bundle"]) / "manifest.json")
            values, resources = estimate.evaluate(item, manifest, model)
            item.update(values, estimate_inventory=resources)
        records.append(item)
        sources.append((row["report_path"], source))
    pairs = e0_pairs(records)
    plan = read(root / "plan.json") if (root / "plan.json").exists() else {}
    definitions = plan.get("experiments", campaign()["experiments"])
    coverage = []
    for definition in definitions:
        rows = [r for r in records if r["experiment"] == definition["id"]]
        counts = Counter(row["rtl_status"] for row in rows)
        coverage.append(dict(experiment=definition["id"], recorded=len(rows),
            rtl_pass=counts["PASS"], rtl_fail=counts["FAIL"],
            rtl_pending=len(rows) - counts["PASS"] - counts["FAIL"],
            energy_pass=sum(row["energy_status"] == "PASS" for row in rows),
            scope=definition.get("scope", "external_comparison" if definition["id"] == "E10" else "full_cgra"),
            requirements="; ".join(definition.get("requires", []))))
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".export-", dir=destination) as temporary:
        output = Path(temporary)
        rows = [{k: v for k, v in row.items() if k not in (
                    "metrics", "windows", "provenance", "estimate_inventory")}
                for row in records]
        fields = list(IDENTITY) + sorted(
            set().union(*(row.keys() for row in rows)) - set(IDENTITY))
        write_csv(output / "results-all.csv", rows, fields)
        save(output / "records.json", dict(schema=SCHEMA, source=str(root), records=records,
            coverage=coverage, e0_pairs=pairs, estimate_model=model_identity))
        tables = output / "tables"
        tables.mkdir()
        for name, columns in TABLES.items():
            selected = rows
            if name == "domains":
                selected = [r for r in rows if r["experiment"] in ("D0", "Y1")]
            elif name == "activity-controls":
                selected = [r for r in rows if r.get("clock_pulses") is not None]
            elif name == "groupings":
                selected = [r for r in rows if r.get("grouping")]
            elif name == "selection":
                selected = [r for r in rows if r["experiment"] in ("E8", "E9")]
            write_table(tables, name, selected, (*columns, "report_path"))
        effects = profile_effects(records)
        write_table(tables, "profile-effects", effects,
            ("case_id", "variant", "status", "energy_status", "kernel_cycles_0", "kernel_cycles_1",
             "kernel_cycles_change", "clock_pulses_0", "clock_pulses_1", "clock_pulses_change",
             "register_writes_0", "register_writes_1", "register_writes_change",
             "operand_bit_transitions_0", "operand_bit_transitions_1", "operand_bit_transitions_change",
             "profile0_report", "profile1_report"))
        if model:
            write_table(tables, "estimates", rows, estimate.FIELDS)
            directory = output / "estimates"
            directory.mkdir()
            shutil.copyfile(model_identity["path"], directory / "model.toml")
            shutil.copyfile(estimate.__file__, directory / "estimate.py")
            save(directory / "resources.json", dict(model=model_identity, records=[
                {key: row.get(key) for key in (*IDENTITY, "estimate_status", "estimate_inventory")}
                for row in records]))
        write_table(tables, "e0-comparison", pairs, ("case_id", "controls", "status", "h_cycles",
            "m_cycles", "cycle_speedup", "cycle_reduction_pct", "h_rtl_time_s", "m_rtl_time_s",
            "reason", "h_report", "m_report"))
        write_table(tables, "coverage", coverage, ("experiment", "recorded", "rtl_pass", "rtl_fail",
            "rtl_pending", "energy_pass", "scope", "requirements"))
        inventory, watched = evidence(root, output, sources)
        write_csv(output / "artifacts.csv", inventory, ("report_path", "kind", "source", "snapshot",
            "status", "expected_sha256", "sha256"))
        write_report(output, rows, pairs, coverage)
        if model:
            with (output / "README.md").open("a") as stream:
                stream.write("\n## Estimaciones arquitectónicas previas a síntesis\n\n"
                    "`tables/estimates.csv` y `.tex` contienen valores de un modelo, "
                    "separados de `tables/power.csv` (evidencia de PrimeTime). "
                    f"Modelo: {model['name']}. Calibración declarada: {model['calibration']}. "
                    f"Fuente: {model['source']}.\n\n"
                    "El modelo de referencia incluido usa coeficientes hipotéticos: "
                    "sus µm², W y J NO caracterizan TSMC ni otra tecnología real. "
                    "Calibra los coeficientes antes de usarlos como predicciones de tu PDK. "
                    "Los GE también son aproximaciones arquitectónicas.\n\n"
                    "P = α C V² f + potencia de reloj + fuga; E = P × duración RTL. "
                    "El barrido de α es sensibilidad a un supuesto, no un intervalo "
                    "de confianza. Los eventos de transferencias no determinan α. "
                    "Se asumen relojes sin gating y no se atribuyen ahorros a apagar dominios. "
                    "No incluye parásitos, glitches, clock-tree físico, pads, área de núcleo "
                    "ni frecuencia alcanzable. El control/red usa presupuestos residuales "
                    "explícitos; no hay recuento de celdas elaborado. "
                    "El modelo TOML, código y desglose por recurso quedan en `estimates/`. "
                    "Las estimaciones nunca cambian `energy_status`.\n")
        for path, expected in (watched | inputs).items():
            if sha256(path) != expected:
                raise ValueError(
                    f"Source changed during export; retry after the run finishes: {path}")
        if summaries != set(root.glob("runs/*/*/summary.json")):
            raise ValueError(
                "Scenario inventory changed during export; retry after the run finishes")
        save(output / "manifest.json", dict(schema=SCHEMA, source=str(root),
            scenarios=len(rows), files={str(path.relative_to(output)): sha256(path)
                for path in sorted(output.rglob("*")) if path.is_file()}))
        final = destination / output.name.removeprefix(".")
        output.rename(final)
    return final


def write_report(output, rows, pairs, coverage):
    lines = ["# Resultados para la tesis", "",
        f"Escenarios registrados: {len(rows)}. Validación funcional PASS: "
        f"{sum(r['rtl_status'] == 'PASS' for r in rows)}. Energía validada: "
        f"{sum(r['energy_status'] == 'PASS' for r in rows)}.", "",
        "Los tiempos RTL usan el período del test; no demuestran cierre de temporización "
        "ni frecuencia máxima. Los ciclos incluyen la orquestación del ejecutor. "
        "Los eventos de actividad y el modelo de dominios no son mediciones de energía.", "",
        "`scope=common_activity` identifica el banco auxiliar de componentes E1/E2; no valida "
        "ablaciones del arreglo completo. Las pruebas integradas usan `scope=full_cgra`. "
        "E8/E9 nuevos usan `FUNCTIONAL_RTL_MODEL`: búsqueda por perfilado RTL y costos de modelo; "
        "los registros históricos pueden usar `PARTIAL_RTL_MODEL_PILOT`. "
        "La caracterización energética física sigue pendiente en ambos casos. "
        "Los protocolos, coeficientes, selección congelada y auditoría se copian en `evidence/`.", "",
        "Simuladores de los resultados funcionales aceptados: " + "; ".join(
            f"{sim or 'sin identificar'} / {version or 'versión no registrada'}: {count} casos"
            for (sim, version), count in Counter(
                (r.get("simulator"), r.get("simulator_version")) for r in rows
                if r["rtl_status"] == "PASS").items()) + ".", "",
        "## Archivos", "",
        "- `results-all.csv`: métricas completas, incluidos bancos y contadores por tile.",
        "- `records.json`: métricas, ventanas, controles y procedencia de cada caso.",
        "- `tables/`: tablas CSV y LaTeX por tema, comparación E0 y cobertura E0–E10.",
        "- `artifacts.csv`: ubicación, copia y hashes de la evidencia original.",
        "- `evidence/`: resúmenes originales, salidas esperadas/observadas, trazas, logs, "
        "XML y metadatos de hardware. Los archivos compartidos se guardan una sola vez.",
        "- `manifest.json`: hashes del paquete exportado.", "",
        "## Comparación funcional E0", "",
        "Aceleración en ciclos = ciclos H / ciclos M. Reducción de ciclos (%) = "
        "100 × (ciclos H − ciclos M) / ciclos H. Se exige igualdad de entradas, controles, "
        "contrato numérico, geometría, simulador y versión, período y "
        "procedencia de verificación. "
        "Los pares incompletos o incompatibles aparecen como EXCLUDED.", "",
        "| Caso | Controles | Estado | Ciclos H | Ciclos M | Aceleración |",
        "| --- | --- | --- | --- | --- | --- |"]
    for pair in pairs:
        values = (pair["case_id"], pair["controls"], pair["status"], pair.get("h_cycles"),
                  pair.get("m_cycles"), pair.get("cycle_speedup"))
        lines.append("| " + " | ".join(f"{v:.4g}" if isinstance(v, float) else
                     cell(v).replace("|", r"\|") for v in values) + " |")
    lines += ["", "## Interpretación y límites", "",
        "`outputs_per_cycle` representa salidas verificadas / ciclos de kernel. "
        "`lane_occupancy_pct` es 100 × lanes activos / (activos + enmascarados) "
        "acumulados por el ejecutor; no es utilización temporal de todas las FU. "
        "Los tiempos de configuración suman sus segmentos y excluyen "
        "los intervalos entre ellos.", "",
        "Las celdas vacías representan métricas ausentes o sin evidencia aceptada. "
        "Los valores originales permanecen en las copias de los resúmenes; "
        "`rtl_status` y `energy_status` de las tablas reflejan la revalidación al exportar. "
        "Cada fila conserva su informe de origen y el simulador utilizado.", "",
        "Área, frecuencia alcanzable y energía requieren la evidencia de implementación "
        "correspondiente. La síntesis, SAIF y PrimeTime se ejecutan por separado. "
        "Las tablas de potencia solo publican valores con evidencia energética validada.", "",
        "## Cobertura y pendientes", "",
        "| Experimento | Registrados | RTL PASS | RTL FAIL | RTL pendientes | Energía PASS |",
        "| --- | --- | --- | --- | --- | --- |"]
    for row in coverage:
        lines.append("| " + " | ".join(cell(row[k]) for k in (
            "experiment", "recorded", "rtl_pass", "rtl_fail", "rtl_pending", "energy_pass")) + " |")
    lines += ["", "Los requisitos pendientes están en `tables/coverage.csv`; las causas "
              "por escenario, en `results-all.csv` y `records.json`.", ""]
    (output / "README.md").write_text("\n".join(lines))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/thesis")
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--estimate-model", type=Path,
                        help="Optional architectural cost TOML; never physical evidence")
    args = parser.parse_args()
    try:
        path = export(args.output, args.destination, args.estimate_model)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Thesis export failed: {error}\n")
    print(f"Thesis publication data: {path}\nReport: {path / 'README.md'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
