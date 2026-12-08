"""Render standalone thesis figures from an accepted publication/records.json.

Requires matplotlib; it does not run simulation or reinterpret missing energy as
zero. The exported records and this script are identified in figures/manifest.json.
"""

import argparse
import hashlib
import json
from pathlib import Path
import shutil

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def render(source, output):
    document = json.loads(source.read_text())
    rows = [r for r in document["records"] if r["rtl_status"] == "PASS"]
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("Use an empty figure directory to preserve each input/manifest snapshot")
    plt.rcParams.update({"font.size": 10, "svg.hashsalt": "mosaic-thesis-functional",
                         "axes.spines.top": False, "axes.spines.right": False})
    skipped = {}

    def save(figure, name, caption):
        figure.text(.01, .01, caption, fontsize=8, va="bottom", wrap=True)
        figure.tight_layout(rect=(0, .09, 1, 1))
        figure.savefig(output / f"{name}.svg", metadata={"Date": None, "Description": caption})
        figure.savefig(output / f"{name}.pdf", metadata={"CreationDate": None, "ModDate": None,
            "Title": name, "Subject": caption})
        figure.savefig(output / f"{name}.png", dpi=140)
        plt.close(figure)

    pairs = [p for p in document["e0_pairs"] if p["status"] == "PASS"]
    if pairs:
        figure, axis = plt.subplots(figsize=(11, 5))
        labels = [p["case_id"] + (" + BP" if json.loads(p["controls"]).get("backpressure") else "")
                  for p in pairs]
        axis.bar(range(len(pairs)), [p["cycle_speedup"] for p in pairs], color="#286e9e")
        axis.axhline(1, color="#555555", linewidth=1)
        axis.set(xticks=range(len(pairs)), xticklabels=labels, ylabel="Ciclos H / ciclos M",
                 title="E0 · Comparación funcional con el mismo trabajo")
        axis.tick_params(axis="x", labelrotation=55)
        save(figure, "e0-ciclos", "BP: contrapresión. Ventanas de ejecución sin cargas de contexto/rutas. "
             "Reloj de prueba: 10 ns; no acredita frecuencia alcanzable ni ahorro energético.")

    profiles = sorted([r for r in rows if r["experiment"] == "E1" and r.get("scope") == "full_cgra"],
                      key=lambda r: (r["variant"], r["controls"]["activity_mask"]))
    if profiles and {(r["variant"],r["controls"]["activity_mask"]) for r in profiles} != {
            (variant,mask) for variant in ("H","M") for mask in (0,7)}:
        skipped["e1-perfiles"] = "Incomplete H0/H1/M0/M1 pairs"
        profiles = []
    if profiles:
        figure, axes = plt.subplots(1, 2, figsize=(10, 4.8))
        labels = [r["variant"] + str(int(r["controls"]["activity_mask"] == 7)) for r in profiles]
        for axis, metric, title in zip(axes, ("clock_pulses", "register_writes"),
                                      ("Pulsos del reloj de cuerpos", "Escrituras del resultado previo")):
            values = [r[metric] / r["verified_outputs"] for r in profiles]
            bars = axis.bar(labels, values, color="#286e9e")
            axis.set_yscale("log")
            axis.set_ylim(min(values)/2,max(values)*2)
            axis.bar_label(bars, labels=[f"{v:.3g}" for v in values], padding=4, fontsize=8)
            axis.set(title=title, ylabel="Eventos por salida útil · escala logarítmica")
        save(figure, "e1-perfiles", "Mismo AXPY de nueve salidas, perfil 0=000 y 1=111. "
             "Totales de todos los BCT/VCT; los monitores conservan su reloj. Eventos RTL, no energía.")

    ablations = [r for r in rows if r["experiment"] == "E2" and r.get("scope") == "full_cgra"]
    if ablations and {(r["controls"]["activity_mask"],r["controls"]["activity_pattern"]) for r in ablations} != {
            (mask,pattern) for mask in range(8) for pattern in ("continuous","bursty","waiting")}:
        skipped["e2-ablaciones"] = "Incomplete eight-mask by three-pattern matrix"
        ablations = []
    if ablations:
        figure, axes = plt.subplots(1, 3, figsize=(13, 4.8))
        for axis, metric, title in zip(axes, ("clock_pulses", "register_writes", "operand_bit_transitions"),
                                      ("Pulsos", "Escrituras", "Transiciones observadas")):
            for index, pattern in enumerate(("continuous", "bursty", "waiting")):
                selected = sorted([r for r in ablations if r["controls"]["activity_pattern"] == pattern],
                                  key=lambda r: r["controls"]["activity_mask"])
                xs = [r["controls"]["activity_mask"] + (index - 1) * .25 for r in selected]
                axis.bar(xs, [r[metric] / r["verified_outputs"] for r in selected], .24, label=pattern)
            axis.set(title=title, xticks=range(8), xticklabels=[f"{i:03b}" for i in range(8)],
                     ylabel="Eventos por salida útil", xlabel="Máscara WOC")
            if metric in ("clock_pulses","register_writes"):
                axis.set_yscale("log")
                axis.set_ylabel("Eventos por salida útil · escala logarítmica")
            axis.tick_params(axis="x", labelrotation=45)
        axes[0].legend(fontsize=8)
        save(figure, "e2-ablaciones", "Malla M; mismo AXPY y contrapresión. C=reloj, O=operandos, "
             "W=escrituras. Pausas de 0/16/48 ciclos por bloque lógico. Los recuentos RTL no son joules.")

    groups = sorted([r for r in rows if r.get("grouping") and r["workload"] == "axpy"],
                    key=lambda r: r["grouping"])
    if groups:
        figure, axis = plt.subplots(figsize=(9, 4.8))
        labels = [r["variant"] + ": " + r["grouping"] for r in groups]
        axis.bar(labels, [r["kernel_cycles"] for r in groups], color="#286e9e")
        axis.set(ylabel="Ciclos de ejecución", title="D0 · Agrupamiento dentro de cada composición")
        for x, row in enumerate(groups):
            axis.annotate(f"{len(row['group_wake_tiles'])} cuerpos reactivados", (x, row["kernel_cycles"]),
                          xytext=(0, 4), textcoords="offset points", ha="center", fontsize=9)
        axis.margins(y=.2)
        save(figure, "d0-agrupamientos", "AXPY 9: dos grupos de siete cuerpos; memoria y routers "
             "siempre activos. Incluye reactivación y drenado atribuibles a la carga. Modelo de suministro RTL; UPF no ejecutado.")

    selected = [r for r in rows if r["experiment"] == "E9" and r.get("selection_role") in
                ("baseline_time_selected", "time_selected", "energy_selected")]
    if selected and any({r["selection_role"] for r in selected if r["case_id"] == case} != {
            "baseline_time_selected","time_selected","energy_selected"} for case in {r["case_id"] for r in selected}):
        skipped["e9-reservados"] = "Incomplete three-role comparison"
        selected = []
    if selected:
        figure, axis = plt.subplots(figsize=(10, 5))
        cases = sorted({r["case_id"] for r in selected})
        for index, (role, title) in enumerate((("baseline_time_selected", "H1 / tiempo"),
                                              ("time_selected", "M seleccionada / tiempo"),
                                              ("energy_selected", "M seleccionada / modelo energético"))):
            by_case = {r["case_id"]: r for r in selected if r["selection_role"] == role}
            available = [(i, by_case[c]) for i, c in enumerate(cases) if c in by_case]
            axis.bar([i + (index - 1) * .25 for i, _ in available],
                     [r["kernel_cycles"] for _, r in available], .24, label=title)
        axis.set(xticks=range(len(cases)), xticklabels=cases, ylabel="Ciclos de ejecución",
                 title="E9 · Evaluación funcional de casos reservados")
        axis.legend(fontsize=8)
        save(figure, "e9-reservados", "Composición y coeficientes congelados antes de las reservas. "
             "La elección energética usa coeficientes hipotéticos; el gráfico muestra ciclos observados, no energía validada.")

    shutil.copyfile(__file__, output / "render.py")
    artifacts = {p.name: sha256(p) for p in sorted(output.iterdir()) if p.is_file() and p.name != "manifest.json"}
    (output / "manifest.json").write_text(json.dumps(dict(source=str(source.resolve()),
        source_sha256=sha256(source), matplotlib_version=matplotlib.__version__, artifacts=artifacts,
        skipped=skipped), indent=2) + "\n")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(render(args.records.resolve(), args.output.resolve()))


if __name__ == "__main__":
    main()
