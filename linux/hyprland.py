"""Conversar con Hyprland, el escritorio de Linux: qué ventanas hay, dónde están y cómo moverlas.

Una ventana es su dirección, un número. Las medidas son las del escritorio, con todos los monitores juntos.
"""

import json
import logging
import os
import re
import socket
import threading
import time

from comun import Rechazada

atravesadas: set[int] = set()  # las de Lena que ahora mismo dejan pasar los clics
_guardado: tuple[float, list[dict]] = 0.0, []
_candado = threading.Lock()


def hay() -> bool:
    return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"))


def pedir(orden: str) -> str:
    ruta = f"{os.environ['XDG_RUNTIME_DIR']}/hypr/{os.environ['HYPRLAND_INSTANCE_SIGNATURE']}/.socket.sock"
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(3)
        s.connect(ruta)
        s.sendall(orden.encode())
        partes = []
        while parte := s.recv(65536):
            partes.append(parte)
    return b"".join(partes).decode("utf-8", "replace")


def leer(que: str):
    """`clients`, `activewindow`, `cursorpos`, `monitors`, `layers`… None si no hay Hyprland."""
    if not hay():
        return None
    try:
        return json.loads(pedir("j/" + que))
    except (OSError, ValueError) as e:
        logging.warning("Hyprland no contestó %s: %s", que, e)
        return None


def hacer(*ordenes: str) -> bool:
    """Órdenes suyas, como `hl.dsp.window.close({ window = "address:0x1" })`."""
    global _guardado
    if not hay():
        raise Rechazada("Eso solo lo sé hacer en Hyprland.")
    juntas = ";".join("dispatch " + o.replace("\\", "\\\\").replace(";", "\\;") for o in ordenes)
    try:
        dijo = pedir("[[BATCH]]" + juntas if len(ordenes) > 1 else "dispatch " + ordenes[0])
    except OSError as e:
        raise Rechazada("El escritorio no contesta.") from e
    _guardado = 0.0, []
    malas = [d for d in dijo.split("\n\n\n") if d.strip() != "ok"]
    if malas:
        logging.warning("Hyprland no aceptó %s: %s", ordenes, malas)
    return not malas


def texto(t: str) -> str:
    """Entre comillas, como lo escribe Lua."""
    return '"' + t.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def cual(ventana: int) -> str:
    return f'window = "address:{ventana:#x}"'


# ---------- Ventanas ----------

def clientes() -> list[dict]:
    """Todas las ventanas, con su `id`. Varias preguntas seguidas comparten la respuesta."""
    global _guardado
    with _candado:
        cuando, lista = _guardado
        if time.monotonic() - cuando > 0.015:
            lista = [c | {"id": int(c["address"], 16)} for c in leer("clients") or [] if c["mapped"]]
            _guardado = time.monotonic(), lista
        return lista


def cliente(ventana: int) -> dict | None:
    return next((c for c in clientes() if c["id"] == ventana), None)


def es_mia(c: dict) -> bool:
    return c["pid"] == os.getpid()


def monitores() -> list[dict]:
    """Con su tamaño en las medidas del escritorio: `x`, `y`, `ancho`, `alto`."""
    salida = []
    for m in leer("monitors") or []:
        lados = m["width"] / m["scale"], m["height"] / m["scale"]
        ancho, alto = lados[::-1] if m["transform"] % 2 else lados  # girado
        salida.append(m | {"ancho": round(ancho), "alto": round(alto)})
    return salida


def _a_la_vista() -> set[str]:
    return {m[k]["name"] for m in monitores() for k in ("activeWorkspace", "specialWorkspace") if m[k].get("name")}


def visibles() -> list[dict]:
    """Las de los espacios que se están viendo, de delante hacia atrás."""
    espacios = _a_la_vista()
    vistas = [c for c in clientes() if (c["pinned"] or c["workspace"]["name"] in espacios) and not c["hidden"]]

    def capa(c: dict) -> int:
        if c["floating"] and c["pinned"]:
            return 0
        if c["workspace"]["name"].startswith("special"):
            return 1
        return 3 if c["fullscreen"] else 2 if c["allowedOverFullscreen"] else 4 if c["floating"] else 5
    return sorted(vistas, key=lambda c: (capa(c), c["focusHistoryID"]))


def _dentro(x: float, y: float, izquierda: float, arriba: float, ancho: float, alto: float) -> bool:
    return izquierda <= x < izquierda + ancho and arriba <= y < arriba + alto


def capas() -> list[dict]:
    """Lo que flota sobre las ventanas sin serlo: barras, avisos y lanzadores."""
    niveles = (leer("layers") or {}).values()
    return [c for n in niveles for nivel in ("2", "3") for c in n["levels"].get(nivel, [])]


def debajo(x: float, y: float) -> int:
    """La ventana que recibiría un clic ahí. -1 si es una barra o un aviso; 0 si no hay nada."""
    grandes = [(m["ancho"] * 0.9, m["alto"] * 0.9) for m in monitores()]
    for c in capas():
        # Algunas barras ocupan toda la pantalla, invisibles, y dejan pasar los clics: esas no cuentan.
        if _dentro(x, y, c["x"], c["y"], c["w"], c["h"]) and not any(c["w"] >= w and c["h"] >= h for w, h in grandes):
            return -1
    return next((c["id"] for c in visibles() if c["id"] not in atravesadas and _dentro(x, y, *c["at"], *c["size"])), 0)


def cursor() -> tuple[int, int]:
    p = leer("cursorpos") or {"x": 0, "y": 0}
    return int(p["x"]), int(p["y"])


def nombre_de(c: dict) -> str:
    """El programa, en una palabra: «org.kde.dolphin» es «dolphin»."""
    clase = (c["class"] or c["initialClass"]).lower()
    return clase.rsplit(".", 1)[-1] if re.fullmatch(r"[\w-]+(\.[\w-]+){2,}", clase) else clase
