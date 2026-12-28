"""Abrir un programa donde no se ve, y oír las teclas multimedia por él.

Windows puede tener más de un escritorio, y las ventanas de uno no existen para los demás: no salen al frente, ni en la barra, ni le quitan el teclado a
un juego. El sonido sí se oye. Lo malo es que tampoco le llegan las teclas multimedia, así que las recibe Lena mientras tanto.
"""

import ctypes
import threading
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.WinDLL("user32")
TECLAS = {0xB0: "siguiente", 0xB1: "anterior", 0xB2: "pausar", 0xB3: "alternar"}
_OPRIMIDA, _SALIR, _SIN_REPETIR, _TODO = 0x312, 0x12, 0x4000, 0x10000000
_escritorios: dict = {}  # Windows lo borra si nadie lo tiene abierto


def abrir(programa: Path, escritorio: str) -> int:
    """Su número de proceso."""
    import win32process
    import win32service

    if escritorio not in _escritorios:
        _escritorios[escritorio] = win32service.CreateDesktop(escritorio, 0, _TODO, None)
    modo = win32process.STARTUPINFO()
    modo.lpDesktop = escritorio
    proceso, hilo, pid, _ = win32process.CreateProcess(str(programa), None, None, None, False, 0, None, str(programa.parent), modo)
    hilo.Close()
    proceso.Close()
    return pid


class Teclas:
    def __init__(self, al_oprimir):
        self._al_oprimir = al_oprimir
        self._hilo = 0  # el de Windows, para poder decirle que pare

    def poner(self) -> None:
        if not self._hilo:
            listo = threading.Event()
            threading.Thread(target=self._oir, args=(listo,), daemon=True).start()
            listo.wait(2)

    def quitar(self) -> None:
        if self._hilo:
            user32.PostThreadMessageW(self._hilo, _SALIR, 0, 0)
            self._hilo = 0

    def _oir(self, listo: threading.Event) -> None:
        m = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(m), None, 0, 0, 0)  # desde aquí se le pueden dejar mensajes
        self._hilo = ctypes.windll.kernel32.GetCurrentThreadId()
        for tecla in TECLAS:  # si otro programa ya la tiene, se queda con ella
            user32.RegisterHotKey(None, tecla, _SIN_REPETIR, tecla)
        listo.set()
        while user32.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
            if m.message == _OPRIMIDA:
                threading.Thread(target=self._al_oprimir, args=(TECLAS[m.wParam],), daemon=True).start()
        for tecla in TECLAS:
            user32.UnregisterHotKey(None, tecla)
