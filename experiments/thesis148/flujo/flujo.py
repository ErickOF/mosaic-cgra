"""Campaña de 148 pruebas de la tesis, con un registro sellado por prueba.

Usa el corredor original del repositorio (experiments/thesis) sin cambiarle ni
una línea. Aquí solo se agrega lo que ese corredor no trae: correr una prueba
por proceso de simulación, sellar cada resultado al terminar, compilar una sola
vez por hardware y, al volver a lanzar, correr nada más lo que falta.
"""

import argparse
from collections import Counter
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import traceback
import xml.etree.ElementTree as ET

PAQUETE = Path(__file__).resolve().parents[1]
# Revisión completa y rama que la contiene. Por defecto va la de los parches. La que dio las cifras
# de la tesis no es su ancestro, porque la rama se rehízo sin la documentación.
CODIGOS = {
    "tesis": ("1c8101142039afac522da52a9ee5e0738fb0aec6", "feature-mosaic_app"),
    "parches": ("b147f883df3efb48b346e9f150c017e9f889770e", "feature-new_thesis_experiments"),
}
# La campaña de la tesis. E10 no es una corrida: queda como registro bloqueado.
EXPERIMENTOS = ("E0", "D0", "E1", "E2", "E3", "E4", "E5", "E6", "E7", "E8", "E9", "E10")
TOTAL = 148
ESQUEMA = "mosaic-vcs-148-v1"
TOPE_ERRORES = 3


class Detenido(RuntimeError):
    """Se pidió parar, o las herramientas fallan. Lo que falta queda para después."""


# ---------------------------------------------------------------- archivos

def sha(ruta):
    with Path(ruta).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def sha_json(valor):
    return hashlib.sha256(json.dumps(valor, sort_keys=True).encode()).hexdigest()


def a_disco(ruta):
    fd = os.open(ruta, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def guardar(ruta, valor):
    """Escribe aparte, baja a disco y renombra: nunca queda un archivo a medias."""
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=ruta.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(valor, f, indent=1, ensure_ascii=False, allow_nan=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, ruta)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    a_disco(ruta.parent)


def sellar(ruta, cuerpo):
    guardar(ruta, dict(sello=sha_json(cuerpo), cuerpo=cuerpo))


def abrir_sello(ruta):
    """Devuelve el contenido solo si el archivo está completo. Si no, None."""
    try:
        dato = json.loads(Path(ruta).read_text(encoding="utf-8"))
        return dato["cuerpo"] if dato["sello"] == sha_json(dato["cuerpo"]) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


# ---------------------------------------------------------------- código

def git(*orden, en, entrada=None, texto=True):
    return subprocess.run(["git", *orden], cwd=en, text=texto, input=entrada, capture_output=True, check=True).stdout


def traer_revision(revision, rama, destino):
    """Llena un repositorio vacío con la revisión pedida, sin tocar el del usuario.

    La toma del bundle del paquete. Si no hay, del repositorio donde está esta carpeta.
    Si ahí tampoco está, de su remoto origin.
    """
    bundle = PAQUETE / "codigo/mosaic.bundle"
    if bundle.is_file():
        git("fetch", "-q", str(bundle), rama, en=destino)
        return
    try:
        casa = git("rev-parse", "--show-toplevel", en=PAQUETE).strip()
    except subprocess.CalledProcessError:
        raise SystemExit(f"No encuentro el código: falta {bundle} y esta carpeta no está dentro de un repositorio git.")
    if git("rev-parse", "--is-shallow-repository", en=casa).strip() == "false":
        try:
            git("cat-file", "-e", f"{revision}^{{commit}}", en=casa)
            objetos = git("pack-objects", "-q", "--revs", "--stdout", en=casa,
                          entrada=f"{revision}\n".encode(), texto=False)
            git("index-pack", "--stdin", en=destino, entrada=objetos, texto=False)
            return
        except subprocess.CalledProcessError:
            pass
    print(f"{revision[:7]} no está en este clon. Lo traigo de origin", flush=True)
    fallas = []
    for ref in (revision, rama):
        try:
            remoto = git("remote", "get-url", "origin", en=casa).strip()
            git("fetch", "-q", "--depth", "1" if ref == revision else "1000", remoto, ref, en=destino)
            git("cat-file", "-e", f"{revision}^{{commit}}", en=destino)
            return
        except subprocess.CalledProcessError as e:
            fallas.append((e.stderr or "").strip())
    raise SystemExit(f"No pude traer {revision[:7]} ({rama}) de origin:\n{fallas[0]}\n"
                     f"Con red, corre esto en el repositorio y vuelve a lanzar:\n  git fetch origin {rama}")


def preparar_codigo(nombre):
    """Copia congelada del código que se mide, aparte del repositorio de trabajo."""
    revision, rama = CODIGOS[nombre]
    destino = PAQUETE / "codigo" / f"mosaic-{revision[:7]}"
    if not destino.exists():
        destino.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".clon-", dir=destino.parent) as tmp:
            nuevo = Path(tmp) / "r"
            git("init", "-q", str(nuevo), en=PAQUETE)
            traer_revision(revision, rama, nuevo)
            git("-c", "advice.detachedHead=false", "checkout", "-q", "--detach", revision, en=nuevo)
            nuevo.rename(destino)
    # Archivos sueltos que deje el simulador en la raíz no cuentan como cambios del código.
    # Los de src/ y experiments/ sí los ve la huella.
    (destino / ".git/info/exclude").write_text("*\n")
    cabeza = git("rev-parse", "HEAD", en=destino).strip()
    if cabeza != revision:
        raise SystemExit(f"{destino} está en {cabeza[:7]} y debe estar en {revision[:7]}. "
                         "Mueve esa carpeta a otro lado y vuelve a lanzar.")
    cambios = git("status", "--porcelain", "--untracked-files=no", en=destino).strip()
    if cambios:
        raise SystemExit(f"{destino} tiene cambios sobre {revision[:7]}:\n{cambios}\n"
                         "Mueve esa carpeta a otro lado y vuelve a lanzar.")
    return destino, cabeza


def huella_codigo(raiz):
    """Una sola huella de todo lo que decide el resultado, RTL incluido."""
    h = hashlib.sha256()
    for base in ("Makefile", "src", "experiments/thesis", "flows/synth", "flows/power"):
        base = raiz / base
        for p in [base] if base.is_file() else sorted(base.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                h.update(f"{p.relative_to(raiz)} {sha(p)}\n".encode())
    return h.hexdigest()


# ---------------------------------------------------------------- pruebas

class Prueba:
    """Una de las 148. `trabajo` es None mientras depende de la elección de E9."""

    def __init__(self, exp, variante, trabajo, etapa=1, papel="", caso="", ruta=""):
        self.exp, self.variante, self.trabajo, self.etapa = exp, variante, trabajo, etapa
        self.papel, self.caso, self.ruta = papel, caso, ruta

    @property
    def clave(self):
        from cases import digest
        return f"{self.exp}-{self.variante}-{digest(self.trabajo)[:12]}"

    @property
    def nombre(self):
        if self.trabajo is None:
            return "-".join(x for x in (self.exp, self.variante, self.caso, self.papel, self.ruta) if x)
        t = self.trabajo
        partes = [self.exp, self.variante, t["case"]["case_id"]]
        papeles = dict(characterization="caracterizacion", mapping_profile="perfil",
                       baseline_time_selected="final-tiempo", time_selected="final-tiempo",
                       energy_selected="final-energia")
        if t.get("selection_role"):
            partes += [papeles[t["selection_role"]], dict(short="corta", detour="desvio")[t["route"]]]
        else:
            if self.exp == "D0":
                partes.append(t.get("grouping") or t["policy"])
            if self.exp in ("E1", "E2"):
                partes += [f"mascara{t['activity_mask']:03b}", t["activity_pattern"]]
            if self.exp == "E4":
                partes.append(t["bank_pattern"])
            if self.exp == "E5":
                partes.append(dict(short="corta", detour="desvio")[t["route"]])
            if self.exp == "E6":
                partes.append("contadores" if t["monitor"] else "sin_contadores")
            if self.exp == "E7":
                partes.append(t["residency"])
            if self.exp == "E0":
                partes.append("bp" if t["backpressure"] else "sin_bp")
        return "-".join(partes)


def trabajo_seleccion(caso, papel, ruta="short"):
    return dict(case=caso, backpressure=False, policy="always_on", route=ruta,
                selection_role=papel, activity_mask=7, activity_profile="1")


def lista_pruebas(elegida=None, rutas=None):
    """Las 148, en el orden del corredor original.

    Las 111 de la etapa 1 se conocen de antemano. Las otras 37 son de E8 y E9 y
    las pide el propio protocolo cuando ya eligió ruta y composición.
    """
    from cases import campaign, manifest_lanes, scenarios, workload
    todas = []
    for exp in EXPERIMENTOS[:9]:
        for variante in ("H", "M") if exp in ("E0", "E1") else ("M",):
            todas += [Prueba(exp, variante, t) for t in scenarios(exp, lanes=manifest_lanes(variante))]
    base = scenarios("E5")[0]["case"]
    todas += [Prueba("E8", "M", trabajo_seleccion(base, "mapping_profile", r)) for r in ("short", "detour")]
    todas += [Prueba("E8", "M", None, 2, p, "axpy_9") for p in ("final-tiempo", "final-energia")]
    cargas = campaign()["workloads"].items()
    candidatas = [f"M{n}_{p}" for n in (2, 4, 6) for p in ("near", "far")]
    for variante in ("H", *candidatas):
        todas += [Prueba("E9", variante, trabajo_seleccion(workload(f, n), "characterization"))
                  for f, s in cargas for n in s["characterization_sizes"]]
    for familia, s in cargas:
        for n in s["reserved_sizes"]:
            caso = f"{familia}_{n}"
            for variante in ("H", "elegida"):
                todas += [Prueba("E9", variante, None, 2, "perfil", caso, r) for r in ("corta", "desvio")]
            todas.append(Prueba("E9", "H", None, 2, "final-tiempo", caso))
            todas += [Prueba("E9", "elegida", None, 2, p, caso) for p in ("final-tiempo", "final-energia")]
    assert len(todas) == TOTAL, len(todas)
    return todas


# ---------------------------------------------------------------- campaña

class Campana:
    def __init__(self, op, codigo, cabeza):
        self.op, self.codigo, self.cabeza = op, codigo, cabeza
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(codigo / "experiments/thesis"))
        import run
        import selection
        import mosaic_uvm.process
        self.run, self.selection = run, selection
        assert Path(run.ROOT) == codigo
        self.original = run.execute_batch
        self.simular = run.run_simulation
        self.local = threading.local()
        self.bitacora_lock = threading.Lock()
        self.compilar_lock = threading.Lock()
        self.candados = {}
        self.compilados = {}
        self.grupos_listos = set()
        # E8 y E9 abren sus propios hilos. Este cupo es el que limita las licencias.
        self.cupo = threading.BoundedSemaphore(op.trabajos)
        self.parar = threading.Event()
        self.motivo = None
        self.errores_seguidos = 0
        self.args = argparse.Namespace(
            sim=op.sim, sim_bin_dir=run.simulator_bin_dir(op.sim, op.bin), make=op.make,
            compile_args=op.compile_args, sim_args=op.sim_args, jobs=op.trabajos, all=False,
            experiment=list(EXPERIMENTOS), variant=None, case=None, component_activity=False,
            power_request=None, supply_delay=None, power_stagger=None, batch=None,
            estimate_model=codigo / "experiments/thesis/estimate.example.toml", tool_timeout=300)
        # El corredor original escribe un latido por proceso. Aquí va a la bitácora.
        run.print = selection.print = mosaic_uvm.process.print = self.detalle
        registrado = run.run_logged

        def con_limite(orden, log, **k):
            k.setdefault("interval", 60)
            k.setdefault("timeout", op.limite_min * 60 if op.limite_min else None)
            return registrado(orden, log, **k)
        run.run_logged = con_limite
        run.run_simulation = self.simular_compilado
        run.execute_batch = self.lote

    # ------------------------------------------------------------ identidad

    def identificar(self):
        """Versión de todo lo que decide un resultado. Si cambia, es otra campaña."""
        try:
            info = self.run.simulator_info(self.args)
        except (FileNotFoundError, subprocess.TimeoutExpired) as e:
            raise SystemExit(f"No encuentro o no responde el simulador ({self.op.sim}): {e}\n"
                             "Revisa VCS_HOME, VCS_BIN_DIR o el PATH.")
        self.version = self.version_de(info)
        if not self.version:
            raise SystemExit("El simulador no dijo su versión. Esto respondió:\n" + info["version"][:2000])
        import cocotb
        import pyuvm
        from importlib.metadata import version
        self.origen = self.run.provenance()
        self.huella = huella_codigo(self.codigo)
        self.identidad = dict(
            esquema=ESQUEMA, simulador=self.op.sim, version=self.version, codigo=self.cabeza,
            huella_codigo=self.huella, python=platform.python_version(),
            cocotb=version("cocotb"), pyuvm=version("pyuvm"),
            compile_args=self.op.compile_args, sim_args=self.op.sim_args)
        limpio = re.sub(r"[^A-Za-z0-9._-]+", "_", self.version)[:40]
        self.raiz = carpeta_corridas(self.op) / (
            f"{self.op.sim}-{limpio}-{self.cabeza[:7]}-{sha_json(self.identidad)[:8]}")
        self.registro = self.raiz / "registro"
        self.registro.mkdir(parents=True, exist_ok=True)
        ficha = self.raiz / "campana.json"
        if abrir_sello(ficha) is None:
            sellar(ficha, dict(identidad=self.identidad, simulador=info, creada=ahora(),
                               maquina=platform.node(), sistema=platform.platform()))

    def version_de(self, info):
        if self.op.sim == "vcs" and info.get("version_id"):
            return info["version_id"]
        if self.op.sim == "vcs":
            return None
        lineas = [l.strip() for l in (info.get("version") or "").splitlines() if l.strip()]
        return lineas[0] if lineas else None

    # ------------------------------------------------------------ mensajes

    def detalle(self, *partes, **_):
        self.escribir("detalle.log", " ".join(map(str, partes)))

    def decir(self, texto):
        self.escribir("corrida.log", texto)
        try:
            print(texto, flush=True)
        except OSError:
            # Se cerró la terminal o el programa que leía la salida. La campaña sigue y queda el log.
            sys.stdout = open(os.devnull, "w")

    def escribir(self, nombre, texto):
        with self.bitacora_lock, (self.raiz / nombre).open("a", encoding="utf-8") as f:
            f.write(f"{ahora()} {texto}\n")

    # ------------------------------------------------------------ registro

    def leer(self, clave, a_fondo=True):
        """Un registro cuenta solo si está completo, es de esta campaña y su evidencia no cambió."""
        cuerpo = abrir_sello(self.registro / f"{clave}.json")
        if cuerpo is None or cuerpo.get("identidad") != self.identidad:
            return None
        if a_fondo:
            for nombre, esperado in cuerpo["archivos"].items():
                ruta = self.raiz / nombre
                if not ruta.is_file() or sha(ruta) != esperado:
                    self.decir(f"  {cuerpo['nombre']}: la evidencia {nombre} falta o cambió, se repite")
                    return None
        return cuerpo

    # ------------------------------------------------------------ hardware

    def hardware(self, prueba):
        """Exporta el RTL y lo compila una sola vez por hardware distinto."""
        t = prueba.trabajo
        opciones = dict(power=prueba.exp == "D0", activity_mask=t.get("activity_mask"))
        arquitectura = self.run.architecture(prueba.variante)
        with self.compilar_lock:
            bundle, registro = self.run.generate(arquitectura, self.raiz / "bundles", **opciones)
            candado = self.candados.setdefault(registro["build_id"], threading.Lock())
        return bundle, registro["build_id"], candado

    def revisar_bundles(self):
        """Un corte pudo dejar un RTL exportado a medias. Se aparta y se exporta igual otra vez."""
        from flavor.generate import verify_bundle
        base = self.raiz / "bundles"
        for d in [*base.glob("thesis_*/*"), *base.glob("base/*/*")]:
            if not d.is_dir() or d.name.startswith("."):
                continue
            try:
                verify_bundle(d)
            except (ValueError, KeyError, OSError) as e:
                aparte = self.raiz / "danados" / f"{d.parent.name}-{d.name[:12]}-{time.time_ns()}"
                aparte.parent.mkdir(exist_ok=True)
                d.rename(aparte)
                self.decir(f"  {d.parent.name}: el RTL exportado está incompleto ({e}), lo exporto de nuevo")
        vistos = set()
        for r in self.hechas.values():
            t = r["fila"]["controls"]
            grupo = r["experimento"] == "D0", r["variante"], t.get("activity_mask")
            if grupo not in vistos:
                vistos.add(grupo)
                self.hardware(Prueba(r["experimento"], r["variante"], t))

    def ejecutable(self, carpeta):
        return carpeta / ("simv" if self.op.sim == "vcs" else "sim.vvp")

    def compilar(self, bundle, build_id, candado):
        with candado:
            if build_id in self.compilados:
                return self.compilados[build_id]
            sello = self.raiz / "compilados" / f"{build_id[:16]}.json"
            previo = abrir_sello(sello)
            if previo and previo["identidad"] == self.identidad and previo["build_id"] == build_id:
                carpeta = self.raiz / previo["carpeta"]
                if all((carpeta / n).is_file() and sha(carpeta / n) == h for n, h in previo["archivos"].items()):
                    self.compilados[build_id] = carpeta
                    return carpeta
            sello.parent.mkdir(parents=True, exist_ok=True)
            carpeta = Path(tempfile.mkdtemp(prefix=f"{build_id[:16]}-", dir=sello.parent))
            inicio = time.monotonic()
            nombre = json.loads((bundle / "manifest.json").read_text())["descriptor"].get("name", bundle.parent.name)
            self.decir(f"Compilando {bundle.parent.name} ({build_id[:8]})")
            fuentes = " ".join(str(bundle / p) for p in (bundle / "sources.f").read_text().splitlines())
            hecho, log, _, _ = self.simular(
                self.args, self.codigo, self.codigo / "experiments/thesis/validation", "cluster",
                "test_thesis", "ThesisTest", carpeta, fuentes,
                environment=dict(THESIS_SEED="0", THESIS_OUTPUT=str(carpeta)),
                target=str(self.ejecutable(carpeta)), make_variables=dict(_COCOTB_RUN="1"),
                process_runner=lambda orden, log, **k: self.run.run_logged(
                    orden, log, stage=f"compila {nombre}", stream=False, **k))
            if self.parar.is_set():
                raise Detenido("se pidió parar")
            if hecho.returncode or not self.ejecutable(carpeta).is_file():
                raise RuntimeError(f"{self.causa(log, 'no compiló')}, ver {log}\n{cola(log)}")
            os.sync()
            archivos = [self.ejecutable(carpeta), log, *sorted(carpeta.glob("simv.daidir/**/*.so"))]
            sellar(sello, dict(identidad=self.identidad, build_id=build_id, carpeta=str(carpeta.relative_to(self.raiz)),
                               segundos=round(time.monotonic() - inicio, 1), fecha=ahora(),
                               archivos={str(a.relative_to(carpeta)): sha(a) for a in archivos}))
            self.compilados[build_id] = carpeta
            self.decir(f"Compilado {bundle.parent.name} ({build_id[:8]}) en {time.monotonic() - inicio:.0f} s")
            return carpeta

    def simular_compilado(self, args, root, test_dir, top, module, test_class, build, sources, **k):
        """Lo llama el corredor original. Usa el ejecutable ya compilado y sellado."""
        # Sin fuentes ni dependencias, make no puede decidir que hay que recompilar.
        return self.simular(args, root, test_dir, top, module, test_class, build, "",
                            make_variables=dict(SIM_BUILD=str(self.local.compilado), CUSTOM_COMPILE_DEPS=""), **k)

    # ------------------------------------------------------------ una prueba

    def correr_una(self, prueba):
        """Devuelve el registro sellado, o lanza una excepción si no hubo resultado."""
        clave, nombre = prueba.clave, prueba.nombre
        bundle, build_id, candado = self.hardware(prueba)
        self.local.compilado = self.compilar(bundle, build_id, candado)
        if self.parar.is_set():
            raise Detenido("se pidió parar")
        inicio = ahora()
        informes, paso = self.original(self.args, self.raiz, prueba.exp, prueba.variante,
                                       [prueba.trabajo], self.origen)
        if self.parar.is_set():
            raise Detenido("se pidió parar")
        ruta, fila = informes[0]
        log = fila["artifacts"].get("log")
        estado, motivo = self.juzgar(fila, paso)
        if estado is None:
            raise RuntimeError(f"{self.causa(log, motivo)}, ver {log}\n{cola(log)}" if log else motivo)
        suite = Path(fila["artifacts"]["functional"]).parent.parent
        herramienta = json.loads((suite / "tool.json").read_text())
        if self.version_de(herramienta) != self.version:
            raise Detenido(f"el simulador cambió de {self.version} a {self.version_de(herramienta)}")
        if huella_codigo(self.codigo) != self.huella:
            raise Detenido(f"el código de {self.codigo} cambió durante la campaña")
        # El log de compilación va con la evidencia de cada prueba que usó ese ejecutable.
        fila["artifacts"]["process_compile"] = str(shutil.copyfile(
            self.local.compilado / "simulation.log", suite / "compilacion.log"))
        fila["artifact_sha256"]["process_compile"] = sha(fila["artifacts"]["process_compile"])
        if estado == "PASS":
            # La misma revisión de evidencia que hace el exportador, antes de darla por buena.
            with tempfile.TemporaryDirectory(prefix=".revision-", dir=self.raiz) as tmp:
                self.run.save(Path(tmp) / "runs" / prueba.exp / clave / "summary.json", fila)
                revisada = self.run.collect(tmp)[0]
            if revisada["rtl_status"] != "PASS":
                estado, motivo = "FALLIDA", f"la evidencia no pasó la revisión: {revisada['reason']}"
                fila["status"]["rtl"], fila["reason"] = "FAIL", motivo
        archivos = {}
        for a in sorted(p for p in suite.rglob("*") if p.is_file()):
            a_disco(a)
            archivos[str(a.relative_to(self.raiz))] = sha(a)
        crudo = json.loads(Path(fila["artifacts"]["functional"]).read_text())
        cuerpo = dict(
            identidad=self.identidad, nombre=nombre, clave=clave, estado=estado, motivo=motivo,
            experimento=prueba.exp, variante=prueba.variante, simulador=self.op.sim, version=self.version,
            inicio=inicio, fin=ahora(), segundos=round(fila["wall_time_s"], 1), maquina=platform.node(),
            build_id=build_id, log=str(Path(log).relative_to(self.raiz)), metricas=crudo["metrics"],
            fila=fila, archivos=archivos)
        anterior = self.registro / f"{clave}.json"
        if anterior.exists():
            historial = self.registro / "historial"
            historial.mkdir(exist_ok=True)
            anterior.rename(historial / f"{clave}-{time.strftime('%Y%m%d-%H%M%S')}.json")
        sellar(anterior, cuerpo)
        (self.registro / "errores" / f"{clave}.json").unlink(missing_ok=True)
        return cuerpo

    def causa(self, log, motivo):
        from mosaic_uvm.regression import license_unavailable
        try:
            return motivo + (" por falta de licencia" if license_unavailable(
                Path(log).read_text(errors="replace")) else "")
        except OSError:
            return motivo

    def juzgar(self, fila, paso):
        """PASS, FALLIDA (corrió completa y el resultado está mal) o None (no terminó)."""
        datos = fila["artifacts"]
        if fila["status"]["rtl"] == "BLOCKED":
            return None, "la herramienta no respondió: " + str(fila.get("reason"))[:300]
        if "functional" not in datos:
            return None, "la simulación se cerró sin dar resultado"
        try:
            crudo = json.loads(Path(datos["functional"]).read_text())
            json.loads(Path(datos["trace"]).read_text())
            casos = ET.parse(datos["xml"]).findall(".//testcase")
            proceso = json.loads(Path(datos["process_status"]).read_text())
        except (OSError, ValueError, KeyError, ET.ParseError) as e:
            return None, f"la simulación se cortó y dejó archivos incompletos ({e})"
        if proceso.get("state") != "EXITED" or (proceso.get("returncode") or 0) < 0 or len(casos) != 1:
            return None, "la simulación se cortó antes de terminar"
        # Si el simulador se cierra solo (licencia, señal, memoria), cocotb lo anota como falla
        # de la prueba. No lo es: hay que repetirla.
        if b"ended prematurely" in Path(datos["log"]).read_bytes() + Path(datos["xml"]).read_bytes():
            return None, "el simulador se cerró antes de terminar"
        falla = any(casos[0].find(x) is not None for x in ("failure", "error"))
        if paso and crudo["status"] == "PASS" and not falla:
            return "PASS", ""
        if crudo["status"] == "FAIL" and falla:
            return "FALLIDA", f"falló en la fase {crudo.get('phase')}, ver el log"
        return None, "resultado inconsistente: " + str(fila.get("reason"))[:300]

    # ------------------------------------------------------------ reparto

    def tomar(self, pruebas, hechas):
        """Corre una lista con varios trabajadores. Devuelve clave -> registro."""
        faltan = [p for p in pruebas if p.clave not in hechas]
        cond = threading.Condition()
        listos, en_curso = self.grupos_listos, set()
        grupo = {p.clave: (p.exp == "D0", p.variante, p.trabajo.get("activity_mask")) for p in faltan}

        def siguiente():
            # Primero lo que ya está compilado, para no tener a todos esperando un compilador.
            for lista in (lambda g: g in listos, lambda g: g not in en_curso):
                for i, p in enumerate(faltan):
                    if lista(grupo[p.clave]):
                        return faltan.pop(i)
            return None

        def trabajador():
            while True:
                with cond:
                    while True:
                        if self.parar.is_set() or not faltan:
                            return
                        prueba = siguiente()
                        if prueba:
                            break
                        cond.wait(1)
                    g = grupo[prueba.clave]
                    if g not in listos:
                        en_curso.add(g)
                try:
                    with self.cupo:
                        if g not in listos:
                            bundle, build_id, candado = self.hardware(prueba)
                            self.compilar(bundle, build_id, candado)
                            with cond:
                                listos.add(g)
                                cond.notify_all()
                        r = self.correr_una(prueba)
                    with cond:
                        self.errores_seguidos = 0
                        hechas[prueba.clave] = r
                        self.cuenta(r)
                except Detenido as e:
                    self.detener(str(e))
                except Exception as e:
                    self.detalle(traceback.format_exc())
                    if self.parar.is_set():
                        return
                    texto = str(e) if type(e) is RuntimeError else f"{type(e).__name__}: {e}"
                    guardar(self.registro / "errores" / f"{prueba.clave}.json",
                            dict(nombre=prueba.nombre, clave=prueba.clave, fecha=ahora(), error=texto[:6000]))
                    self.decir(f"SIN RESULTADO  {prueba.nombre}: {texto[:700]}")
                    with cond:
                        self.errores_seguidos += 1
                        seguidos = self.errores_seguidos
                    if seguidos >= TOPE_ERRORES:
                        self.detener(f"{seguidos} pruebas seguidas sin resultado, parece un problema de la "
                                     "herramienta o la licencia")
                finally:
                    with cond:
                        en_curso.discard(g)
                        cond.notify_all()

        hilos = [threading.Thread(target=trabajador, daemon=True)
                 for _ in range(min(self.op.trabajos, max(1, len(faltan))))]
        for h in hilos:
            h.start()
        for h in hilos:
            while h.is_alive():
                h.join(0.5)
        return hechas

    def cuenta(self, r):
        n = sum(1 for h in self.hechas.values() if h["estado"] == "PASS")
        ciclos = r["metricas"].get("kernel_cycles")
        self.decir(f"[{n:3d}/{TOTAL}] {r['estado']:7s} {r['nombre']}  {ciclos if ciclos is not None else '-'} ciclos"
                   f"  {r['segundos']:.0f} s" + (f"  {r['motivo']}" if r["motivo"] else ""))

    def detener(self, motivo):
        if not self.parar.is_set():
            self.motivo = motivo
            self.parar.set()
        matar_hijos()

    def vigilar(self):
        """Una simulación puede arrancar justo cuando se pide parar. Se insiste hasta cerrar todas."""
        self.parar.wait()
        while True:
            matar_hijos()
            time.sleep(0.5)

    # ------------------------------------------------------------ protocolo

    def lote(self, args, output, experimento, variante, trabajos, origen, *, activity=False):
        """Sustituye a execute_batch: entrega lo sellado y corre lo que falte."""
        pruebas = [Prueba(experimento, variante, t, 2) for t in trabajos]
        if experimento == "E9" and trabajos[0]["selection_role"] != "characterization":
            self.revisar_congelada()
        with self.lote_lock:
            nuevas = [p for p in pruebas if p.clave not in self.hechas]
        if nuevas:
            self.tomar(nuevas, self.hechas)
        informes = []
        for p in pruebas:
            r = self.hechas.get(p.clave)
            if r is None:
                raise Detenido(self.motivo or f"falta {p.nombre}")
            fila = json.loads(json.dumps(r["fila"]))
            ruta = output / "runs" / experimento / (
                f"{variante}_{p.trabajo['case']['case_id']}_{self.run.digest(p.trabajo)[:12]}")
            self.run.save(ruta / "summary.json", fila)
            informes.append((ruta, fila))
        self.local.reloj = getattr(self.local, "reloj", 0) + sum(f["wall_time_s"] for _, f in informes)
        return informes, all(self.hechas[p.clave]["estado"] == "PASS" for p in pruebas)

    def revisar_congelada(self):
        """La composición se congela una vez. Al retomar tiene que salir la misma."""
        with self.lote_lock:
            if self.congelada_vista:
                return
            intento = max((self.raiz / "selections/E9").glob("attempt-*/frozen-selection.json"),
                          key=lambda p: p.stat().st_mtime_ns)
            nueva = json.loads(intento.read_text())
            nueva = dict(elegida=nueva["selected"], orden=nueva["ranking"])
            sello = self.registro / "congelada-E9.json"
            previa = abrir_sello(sello)
            if previa is None:
                sellar(sello, dict(nueva, fecha=ahora(), archivo=str(intento.relative_to(self.raiz))))
                self.decir(f"E9 congeló la composición {nueva['elegida']} antes de las cargas reservadas")
            elif {k: previa[k] for k in nueva} != nueva:
                raise Detenido(f"E9 había congelado {previa['elegida']} y ahora sale otra clasificación")
            self.congelada_vista = True

    # ------------------------------------------------------------ todo

    def correr(self):
        self.lote_lock = threading.RLock()
        self.congelada_vista = False
        candado = (self.raiz / ".candado").open("a+")
        try:
            fcntl.flock(candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Esta campaña ya está corriendo. Mira el avance con: ./correr.sh estado")
        huerfanos(self.raiz)
        threading.Thread(target=self.vigilar, daemon=True).start()
        for s in (signal.SIGINT, signal.SIGTERM):
            signal.signal(s, lambda n, _: self.detener("se pidió parar"))
        if not self.op.fondo_hijo:
            signal.signal(signal.SIGHUP, lambda n, _: self.detener("se cerró la terminal"))
        self.decir(f"Simulador {self.op.sim} {self.version} | código {self.cabeza[:7]} | "
                   f"{self.op.trabajos} a la vez | {self.raiz}")
        libre = shutil.disk_usage(self.raiz).free / 1e9
        if libre < 10:
            self.decir(f"Aviso: solo quedan {libre:.1f} GB libres en el disco de la campaña")
        pruebas = lista_pruebas()
        self.hechas = {}
        for archivo in sorted(self.registro.glob("*-*-*.json")):
            r = self.leer(archivo.stem)
            if r and not (r["estado"] == "FALLIDA" and self.op.repetir_fallidas):
                self.hechas[r["clave"]] = r
        self.revisar_bundles()
        cuenta = Counter(r["estado"] for r in self.hechas.values())
        faltan = TOTAL - len(self.hechas)
        self.decir(f"Ya hechas {cuenta['PASS']}, fallidas {cuenta['FALLIDA']}, faltan {faltan}")
        if not faltan and not cuenta["FALLIDA"] and abrir_sello(self.raiz / "terminada.json"):
            self.decir("No falta nada. " + abrir_sello(self.raiz / "terminada.json")["mensaje"])
            return 0
        self.tomar([p for p in pruebas if p.etapa == 1], self.hechas)
        if not self.parar.is_set() and all(p.clave in self.hechas for p in pruebas if p.etapa == 1):
            self.selection.time = Reloj(self.local)
            self.decir("Segunda parte: E8 y E9 eligen ruta y composición con lo ya guardado. "
                       "Puede pasar unos minutos sin avanzar mientras vuelve a revisar la evidencia")
            try:
                self.run.run(self.args, self.raiz)
            except Detenido as e:
                self.detener(str(e))
        cuenta = Counter(r["estado"] for r in self.hechas.values())
        if self.parar.is_set():
            self.decir(f"Detenida: {self.motivo}")
        if cuenta["PASS"] == TOTAL and not self.parar.is_set():
            return self.cerrar()
        if cuenta["FALLIDA"] and not self.parar.is_set() and sum(cuenta.values()) < TOTAL:
            self.decir("Las que faltan son de E8 o E9 y dependen de una fallida, no pueden correr hasta que pase.")
        if self.hechas:
            import comparar
            comparar.comparar(self.raiz, self.cabeza[:7], asignar(pruebas, self.hechas))
        self.decir(f"Hechas {cuenta['PASS']}, fallidas {cuenta['FALLIDA']}, "
                   f"faltan {TOTAL - sum(cuenta.values())}. "
                   "Para seguir, lanza otra vez el mismo comando."
                   + (" Para repetir las fallidas agrega --repetir-fallidas." if cuenta["FALLIDA"] else ""))
        return 1

    def cerrar(self):
        import comparar
        import publication
        self.decir("Las 148 pasaron. Exportando la evidencia")
        exportado = publication.export(self.raiz, self.raiz / "publication", self.args.estimate_model)
        # La última palabra la tiene el exportador, que vuelve a revisar toda la evidencia.
        malas = [f for f in json.loads((exportado / "records.json").read_text())["records"]
                 if f["experiment"] != "E10" and (f["rtl_status"], f["simulator"], f["simulator_version"])
                 != ("PASS", self.op.sim, self.version)]
        if malas:
            self.decir(f"El exportador no aceptó {len(malas)} pruebas, la campaña no se da por terminada:")
            for f in malas[:20]:
                self.decir(f"  {f['experiment']}-{f['variant']}-{f['case_id']}: {f['reason']}")
            return 1
        resumen = comparar.comparar(self.raiz, self.cabeza[:7], asignar(lista_pruebas(), self.hechas))
        entrega = carpeta_corridas(self.op) / f"entrega-{self.raiz.name}.tar.gz"
        tmp = entrega.with_name("." + entrega.name + ".tmp")
        with tarfile.open(tmp, "w:gz", compresslevel=6) as t:
            for p in (exportado, self.raiz / "comparacion.md", self.raiz / "comparacion.csv",
                      self.raiz / "frente-a-la-tesis.csv",
                      self.raiz / "campana.json", self.raiz / "registro", self.raiz / "corrida.log",
                      self.raiz / "thesis-summary.md"):
                t.add(p, f"{self.raiz.name}/{p.relative_to(self.raiz)}",
                      filter=lambda i: None if Path(i.name).name.startswith(".") else i)
        a_disco(tmp)
        tmp.replace(entrega)
        mensaje = f"{resumen}\nArchivo para traer: {entrega}"
        sellar(self.raiz / "terminada.json", dict(fecha=ahora(), exportado=str(exportado.relative_to(self.raiz)),
                                                  mensaje=mensaje))
        self.decir(mensaje)
        return 0


class Reloj:
    """Reloj de la búsqueda de E8 y E9: suma lo que tardó cada prueba.

    Con el reloj de pared, una campaña retomada registraría búsquedas de cero
    segundos, porque sus pruebas ya estaban guardadas.
    """

    def __init__(self, local):
        self.local = local

    def monotonic(self):
        return getattr(self.local, "reloj", 0)

    def __getattr__(self, nombre):
        return getattr(time, nombre)


# ---------------------------------------------------------------- procesos

def ahora():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def cola(ruta, lineas=12):
    try:
        with Path(ruta).open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 20000))
            return "\n".join(l[:300] for l in f.read().decode(errors="replace").splitlines()[-lineas:])
    except OSError:
        return ""


def procesos():
    for p in Path("/proc").glob("[0-9]*"):
        try:
            campos = (p / "stat").read_text().rsplit(")", 1)[1].split()
            yield int(p.name), int(campos[1]), int(campos[2])
        except (OSError, IndexError, ValueError):
            continue


def matar_hijos():
    for pid, padre, grupo in list(procesos()):
        if padre == os.getpid() and grupo == pid:
            try:
                os.killpg(grupo, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def huerfanos(raiz):
    """Si el lanzador murió de golpe, sus simulaciones pueden seguir vivas y ocupar licencias."""
    marca = f"THESIS_OUTPUT={raiz}/".encode()
    for pid, _, _ in list(procesos()):
        try:
            if pid != os.getpid() and marca in Path(f"/proc/{pid}/environ").read_bytes():
                os.kill(pid, signal.SIGKILL)
                print(f"Cerré una simulación huérfana de esta campaña (proceso {pid})", flush=True)
        except (OSError, PermissionError):
            continue


# ---------------------------------------------------------------- estado

def carpeta_corridas(op):
    return Path(op.salida).resolve()


def avisar_otras(op):
    """Una campaña de otro código no se mezcla ni se toca, pero conviene saber que quedó a medias."""
    for ficha in sorted(carpeta_corridas(op).glob("*/campana.json")):
        ident = (abrir_sello(ficha) or {}).get("identidad")
        if not ident or ident["codigo"] == CODIGOS[op.codigo][0] or ident["simulador"] != op.sim:
            continue
        if abrir_sello(ficha.with_name("terminada.json")):
            continue
        otro = next((n for n, (rev, _) in CODIGOS.items() if rev == ident["codigo"]), None)
        print(f"Aviso: esta campaña mide {CODIGOS[op.codigo][0][:7]}. Queda aparte, sin terminar, una de "
              f"{ident['codigo'][:7]}" + (f", que se sigue con --codigo {otro}" if otro else ""), flush=True)


def estado(op):
    """No necesita VCS ni licencia. Se puede correr mientras la campaña avanza."""
    carpetas = sorted(c for c in carpeta_corridas(op).glob("*") if (c / "campana.json").is_file())
    if not carpetas:
        print("Todavía no hay ninguna campaña.")
        return 0
    preparado = None
    for raiz in carpetas:
        ficha = abrir_sello(raiz / "campana.json")
        if ficha is None:
            print(f"{raiz.name}: campana.json está dañado")
            continue
        ident = ficha["identidad"]
        nombre = next((n for n, (r, _) in CODIGOS.items() if ident["codigo"].startswith(r)), None)
        if preparado is None:
            codigo, _ = preparar_codigo(nombre)
            sys.dont_write_bytecode = True
            sys.path.insert(0, str(codigo / "experiments/thesis"))
            preparado = lista_pruebas()
        hechas = {}
        for archivo in (raiz / "registro").glob("*-*-*.json"):
            r = abrir_sello(archivo)
            if r and r.get("identidad") == ident and all((raiz / a).is_file() for a in r["archivos"]):
                hechas[r["clave"]] = r
        corriendo = False
        try:
            with (raiz / ".candado").open("a+") as c:
                fcntl.flock(c, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            corriendo = True
        except OSError:
            pass
        print(f"\n{raiz.name}\n  {ident['simulador']} {ident['version']} | código {ident['codigo'][:7]} | "
              + ("corriendo ahora" if corriendo else "detenida"))
        imprimir_estado(preparado, hechas, raiz, op.detalle)
        fin = abrir_sello(raiz / "terminada.json")
        if fin and sum(r["estado"] == "PASS" for r in hechas.values()) == TOTAL:
            print("  " + fin["mensaje"].replace("\n", "\n  "))
    return 0


def asignar(pruebas, hechas):
    """Empareja las 148 con sus registros, también las que E8 y E9 deciden en el camino."""
    libres = dict(hechas)
    salida = []
    for p in pruebas:
        if p.trabajo is not None:
            salida.append((p, libres.pop(p.clave, None)))
            continue
        hallada = None
        for clave, r in libres.items():
            partes = r["nombre"].split("-")
            if (r["experimento"] == p.exp and partes[2] == p.caso
                    and (r["variante"] == p.variante or p.variante == "elegida" and r["variante"] != "H")
                    and "-".join(partes[3:-1]) == p.papel and (not p.ruta or partes[-1] == p.ruta)):
                hallada = clave
                break
        salida.append((p, libres.pop(hallada) if hallada else None))
    return salida


def imprimir_estado(pruebas, hechas, raiz, detalle):
    pares = asignar(pruebas, hechas)
    errores = {}
    for a in (raiz / "registro/errores").glob("*.json"):
        try:
            e = json.loads(a.read_text())
            errores[e["clave"]] = e
        except (OSError, ValueError, KeyError):
            continue
    total = Counter()
    print(f"  {'':5s}{'hechas':>8s}{'fallidas':>10s}{'faltan':>8s}")
    for exp in EXPERIMENTOS[:-1]:
        c = Counter((r or {}).get("estado", "falta") for p, r in pares if p.exp == exp)
        total += c
        print(f"  {exp:5s}{c['PASS']:8d}{c['FALLIDA']:10d}{c['falta']:8d}")
    print(f"  {'Total':5s}{total['PASS']:8d}{total['FALLIDA']:10d}{total['falta']:8d}")
    for p, r in pares:
        if r and r["estado"] == "FALLIDA":
            print(f"  FALLIDA  {r['nombre']}: {r['motivo']}\n           {raiz / r['log']}")
        elif r is None and p.trabajo is not None and p.clave in errores:
            print(f"  FALTA    {p.nombre}: último intento sin resultado, "
                  f"{errores[p.clave]['error'].splitlines()[0][:200]}")
        elif detalle:
            print(f"  {'hecha' if r else 'FALTA':8s} {r['nombre'] if r else p.nombre}"
                  + (f"  {r['metricas'].get('kernel_cycles')} ciclos  {r['fin']}" if r else ""))


# ---------------------------------------------------------------- entrada

def main():
    p = argparse.ArgumentParser(prog="correr.sh", description="148 corridas de la tesis, retomables")
    p.add_argument("orden", nargs="?", choices=("correr", "estado"), default="correr")
    p.add_argument("-j", "--trabajos", type=int, default=1, help="simulaciones a la vez, una licencia cada una")
    p.add_argument("--fondo", action="store_true", help="sigue aunque cierres la sesión")
    p.add_argument("--fondo-hijo", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--repetir-fallidas", action="store_true")
    p.add_argument("--detalle", action="store_true", help="con estado: lista las 148 una por una")
    p.add_argument("--codigo", choices=CODIGOS, default="parches",
                   help="parches mide b147f88, tesis mide 1c81011")
    p.add_argument("--sim", choices=("vcs", "icarus"), default="vcs")
    p.add_argument("--bin", type=Path, help="carpeta del ejecutable vcs, si no está en VCS_HOME ni en el PATH")
    p.add_argument("--salida", default=str(PAQUETE / "corridas"))
    p.add_argument("--limite-min", type=float, default=240, help="minutos máximos por prueba, 0 sin límite")
    p.add_argument("--compile-args", default="")
    p.add_argument("--sim-args", default="")
    p.add_argument("--make", default="make")
    op = p.parse_args()
    if re.search(r"\s", f"{PAQUETE}{Path(op.salida).resolve()}"):
        p.error("make no acepta rutas con espacios. Mueve el paquete a una ruta sin espacios.")
    if not 1 <= op.trabajos <= 64:
        p.error("--trabajos va de 1 a 64")
    if op.orden == "estado":
        return estado(op)
    if not op.fondo_hijo:
        avisar_otras(op)
    if op.fondo:
        carpeta_corridas(op).mkdir(parents=True, exist_ok=True)
        consola = carpeta_corridas(op) / "consola.log"
        orden = [sys.executable, "-u", str(Path(__file__).resolve()),
                 *[a for a in sys.argv[1:] if a != "--fondo"], "--fondo-hijo"]
        with consola.open("ab") as f:
            hijo = subprocess.Popen(orden, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                    start_new_session=True)
        time.sleep(3)
        if hijo.poll() not in (None, 0):
            print("No arrancó:\n" + cola(consola))
            return hijo.returncode
        print(f"Corriendo en segundo plano (proceso {hijo.pid}). Puedes cerrar la sesión.\n"
              f"Avance:  ./correr.sh estado\nSalida:  {consola}\nParar:   kill {hijo.pid}")
        return 0
    if op.fondo_hijo:
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
    codigo, cabeza = preparar_codigo(op.codigo)
    campana = Campana(op, codigo, cabeza)
    campana.identificar()
    return campana.correr()


if __name__ == "__main__":
    sys.exit(main())
