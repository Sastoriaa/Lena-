"""Los bordes de las ventanas donde se puede sentar, y cuáles son juegos, para no ponerse encima."""

import os
import re

import hyprland
from asiento import Marco

_JUEGO = re.compile(r"steam_app_\d+|gamescope|.*\.exe|minecraft.*|osu!?|org\.prismlauncher.*minecraft.*", re.I)


def _marco(c: dict) -> Marco:
    (x, y), (ancho, alto) = c["at"], c["size"]
    return Marco(c["id"], x, y, x + ancho, y + alto)


def marco(ventana: int, escala: float = 1) -> Marco | None:
    """None si está cerrada, o en un espacio que no se ve."""
    return next((_marco(c) for c in hyprland.visibles() if c["id"] == ventana), None)


def abiertas(propias: set[int], escala: float = 1) -> list[Marco]:
    """Las que se ven, de delante hacia atrás."""
    return [_marco(c) for c in hyprland.visibles() if c["id"] not in propias]


def a_la_vista(propias: set[int], escala: float = 1) -> dict[int | str, Marco]:
    """Las ventanas que se ven y los avisos."""
    avisos = {c["address"]: Marco(0, c["x"], c["y"], c["x"] + c["w"], c["y"] + c["h"]) for c in hyprland.capas() if "notif" in c["namespace"]}
    return {m.ventana: m for m in abiertas(propias, escala)} | avisos


def _ruta(c: dict) -> str:
    try:
        return os.readlink(f"/proc/{c['pid']}/exe")
    except OSError:
        return ""


def _es_juego(c: dict) -> bool:
    return bool(c["contentType"] == "game" or _JUEGO.fullmatch(c["class"] or c["initialClass"]) or "/steamapps/common/" in _ruta(c))


def juego(ventana: int) -> bool:
    return bool((c := hyprland.cliente(ventana)) and _es_juego(c))


def manda(ventana: int) -> bool:
    """Un juego, o algo a pantalla completa como un video: ahí no se pone encima."""
    return bool((c := hyprland.cliente(ventana)) and (c["fullscreen"] & 2 or _es_juego(c)))


def panel(ventana: int) -> bool:
    """Las barras y los menús son capas aparte, que Hyprland ya dibuja en su sitio."""
    return False


def bajo_el_cursor() -> int | None:
    return hyprland.debajo(*hyprland.cursor())


def debajo(ventana: int, x: float, y: float, escala: float = 1) -> bool:
    """Si ese punto cae dentro de ella."""
    m = marco(ventana)
    return bool(m) and m.izquierda <= x < m.derecha and m.arriba <= y < m.abajo


def con_sus_menus(ventana: int) -> list[int]:
    """La ventana, y antes los cuadros que su programa tiene desplegados delante."""
    c = hyprland.cliente(ventana)
    if not c:
        return [ventana]
    return [*(o["id"] for o in hyprland.visibles() if o["pid"] == c["pid"] and o["floating"] and o["id"] != ventana), ventana]
