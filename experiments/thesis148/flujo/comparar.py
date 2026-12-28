"""Compara los resultados sellados con la corrida de Icarus y con la tesis."""

import csv
import json
from pathlib import Path

REFERENCIA = Path(__file__).resolve().parents[1] / "referencia"
# Dato de la prueba, nombre en tesis.csv
TESIS = ("kernel_cycles", "wake_cycles", "drain_cycles", "configuration_cycles", "verified_outputs",
         "clock_pulses", "register_writes", "operand_bit_transitions")


def aplanar(valor, prefijo=""):
    salida = {}
    for k, v in valor.items():
        n = f"{prefijo}.{k}" if prefijo else k
        if isinstance(v, dict):
            salida.update(aplanar(v, n))
        elif isinstance(v, list):
            salida.update(aplanar({str(i): x for i, x in enumerate(v)}, n))
        else:
            salida[n] = v
    return salida


def abrir(ruta):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))["cuerpo"]
    except (OSError, ValueError, KeyError):
        return None


def texto(v):
    return "" if v is None else str(v)


def numero(v):
    try:
        return int(v)
    except ValueError:
        return float(v)


def frente(tesis, nueva):
    """La diferencia con signo y en porcentaje. Vacías si la campaña no trae la cifra."""
    if not nueva:
        return "", ""
    antes, resta = numero(tesis), numero(nueva) - numero(tesis)
    return f"{resta:+d}" if resta else "0", f"{100 * resta / antes:+.1f} %" if resta and antes else ""


def leer(ruta):
    with Path(ruta).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def escribir_referencia(registros, ruta):
    """Una fila por métrica, para poder comparar todas y no solo los ciclos."""
    with Path(ruta).open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(("clave", "nombre", "metrica", "valor"))
        for r in sorted(registros, key=lambda r: r["clave"]):
            for k, v in sorted(aplanar(r["metricas"]).items()):
                w.writerow((r["clave"], r["nombre"], k, texto(v)))


def comparar(raiz, revision, pares):
    """`pares` son las 148 con su registro, en el orden de la campaña."""
    ruta = REFERENCIA / f"icarus-{revision}.csv"
    icarus = {}
    for f in leer(ruta) if ruta.is_file() else []:
        icarus.setdefault(f["clave"], {})[f["metrica"]] = f["valor"]
    tesis = {f["prueba"]: f for f in leer(REFERENCIA / "tesis.csv")}
    filas, distintas, contra_tesis = [], [], []
    for p, r in pares:
        if r is None:
            continue
        mias = {k: texto(v) for k, v in aplanar(r["metricas"]).items()}
        suyas = icarus.get(r["clave"])
        cambios = None if suyas is None else [
            (k, suyas.get(k, ""), mias.get(k, "")) for k in sorted(mias.keys() | suyas.keys())
            if suyas.get(k, "") != mias.get(k, "")]
        distintas += [(r["nombre"], *c) for c in cambios or []]
        t = tesis.get(p.nombre, {})
        revisadas = [k for k in TESIS if t.get(k)]
        cambian = [k for k in revisadas if t[k] != mias.get(k, "")]
        contra_tesis += [(r["nombre"], t["lugar"], k, t[k], mias.get(k, ""), *frente(t[k], mias.get(k, "")))
                         for k in revisadas]
        filas.append(dict(
            prueba=r["nombre"], estado=r["estado"], simulador=r["simulador"], version=r["version"],
            ciclos=mias.get("kernel_cycles", ""), ciclos_icarus=(suyas or {}).get("kernel_cycles", ""),
            ciclos_tesis=t.get("kernel_cycles", ""), lugar_en_la_tesis=t.get("lugar", ""),
            salidas=mias.get("verified_outputs", ""),
            metricas_iguales_a_icarus="" if cambios is None else "sí" if not cambios else "no",
            cambia_frente_a_la_tesis="" if not revisadas else "sí" if cambian else "no",
            segundos=r["segundos"], fin=r["fin"]))
    with (raiz / "comparacion.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    columnas_tesis = ("Prueba", "Lugar", "Dato", "Tesis", "Nueva", "Diferencia", "%")
    with (raiz / "frente-a-la-tesis.csv").open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows((columnas_tesis, *contra_tesis))
    con_icarus = [f for f in filas if f["metricas_iguales_a_icarus"]]
    iguales = sum(f["metricas_iguales_a_icarus"] == "sí" for f in con_icarus)
    cambian = [c for c in contra_tesis if c[3] != c[4]]
    aprobadas = sum(f["estado"] == "PASS" for f in filas)
    versiones = sorted({f"{f['simulador']} {f['version']}" for f in filas})
    frases = [f"{aprobadas} de {len(filas)} pruebas pasan con {' y '.join(versiones)}."]
    frases.append(f"Contra Icarus: {iguales} de {len(con_icarus)} pruebas dan todas las métricas iguales."
                  if con_icarus else f"No hay referencia de Icarus para el código {revision}.")
    frases.append(f"Frente a la tesis: de {len(contra_tesis)} cifras, {len(contra_tesis) - len(cambian)} "
                  f"quedan igual y {len(cambian)} cambian.")
    congelada = abrir(raiz / "registro/congelada-E9.json")
    if congelada:
        primera = congelada["orden"][0]
        energia, tiempo = (round(primera[k], 3) for k in ("mean_energy_ratio", "mean_time_ratio"))
        frases.append(f"E9 eligió {congelada['elegida']}, con cocientes medios {energia} en energía y "
                      f"{tiempo} en tiempo. La tesis trae M2_near, 0.508 y 0.468.")
    lineas = ["# Comparación de la campaña", "", *(f"- {x}" for x in frases), ""]
    if revision != "1c81011":
        lineas += ["Este código lleva los parches y la tesis se escribió con 1c81011, así que es normal que sus "
                   "cifras cambien. Si una prueba está bien o mal lo dice su estado, no esta tabla.", ""]
    for titulo, columnas, datos in (
            ("Cifras que cambian frente a la tesis", columnas_tesis, cambian),
            ("Diferencias con Icarus", ("Prueba", "Dato", "Icarus", "Esta campaña"), distintas)):
        lineas += [f"## {titulo}", ""]
        if not datos:
            falta = datos is distintas and not con_icarus
            lineas += ["No hay referencia para este código." if falta else "Ninguna.", ""]
            continue
        lineas += ["| " + " | ".join(columnas) + " |", "|" + "---|" * len(columnas)]
        lineas += ["| " + " | ".join(map(str, d)) + " |" for d in datos[:400]]
        lineas += ([f"\nY {len(datos) - 400} más."] if len(datos) > 400 else []) + [""]
    lineas += ["## Las 148", "", "| Prueba | Estado | Ciclos | Icarus | Tesis |", "|---|---|---:|---:|---:|"]
    lineas += [f"| {f['prueba']} | {f['estado']} | {f['ciclos']} | {f['ciclos_icarus']} | {f['ciclos_tesis']} |"
               for f in filas]
    (raiz / "comparacion.md").write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return "\n".join(frases)
