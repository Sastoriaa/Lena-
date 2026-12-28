"""El mouse y el teclado, como si los usara una persona."""

import re
import shutil
import subprocess

import hyprland
from comun import Rechazada
from frente import CONSOLAS
from wayland import Mouse

# En una consola, Intro lanzaría un comando en vez de enviar un mensaje.
SIN_INTRO = CONSOLAS | {"code", "code-oss", "codium", "vscodium", "cursor", "zed"}
_LANZADORES = re.compile(r"rofi|wofi|fuzzel|tofi|anyrun|walker|launcher|spotlight|app-?menu", re.I)
_mouse: Mouse | None = None


# ---------- Mouse ----------

cursor = hyprland.cursor
debajo = hyprland.debajo  # la ventana que hay en ese punto


def poner(x: int, y: int) -> None:
    hyprland.hacer(f"hl.dsp.cursor.move({{ x = {x}, y = {y} }})")


def pantalla() -> tuple[int, int]:
    m = next((m for m in hyprland.monitores() if m["focused"]), None)
    return (m["x"] + m["ancho"], m["y"] + m["alto"]) if m else (1920, 1080)


def _con_el_mouse(accion) -> None:
    global _mouse
    for ultimo in (False, True):
        try:
            _mouse = _mouse or Mouse()
            return accion(_mouse)
        except OSError as e:
            _mouse = None  # si reinició el escritorio, hay que conectarse otra vez
            if ultimo:
                raise Rechazada("El escritorio no me deja usar el mouse.") from e


def _boton(derecho: bool, abajo: bool) -> None:
    _con_el_mouse(lambda m: m.boton(m.DERECHO if derecho else m.IZQUIERDO, abajo))


def apretar(derecho: bool = False) -> None:
    _boton(derecho, True)


def soltar(derecho: bool = False) -> None:
    _boton(derecho, False)


def rueda(abajo: bool) -> None:
    _con_el_mouse(lambda m: m.rueda(1 if abajo else -1))


# ---------- Teclado ----------

TECLAS = {
    "copiar": ("CTRL", "C"), "cortar": ("CTRL", "X"), "pegar": ("CTRL", "V"), "deshacer": ("CTRL", "Z"), "rehacer": ("CTRL", "Y"),
    "seleccionar_todo": ("CTRL", "A"), "guardar": ("CTRL", "S"), "buscar_en_la_pagina": ("CTRL", "F"),
    "pestaña_nueva": ("CTRL", "T"), "pestaña_cerrar": ("CTRL", "W"), "pestaña_recuperar": ("CTRL SHIFT", "T"),
    "pestaña_siguiente": ("CTRL", "Next"), "pestaña_anterior": ("CTRL", "Prior"), "atras": ("ALT", "Left"), "adelante": ("ALT", "Right"),
    "recargar": ("", "F5"), "pantalla_completa": ("", "F11"), "acercar": ("CTRL", "KP_Add"), "alejar": ("CTRL", "KP_Subtract"),
    "tamaño_normal": ("CTRL", "0"), "escape": ("", "Escape"), "tabulador": ("", "Tab"), "flecha_arriba": ("", "Up"),
    "flecha_abajo": ("", "Down"), "flecha_izquierda": ("", "Left"), "flecha_derecha": ("", "Right"), "al_principio": ("CTRL", "Home"),
    "al_final": ("CTRL", "End"),
}


def tecla(modificadores: str, cual: str, ventana: int = 0) -> None:
    """A la ventana que tiene delante, o a otra sin traerla."""
    a_cual = f", {hyprland.cual(ventana)}" if ventana else ""
    if not hyprland.hacer(f"hl.dsp.send_shortcut({{ mods = {hyprland.texto(modificadores)}, key = {hyprland.texto(cual)}{a_cual} }})"):
        raise Rechazada("El escritorio no aceptó esa tecla.")


DICTAR: dict[str, int] = {}  # Wayland no deja saber qué tecla está apretada fuera de la propia ventana


def apretada(tecla: str) -> bool:
    return False


def otra_apretada(tecla: str) -> bool:
    return False


def pulsar(atajo: str) -> None:
    tecla(*TECLAS[atajo])


def _en_un_lanzador() -> bool:
    return any(_LANZADORES.search(c["namespace"]) for c in hyprland.capas())


def escribir(texto: str) -> None:
    if not shutil.which("wtype"):
        raise Rechazada("Falta instalar wtype para poder escribir.")
    # Va por la entrada y no en la orden: las órdenes las puede ver cualquier programa.
    r = subprocess.run(["wtype", "-"], input=texto.encode(), capture_output=True, timeout=30)
    if r.returncode:
        raise Rechazada("El escritorio no dejó escribir en esa ventana.")


def intro() -> None:
    if _en_un_lanzador():
        raise Rechazada("Lo escribí, pero hay un lanzador de programas abierto y ahí no pulso Intro.")
    tecla("", "Return")
