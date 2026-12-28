#!/usr/bin/env bash
# Lanza o retoma las 148 corridas de la tesis. ./correr.sh --help dice cómo.
set -euo pipefail
aqui=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ayuda() {
    cat <<'TXT'
Repite las 148 corridas de la tesis y guarda cada una al terminar.

  ./correr.sh --fondo -j 2     lanza, y también retoma: corre solo las que faltan
  ./correr.sh estado           hechas, fallidas y faltantes, sin usar licencia
  ./correr.sh estado --detalle las 148 una por una

Opciones al lanzar
  --fondo              sigue aunque cierres la sesión
  -j N                 simulaciones a la vez, una licencia cada una (por defecto 1)
  --repetir-fallidas   repite también las que corrieron completas y salieron mal
  --codigo tesis       mide 1c81011, el que dio las cifras de la tesis, en otra campaña
  --sim icarus         usa Icarus en vez de VCS, en otra campaña
  --bin CARPETA        carpeta del ejecutable vcs, si no está en VCS_HOME ni en el PATH
  --limite-min N       minutos máximos por prueba (240), 0 sin límite
  --salida CARPETA     dónde dejar las campañas (por defecto corridas/)

Qué necesita
  VCS con licencia, git, make, unos 10 GB libres y un Python con cocotb 2.1.0 y pyuvm 5.0.0.
  Usa el .venv del repositorio (make setup) o el que indiques en PYTHON.

Qué código mide
  b147f88, el de esta rama con todos los parches, fijo aunque la rama avance.
  Lo saca de este mismo repositorio a codigo/, y si no está ahí lo trae de origin.

Qué queda
  Al completar las 148 se crea corridas/entrega-vcs-*.tar.gz con la exportación de siempre,
  el registro de cada prueba y comparacion.md, con cada cifra que cambia: la de la tesis,
  la nueva y la diferencia. Con los parches es normal que cambien, no es una falla.
  Una prueba cortada, o sin licencia, cuenta como faltante. Una fallida se guarda con su log.
  Tras 3 pruebas seguidas sin resultado la campaña se detiene, porque suele ser la licencia.
TXT
}
for a in "$@"; do case $a in -h|--help) ayuda; exit 0 ;; esac; done
python=${PYTHON:-}
# Recuerda el Python del primer lanzamiento, para no tener que indicarlo en cada sesión.
if [ -z "$python" ] && [ -s "$aqui/.python" ]; then python=$(cat "$aqui/.python"); fi
if [ -z "$python" ]; then
    for p in "$aqui/../../.venv/bin/python" "${VIRTUAL_ENV:-/no}/bin/python" python3.12 python3; do
        if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import cocotb, pyuvm' 2>/dev/null; then python=$p; break; fi
    done
fi
if [ -z "$python" ]; then
    echo "No encuentro un Python con cocotb y pyuvm. Corre make setup en el repositorio, o indícalo así:" >&2
    echo "  PYTHON=/ruta/al/python ./correr.sh" >&2
    exit 2
fi
"$python" - <<'PY' || exit 2
import importlib.metadata as m, sys
if sys.version_info < (3, 11):
    sys.exit("Hace falta Python 3.11 o más nuevo")
for nombre, version in (("cocotb", "2.1.0"), ("pyuvm", "5.0.0")):
    if m.version(nombre) != version:
        sys.exit(f"Hace falta {nombre} {version} y este Python tiene {m.version(nombre)}")
PY
command -v "$python" > "$aqui/.python" 2>/dev/null || true
exec "$python" -B -u "$aqui/flujo/flujo.py" "$@"
