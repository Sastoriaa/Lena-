"""Lo que comparten los módulos que manejan el PC."""

import contextlib
import json
import os
import signal
import subprocess
import sys
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path

CASA = Path.home().resolve()
DATOS = CASA / ".lena"
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LINUX = sys.platform != "win32"
# Lo que cambia de un sistema a otro está dos veces, con los mismos nombres, en windows/ y en linux/.
sys.path.insert(0, str(Path(__file__).resolve().parent / ("linux" if LINUX else "windows")))


class Rechazada(Exception):
    """La acción no está permitida o no se puede hacer; el mensaje es para el asistente."""


@dataclass
class Imagen:
    """Un resultado que Claude mira en vez de leer."""
    texto: str
    datos: str  # en base64
    tipo: str = "image/jpeg"


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn").strip()


def leer_json(archivo: Path, vacio: dict) -> dict:
    """Lo guardado sobre `vacio`, que trae lo que falte. Un archivo dañado no puede dejarla sin abrir."""
    vacio = json.loads(json.dumps(vacio))
    try:
        return vacio | dict(json.loads(archivo.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return vacio


def escribir_json(archivo: Path, d: dict) -> None:
    archivo.parent.mkdir(parents=True, exist_ok=True)
    nuevo = archivo.with_suffix(".nuevo")  # si se va la luz a la mitad, queda el anterior
    nuevo.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    nuevo.replace(archivo)


# ---------- Órdenes a otros programas ----------

procesos: set[subprocess.Popen] = set()
_candado = threading.Lock()


def correr(orden: list, segundos: int = 60, **entorno: str) -> tuple[int, str]:
    """Lo ejecuta sin ventana y devuelve (código, lo que dijo). Interrumpir a Lena también lo detiene."""
    proc = subprocess.Popen(
        orden, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env={**{k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}, **entorno},
        cwd=CASA, creationflags=SIN_VENTANA, start_new_session=LINUX,
    )
    with _candado:
        procesos.add(proc)
    try:
        salida, _ = proc.communicate(timeout=segundos)
    except subprocess.TimeoutExpired:
        _matar(proc)
        raise Rechazada(f"El comando tardó más de {segundos} segundos y lo detuve.")
    finally:
        with _candado:
            procesos.discard(proc)
    return proc.returncode, salida.decode("utf-8", "replace").strip()


def powershell(comando: str, segundos: int = 60, **entorno: str) -> tuple[int, str]:
    return correr(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                   "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + comando], segundos, **entorno)


def _matar(proc: subprocess.Popen) -> None:
    if LINUX:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)  # con todo lo que haya abierto
    else:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, creationflags=SIN_VENTANA)


def detener_procesos() -> None:
    with _candado:
        activos = list(procesos)
    for proc in activos:
        _matar(proc)


from frente import frente, programa, traer_al_frente  # noqa: E402, F401  (necesita la carpeta de arriba)
