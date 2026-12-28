"""El botón de Lena en la barra: le cuenta a Norbanner qué está haciendo, y recibe lo que le piden desde ahí.

Lo entiende el Norbanner que trae a Lena (`norbanner/`); al oficial no se le insiste. Se hablan con mensajes de Windows, sin puertos ni archivos, y
cada uno sigue igual si el otro no está. Los números y los nombres son los de su `lena.rs`.
"""

import ctypes
import logging
import threading
from collections import deque
from ctypes import wintypes

NORBANNER, YO = "NorbannerShellControl", "LenaEnLaBarra"
ES_ORDEN, ES_TEXTO = 0x4D55454C, 0x414E454C  # la marca de lo que ella le manda, y la de lo que él le escribió a ella
ESTADOS = {"reposo": "idle", "apagada": "muted", "atenta": "listening", "pensando": "thinking", "hablando": "speaking", "permiso": "asking"}
PIDE = {1: "tocar", 2: "escribir", 3: "dia", 4: "microfono", 5: "ajustes", 6: "musica"}
LARGO = 900  # letras de un aviso: allá se ven dos renglones
_COPYDATA, _HOLA_O_PIDE, _DECIR, _SALIR = 0x4A, 0x8000 + 0x4C, 0x8001, 0x12

user32 = ctypes.WinDLL("user32")
_Atiende = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _Clase(ctypes.Structure):
    _fields_ = [("estilo", wintypes.UINT), ("atiende", _Atiende), ("a", ctypes.c_int), ("b", ctypes.c_int), ("programa", wintypes.HANDLE), ("icono", wintypes.HANDLE),
                ("cursor", wintypes.HANDLE), ("fondo", wintypes.HANDLE), ("menu", wintypes.LPCWSTR), ("nombre", wintypes.LPCWSTR)]


class _Paquete(ctypes.Structure):
    _fields_ = [("marca", ctypes.c_size_t), ("largo", wintypes.DWORD), ("datos", ctypes.c_void_p)]


user32.FindWindowW.restype, user32.FindWindowW.argtypes = wintypes.HWND, [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.RegisterClassW.argtypes = [ctypes.POINTER(_Clase)]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4, *[ctypes.c_void_p] * 4]
user32.DefWindowProcW.restype, user32.DefWindowProcW.argtypes = ctypes.c_ssize_t, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE]
user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.POINTER(_Paquete), wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]


class Barra:
    def __init__(self, al_pedir):
        self.al_pedir = al_pedir  # (qué, texto), desde el hilo de la ventana
        self._estado, self._dicho, self._avisos = "", "", deque(maxlen=20)
        self._sabe = True         # el oficial no entiende estas órdenes
        self._ventana, self._hilo = None, None

    def abrir(self) -> None:
        listo = threading.Event()
        self._hilo = threading.Thread(target=self._vivir, args=(listo,), name="barra", daemon=True)
        self._hilo.start()
        listo.wait(3)

    def decir(self, estado: str) -> None:
        """Qué está haciendo, con los nombres de su ventana."""
        self._estado = ESTADOS.get(estado, self._estado)
        self._despertar()

    def contar(self, texto: str) -> None:
        """Queda en el centro de avisos, para leerlo después."""
        self._avisos.append(" ".join(texto.split())[:LARGO])
        self._despertar()

    def cerrar(self) -> None:
        if self._ventana:
            user32.PostMessageW(self._ventana, _SALIR, 0, 0)
            self._hilo.join(2)

    def _despertar(self) -> None:
        if self._ventana:
            user32.PostMessageW(self._ventana, _DECIR, 0, 0)

    def _mandar(self, orden: str) -> bool:
        """Si la entendió. Con el oficial, o sin Norbanner, no pasa nada."""
        if not self._sabe or not (ella := user32.FindWindowW(NORBANNER, None)):
            return False
        datos, dijo = orden.encode(), ctypes.c_size_t()
        if not user32.SendMessageTimeoutW(ella, _COPYDATA, 0, _Paquete(ES_ORDEN, len(datos), ctypes.cast(datos, ctypes.c_void_p)), 2, 500, ctypes.byref(dijo)):
            return False
        self._sabe = dijo.value == 1
        return self._sabe

    def _al_dia(self) -> None:
        if self._estado != self._dicho and self._mandar(f"lena state {self._estado}"):
            self._dicho = self._estado
        while self._avisos and self._mandar(f"lena tell {self._avisos[0]}"):
            self._avisos.popleft()
        if not self._sabe:
            self._avisos.clear()

    def _atender(self, ventana, mensaje, w, l) -> int:
        try:
            if mensaje == _DECIR:
                self._al_dia()
            elif mensaje == _HOLA_O_PIDE:
                if w == 0:  # acaba de abrir, y no sabe nada de ella
                    self._sabe, self._dicho = True, ""
                    self._al_dia()
                elif w in PIDE:
                    self.al_pedir(PIDE[w], "")
            elif mensaje == _COPYDATA:
                p = ctypes.cast(l, ctypes.POINTER(_Paquete)).contents
                if p.marca == ES_TEXTO and p.datos and p.largo:
                    if texto := ctypes.string_at(p.datos, min(p.largo, 8000)).decode("utf-8", "ignore").strip():
                        self.al_pedir("texto", texto)
                    return 1
            else:
                return user32.DefWindowProcW(ventana, mensaje, w, l)
        except Exception:
            logging.exception("En la barra")
        return 0

    def _vivir(self, listo: threading.Event) -> None:
        clase = _Clase(atiende=_Atiende(self._atender), nombre=YO)
        user32.RegisterClassW(ctypes.byref(clase))
        self._ventana = user32.CreateWindowExW(0x80, YO, "", 0x80000000, 0, 0, 0, 0, None, None, None, None)  # nunca se ve
        listo.set()
        if not self._ventana:
            logging.warning("No pude oír a la barra")
            return
        self._al_dia()
        m = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(m))
        ventana, self._ventana = self._ventana, None
        self._mandar("lena state away")
        user32.DestroyWindow(ventana)
        user32.UnregisterClassW(YO, None)
