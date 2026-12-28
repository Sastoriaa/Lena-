"""Las ventanas en Linux: cuáles hay, moverlas, fotografiarlas, y si hay alguien frente al PC."""

import contextlib
import json
import os
import shutil
import subprocess
import time

import hyprland
from comun import Rechazada, frente, programa, traer_al_frente
from wayland import Quietud

# Hyprland no tiene «minimizar»: se guardan en un espacio aparte, que no se ve, y de ahí se sacan.
_GUARDADAS = "special:minimizadas"
_quietud: Quietud | None = None


def listar() -> list[tuple[int, str, str]]:
    """Las ventanas del usuario, de la última que usó a la primera: (id, título, programa)."""
    suyas = [c for c in hyprland.clientes() if not hyprland.es_mia(c) and (c["title"] or c["class"])]
    return [(c["id"], c["title"] or c["class"], programa(c["id"])) for c in
            sorted(suyas, key=lambda c: (minimizada(c["id"]), c["focusHistoryID"]))]


def propia(ventana: int) -> bool:
    return bool((c := hyprland.cliente(ventana)) and hyprland.es_mia(c))


def minimizada(ventana: int) -> bool:
    return bool((c := hyprland.cliente(ventana)) and c["workspace"]["name"] == _GUARDADAS)


def maximizada(ventana: int) -> bool:
    return bool((c := hyprland.cliente(ventana)) and c["fullscreen"] == 1)


def abierta(ventana: int) -> bool:
    return hyprland.cliente(ventana) is not None


def cerrar(ventana: int) -> None:
    hyprland.hacer(f"hl.dsp.window.close({{ {hyprland.cual(ventana)} }})")  # el programa puede pedir guardar


MOSTRAR = ("minimizar", "maximizar", "restaurar")


def _guardar(ventana: int) -> str:
    return f'hl.dsp.window.move({{ workspace = "{_GUARDADAS}", follow = false, {hyprland.cual(ventana)} }})'


def mostrar(ventana: int, accion: str) -> None:
    if accion == "minimizar":
        hyprland.hacer(_guardar(ventana))
    elif accion == "restaurar" and minimizada(ventana):
        traer_al_frente(ventana)
    else:
        que = "set" if accion == "maximizar" else "unset"
        hyprland.hacer(f'hl.dsp.window.fullscreen({{ mode = "maximized", action = "{que}", {hyprland.cual(ventana)} }})')


def despejar() -> str:
    if juntas := [_guardar(c["id"]) for c in hyprland.visibles() if not hyprland.es_mia(c)]:
        hyprland.hacer(*juntas)
    return "Minimicé todas las ventanas."


# ---------- Si está ocupado ----------

_NO_SON_LLAMADAS = {"parec", "pavucontrol", "pwvucontrol", "cava", "easyeffects", "wireplumber"}
_llamada: tuple[float, bool] = -10.0, False


def pulso(que: str) -> list[dict]:
    """Lo que dice PipeWire de `sinks`, `sources`, `sink-inputs` o `source-outputs`."""
    with contextlib.suppress(OSError, ValueError, subprocess.TimeoutExpired):
        r = subprocess.run(["pactl", "-f", "json", "list", que], capture_output=True, timeout=3)
        return json.loads(r.stdout or b"[]")
    return []


def en_llamada() -> bool:
    """Si otro programa está usando el micrófono."""
    global _llamada
    if time.monotonic() - _llamada[0] < 2:
        return _llamada[1]
    ajenas = [s for s in pulso("source-outputs") if not s.get("corked") and not _es_de_lena(s.get("properties", {}))
              and s.get("properties", {}).get("application.process.binary") not in _NO_SON_LLAMADAS]
    if ajenas:  # escuchar los parlantes no es una llamada: así trabajan los adornos que bailan con la música
        parlantes = {s["index"] for s in pulso("sources") if s["name"].endswith(".monitor")}
        ajenas = [s for s in ajenas if s.get("source") not in parlantes]
    _llamada = time.monotonic(), bool(ajenas)
    return bool(ajenas)


def _es_de_lena(datos: dict) -> bool:
    return datos.get("application.process.id") == str(os.getpid())


def sin_tocar() -> float:
    """Segundos desde la última tecla o movimiento del ratón."""
    global _quietud
    if not hyprland.hay():
        return 0.0
    _quietud = _quietud or Quietud()
    return _quietud.segundos()


def presentando() -> bool:
    c = hyprland.cliente(frente())
    return bool(c and c["fullscreen"] & 2 and hyprland.nombre_de(c).startswith(("libreoffice", "soffice", "okular", "evince", "pympress")))


# ---------- Fotografiar ----------

@contextlib.contextmanager
def _sin_lena():
    """Está encima de todo: que en la captura se vea lo que tiene detrás. Es un instante, y se nota apenas."""
    mias = [c["id"] for c in hyprland.visibles() if hyprland.es_mia(c)]

    def opacidad(cuanta: str) -> None:
        if mias:
            hyprland.hacer(*(f'hl.dsp.window.set_prop({{ prop = "{p}", value = "{cuanta}", {hyprland.cual(v)} }})'
                             for v in mias for p in ("opacity", "opacity_inactive")))
    opacidad("0")
    try:
        if mias:
            time.sleep(0.08)  # lo que tarda en dibujarse la pantalla sin ella
        yield
    finally:
        opacidad("1")


def pantalla() -> tuple[int, int, int, int]:
    """Izquierda, arriba, ancho y alto, con todos los monitores."""
    m = hyprland.monitores()
    if not m:
        raise Rechazada("Ver la pantalla solo lo sé hacer en Hyprland.")
    x, y = min(k["x"] for k in m), min(k["y"] for k in m)
    return x, y, max(k["x"] + k["ancho"] for k in m) - x, max(k["y"] + k["alto"] for k in m) - y


def caja(ventana: int) -> tuple[str, int, int, int, int]:
    """Título, izquierda, arriba, ancho y alto."""
    c = hyprland.cliente(ventana)
    if not c or ventana not in {v["id"] for v in hyprland.visibles()}:
        raise Rechazada("Esa ventana no se ve ahora mismo.")
    return c["title"], *c["at"], *c["size"]


def fotografiar(x: int, y: int, ancho: int, alto: int, foto: str) -> None:
    if not shutil.which("grim"):
        raise Rechazada("Falta instalar grim para poder ver la pantalla.")
    with _sin_lena():  # a escala 1, para que un punto de la imagen sea un punto del escritorio
        r = subprocess.run(["grim", "-s", "1", "-g", f"{x},{y} {ancho}x{alto}", foto], capture_output=True, timeout=15)
    if r.returncode:
        raise Rechazada("El escritorio no dejó capturar la pantalla.")
