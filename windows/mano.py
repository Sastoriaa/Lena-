"""El mouse y el teclado, como si los usara una persona."""

import ctypes
from ctypes import wintypes

from comun import Rechazada

user32 = ctypes.WinDLL("user32")
user32.WindowFromPoint.argtypes = wintypes.POINT,
user32.WindowFromPoint.restype = user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = wintypes.HWND, wintypes.UINT
user32.mouse_event.argtypes = wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_int, ctypes.c_size_t


# ---------- Mouse ----------

def cursor() -> tuple[int, int]:
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def poner(x: int, y: int) -> None:
    user32.SetCursorPos(x, y)


def pantalla() -> tuple[int, int]:
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def debajo(x: int, y: int) -> int:
    """La ventana que hay en ese punto."""
    return user32.GetAncestor(user32.WindowFromPoint(wintypes.POINT(x, y)), 2) or 0


def apretar(derecho: bool = False) -> None:
    user32.mouse_event(0x8 if derecho else 0x2, 0, 0, 0, 0)


def soltar(derecho: bool = False) -> None:
    user32.mouse_event(0x10 if derecho else 0x4, 0, 0, 0, 0)


def rueda(abajo: bool) -> None:
    user32.mouse_event(0x800, 0, 0, -120 if abajo else 120, 0)


# ---------- Teclado ----------

_CTRL, _MAYUS, _ALT = 0x11, 0x10, 0x12
TECLAS = {
    "copiar": (_CTRL, 0x43), "cortar": (_CTRL, 0x58), "pegar": (_CTRL, 0x56), "deshacer": (_CTRL, 0x5A), "rehacer": (_CTRL, 0x59),
    "seleccionar_todo": (_CTRL, 0x41), "guardar": (_CTRL, 0x53), "buscar_en_la_pagina": (_CTRL, 0x46),
    "pestaña_nueva": (_CTRL, 0x54), "pestaña_cerrar": (_CTRL, 0x57), "pestaña_recuperar": (_CTRL, _MAYUS, 0x54),
    "pestaña_siguiente": (_CTRL, 0x22), "pestaña_anterior": (_CTRL, 0x21), "atras": (_ALT, 0x25), "adelante": (_ALT, 0x27),
    "recargar": (0x74,), "pantalla_completa": (0x7A,), "acercar": (_CTRL, 0xBB), "alejar": (_CTRL, 0xBD), "tamaño_normal": (_CTRL, 0x30),
    "escape": (0x1B,), "tabulador": (0x09,), "flecha_arriba": (0x26,), "flecha_abajo": (0x28,), "flecha_izquierda": (0x25,),
    "flecha_derecha": (0x27,), "al_principio": (_CTRL, 0x24), "al_final": (_CTRL, 0x23),
}
_EXTENDIDAS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28}
# Con las que se puede dictar. Si se mantiene Ctrl sin nada más, ningún programa hace nada.
DICTAR = {"ctrl": 0xA3, "f8": 0x77, "f9": 0x78}
CONSOLAS = {"windowsterminal.exe", "openconsole.exe", "conhost.exe", "cmd.exe", "powershell.exe", "pwsh.exe", "mintty.exe"}
# En una consola o en «Ejecutar», Intro lanzaría un programa en vez de enviar un mensaje.
SIN_INTRO = CONSOLAS | {"explorer.exe", "code.exe", "cursor.exe", "searchhost.exe", "startmenuexperiencehost.exe"}


def pulsar(atajo: str) -> None:
    teclas = TECLAS[atajo]
    for t in teclas:
        user32.keybd_event(t, 0, t in _EXTENDIDAS, 0)
    for t in reversed(teclas):
        user32.keybd_event(t, 0, 2 | (t in _EXTENDIDAS), 0)


def apretada(tecla: str) -> bool:
    return bool(user32.GetAsyncKeyState(DICTAR[tecla]) & 0x8000)


def otra_apretada(tecla: str) -> bool:
    """Si hay alguna más, incluidos los botones del mouse."""
    suyas = {DICTAR[tecla], _CTRL if tecla == "ctrl" else 0} if tecla else set()
    return any(user32.GetAsyncKeyState(c) & 0x8000 for c in range(1, 255) if c not in suyas)


class _Tecla(ctypes.Structure):
    _fields_ = [("codigo", wintypes.WORD), ("letra", wintypes.WORD), ("modo", wintypes.DWORD),
                ("momento", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _Entrada(ctypes.Structure):
    _fields_ = [("tipo", wintypes.DWORD), ("tecla", _Tecla), ("relleno", ctypes.c_ubyte * 8)]


def escribir(texto: str) -> None:
    unidades = memoryview(texto.encode("utf-16-le")).cast("H")
    entradas = (_Entrada * (2 * len(unidades)))()
    for i, u in enumerate(unidades):
        for j, modo in enumerate((0x4, 0x4 | 0x2)):  # letra suelta: pulsar y soltar
            entradas[2 * i + j] = _Entrada(1, _Tecla(0, u, modo, 0, 0))
    if user32.SendInput(len(entradas), entradas, ctypes.sizeof(_Entrada)) != len(entradas):
        raise Rechazada("Windows no dejó escribir en esa ventana.")


def intro() -> None:
    user32.keybd_event(0x0D, 0, 0, 0)
    user32.keybd_event(0x0D, 0, 2, 0)
