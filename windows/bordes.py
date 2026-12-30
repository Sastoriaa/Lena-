"""Los bordes de las ventanas donde se puede sentar, y cuáles son juegos, para no ponerse encima."""

import ctypes
import time
import winreg
from ctypes import wintypes

import psutil

from asiento import Marco

user32, dwm = ctypes.WinDLL("user32"), ctypes.WinDLL("dwmapi")
VISITA = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = VISITA, wintypes.LPARAM
user32.GetAncestor.restype = user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = wintypes.HWND, wintypes.UINT
user32.WindowFromPoint.argtypes = wintypes.POINT,
user32.GetClassNameW.argtypes = wintypes.HWND, wintypes.LPWSTR, ctypes.c_int
user32.GetWindowLongW.argtypes = wintypes.HWND, ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = wintypes.HWND, ctypes.c_void_p
user32.MonitorFromWindow.argtypes = wintypes.HWND, wintypes.DWORD
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = wintypes.HMONITOR, ctypes.c_void_p
for _funcion in (user32.IsWindowVisible, user32.IsIconic, user32.GetWindowTextLengthW):
    _funcion.argtypes = wintypes.HWND,
dwm.DwmGetWindowAttribute.argtypes = wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD

RAIZ = 2
ATRAVESABLE, HERRAMIENTA = 0x20, 0x80  # estilos de ventana
MAXIMIZADA, CON_TITULO, SIEMPRE_ENCIMA = 0x1000000, 0xC00000, 0x8
# Norbanner reemplaza la barra y el escritorio con dos ventanas del tamaño de la pantalla, casi todas transparentes: no tapan nada.
NORBANNER, CAPA = "norbanner.exe", "NorbannerShellSurface"


class _Monitor(ctypes.Structure):
    _fields_ = [("tamano", wintypes.DWORD), ("entera", wintypes.RECT), ("util", wintypes.RECT), ("rasgos", wintypes.DWORD)]


def _estilo(ventana: int) -> int:
    return user32.GetWindowLongW(ventana, -20)


def marco(ventana: int, escala: float = 1) -> Marco | None:
    """Lo que se ve de la ventana, sin su sombra. None si está cerrada, minimizada u oculta."""
    if not user32.IsWindowVisible(ventana) or user32.IsIconic(ventana):
        return None
    oculta, r = wintypes.DWORD(), wintypes.RECT()
    dwm.DwmGetWindowAttribute(ventana, 14, ctypes.byref(oculta), 4)  # de otro escritorio, o suspendida
    if oculta.value or dwm.DwmGetWindowAttribute(ventana, 9, ctypes.byref(r), ctypes.sizeof(r)):
        return None
    return Marco(ventana, r.left / escala, r.top / escala, r.right / escala, r.bottom / escala)


def abiertas(propias: set[int], escala: float = 1) -> list[Marco]:
    """Las ventanas que se ven, de la de delante a la de atrás."""
    encontradas: list[Marco] = []

    def visitar(ventana, _):
        if ventana not in propias and user32.GetWindowTextLengthW(ventana) and \
                not _estilo(ventana) & (ATRAVESABLE | HERRAMIENTA) and (m := marco(ventana, escala)):
            encontradas.append(m)
        return True
    user32.EnumWindows(VISITA(visitar), 0)
    return encontradas


def a_la_vista(propias: set[int], escala: float = 1) -> dict[int, Marco]:
    """Las ventanas que se ven y los avisos que saca Windows en la esquina, sin los menús ni los rótulos."""
    hay = {m.ventana: m for m in abiertas(propias, escala)}

    def visitar(ventana, _):
        clase = ctypes.create_unicode_buffer(40)
        user32.GetClassNameW(ventana, clase, 40)
        if clase.value == "Windows.UI.Core.CoreWindow" and ventana not in hay and (m := marco(ventana, escala)):
            hay[ventana] = m
        return True
    user32.EnumWindows(VISITA(visitar), 0)
    return hay


# ---------- Juegos ----------

_DEL_SISTEMA = {NORBANNER, "explorer.exe", "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe", "lockapp.exe"}
_LISTA_JUEGOS = r"System\GameConfigStore\Children"  # la llena Windows cada vez que abres uno
_juegos: tuple[float, set[str]] = -1e9, set()


def _conocidos() -> set[str]:
    global _juegos
    if time.monotonic() - _juegos[0] > 60:
        rutas = set()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _LISTA_JUEGOS) as lista:
                for i in range(winreg.QueryInfoKey(lista)[0]):
                    with winreg.OpenKey(lista, winreg.EnumKey(lista, i)) as juego:
                        try:
                            rutas.add(winreg.QueryValueEx(juego, "MatchedExeFullPath")[0].lower())
                        except OSError:
                            pass  # lo recuerda por otro dato
        except OSError:
            pass
        _juegos = time.monotonic(), rutas
    return _juegos[1]


# Steam también trae programas, y Windows a veces los anota como juegos. El del fondo animado, además, siempre está abierto.
_NO_SON_JUEGOS = ("\\wallpaper_engine\\", "\\vroid studio\\", "\\blender\\", "\\krita\\", "\\obs studio\\", "\\rpgxp\\")


def _es_juego(ruta: str) -> bool:
    ruta = ruta.lower()
    if any(p in ruta for p in _NO_SON_JUEGOS):
        return False
    return "\\steamapps\\common\\" in ruta or ruta in _conocidos()


def _ocupa_todo(ventana: int) -> bool:
    """A pantalla completa. Una maximizada puede medir lo mismo si la barra de tareas se esconde, pero tiene título."""
    m, monitor = marco(ventana), _Monitor(ctypes.sizeof(_Monitor))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(ventana, 2), ctypes.byref(monitor))
    r, estilo = monitor.entera, user32.GetWindowLongW(ventana, -16)
    return m is not None and m.izquierda <= r.left and m.arriba <= r.top and m.derecha >= r.right and m.abajo >= r.bottom \
        and not (estilo & MAXIMIZADA and estilo & CON_TITULO == CON_TITULO)


def _ruta(ventana: int) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(ventana, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).exe()
    except psutil.Error:  # los juegos con antitrampas no dejan ver ni eso
        return ""


def juego(ventana: int) -> bool:
    ruta = _ruta(ventana)
    return _es_juego(ruta) or not ruta and _ocupa_todo(ventana)


def manda(ventana: int) -> bool:
    """Un juego, o algo a pantalla completa como un video: ahí no se pone encima."""
    ruta = _ruta(ventana)
    return ruta.rsplit("\\", 1)[-1].lower() not in _DEL_SISTEMA and (_ocupa_todo(ventana) or _es_juego(ruta))


def bajo_el_cursor() -> int | None:
    p = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return user32.GetAncestor(user32.WindowFromPoint(p), RAIZ)


def _clase(ventana: int) -> str:
    clase = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(wintypes.HWND(ventana), clase, 64)
    return clase.value


def capa() -> int:
    """La barra de Norbanner, con su menú y sus paneles: van por encima de todo, también de ella. 0 si no está."""
    ultima = 0

    def visitar(ventana, _):
        nonlocal ultima
        if _clase(ventana) == CAPA and _estilo(ventana) & SIEMPRE_ENCIMA and user32.IsWindowVisible(ventana):
            ultima = ventana  # con varias pantallas hay una en cada una: queda la de más abajo
        return True
    user32.EnumWindows(VISITA(visitar), 0)
    return ultima


def util(ventana: int, escala: float = 1) -> tuple[float, float, float, float]:
    """Lo que las barras dejan libre en su pantalla: izquierda, arriba, derecha y abajo."""
    monitor = _Monitor(ctypes.sizeof(_Monitor))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(ventana, 2), ctypes.byref(monitor))
    r = monitor.util
    return r.left / escala, r.top / escala, r.right / escala, r.bottom / escala


def debajo(ventana: int, x: float, y: float, escala: float = 1) -> bool:
    """Si ese punto cae dentro de ella. El escritorio y la barra de tareas no cuentan."""
    if _clase(ventana) in ("Progman", "WorkerW", "Shell_TrayWnd", CAPA) or not (m := marco(ventana, escala)):
        return False
    return m.izquierda <= x < m.derecha and m.arriba <= y < m.abajo


def con_sus_menus(ventana: int) -> list[int]:
    """La ventana, y antes los menús y cuadros que su programa tiene desplegados delante."""
    def pid(v):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(v), ctypes.byref(p))
        return p.value
    suyas, suyo = [], pid(ventana)

    def visitar(v, _):
        if v != ventana and pid(v) == suyo and (m := marco(v)) and m.derecha - m.izquierda > 20 and m.abajo - m.arriba > 10:
            suyas.append(v)
        return v != ventana
    user32.EnumWindows(VISITA(visitar), 0)
    return [*suyas, ventana]
