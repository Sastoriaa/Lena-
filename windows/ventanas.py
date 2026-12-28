"""Las ventanas de Windows: cuáles hay, moverlas, fotografiarlas, y si hay alguien frente al PC."""

import contextlib
import ctypes
import os
import re
import winreg
from ctypes import wintypes

import psutil

from comun import Rechazada, powershell, programa

user32 = ctypes.windll.user32


def listar() -> list[tuple[int, str, str]]:
    """Las ventanas del usuario, de delante hacia atrás: (id, título, programa)."""
    halladas = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def mirar(v, _):
        titulo = ctypes.create_unicode_buffer(300)
        user32.GetWindowTextW(v, titulo, 300)
        fantasma = ctypes.c_int()  # apps suspendidas que Windows mantiene ocultas
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(v), 14, ctypes.byref(fantasma), 4)
        clase = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(v, clase, 64)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(v, ctypes.byref(pid))
        flotante = user32.GetWindowLongW(v, -20) & 0x80  # paletas y avisos: no salen en la barra de tareas
        if (user32.IsWindowVisible(v) and titulo.value and not fantasma.value and not flotante
                and clase.value != "Progman" and pid.value != os.getpid()):
            halladas.append((v, titulo.value, programa(v)))
        return True

    user32.EnumWindows(mirar, 0)
    return halladas


def propia(ventana: int) -> bool:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(ventana), ctypes.byref(pid))
    return pid.value == os.getpid()


def minimizada(ventana: int) -> bool:
    return bool(user32.IsIconic(ventana))


def maximizada(ventana: int) -> bool:
    return bool(user32.IsZoomed(ventana))


def abierta(ventana: int) -> bool:
    return bool(user32.IsWindow(ventana) and user32.IsWindowVisible(ventana))


def cerrar(ventana: int) -> None:
    user32.PostMessageW(ventana, 0x10, 0, 0)  # como pulsar la X: el programa puede pedir guardar


MOSTRAR = {"minimizar": 6, "maximizar": 3, "restaurar": 9}


def mostrar(ventana: int, accion: str) -> None:
    user32.ShowWindowAsync(ventana, MOSTRAR[accion])


def despejar() -> str:
    for v, _, _ in listar():
        user32.ShowWindowAsync(v, 7)  # minimizar sin pasar la atención a otra
    return "Minimicé todas las ventanas."


# ---------- Si está ocupado ----------

_MICROFONO = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"


def _usan_microfono() -> list[str]:
    """Los programas que Windows tiene anotados como usando el micrófono ahora."""
    def hijas(ruta: str) -> list[str]:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ruta) as k:
                return [f"{ruta}\\{winreg.EnumKey(k, i)}" for i in range(winreg.QueryInfoKey(k)[0])]
        except OSError:
            return []

    salida = []
    for ruta in hijas(_MICROFONO) + hijas(_MICROFONO + r"\NonPackaged"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ruta) as k:
                if winreg.QueryValueEx(k, "LastUsedTimeStop")[0] == 0 and winreg.QueryValueEx(k, "LastUsedTimeStart")[0]:
                    salida.append(re.split(r"[\\#]", ruta)[-1].lower())
        except OSError:
            pass
    return salida


def en_llamada() -> bool:
    usan = [n for n in _usan_microfono() if not n.startswith(("python", "claude"))]  # ella misma, o abierta desde Claude
    if not usan:
        return False
    # Si un programa se cayó en plena llamada, Windows lo deja anotado para siempre.
    abiertos = [str(p.info["exe"] or p.info["name"]).lower() for p in psutil.process_iter(["exe", "name"])]
    return any(n.split("_")[0] in a for n in usan for a in abiertos)


class _UltimaTecla(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def sin_tocar() -> float:
    """Segundos desde la última tecla o movimiento del ratón."""
    ultima = _UltimaTecla(8)
    user32.GetLastInputInfo(ctypes.byref(ultima))
    return ((ctypes.windll.kernel32.GetTickCount() - ultima.dwTime) & 0xFFFFFFFF) / 1000


def presentando() -> bool:
    estado = ctypes.c_int()
    ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(estado))
    clase = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(user32.GetForegroundWindow(), clase, 64)
    return estado.value == 4 or clase.value == "screenClass"  # diapositivas de PowerPoint


# ---------- Fotografiar ----------

_CAPTURAR = r"""
Add-Type -AssemblyName System.Drawing
Add-Type 'using System.Runtime.InteropServices; public class Pant { [DllImport("user32.dll")] public static extern bool SetProcessDPIAware(); }'
[void][Pant]::SetProcessDPIAware()
$x, $y, $w, $h = $env:ASISTENTE_ZONA.Split(',') | ForEach-Object { [int]$_ }
$foto = New-Object Drawing.Bitmap $w, $h
$g = [Drawing.Graphics]::FromImage($foto)
$g.CopyFromScreen($x, $y, 0, 0, $foto.Size)
$foto.Save($env:ASISTENTE_FOTO)
"""


@contextlib.contextmanager
def _sin_lena():
    """Está encima de todo: que en la captura se vea lo que tiene detrás, sin esconderla de verdad."""
    propias = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def mirar(v, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(v, ctypes.byref(pid))
        if pid.value == os.getpid() and user32.IsWindowVisible(v):
            propias.append(v)
        return True

    user32.EnumWindows(mirar, 0)
    for v in propias:
        user32.SetWindowDisplayAffinity(v, 0x11)
    try:
        yield
    finally:
        for v in propias:
            user32.SetWindowDisplayAffinity(v, 0)


def pantalla() -> tuple[int, int, int, int]:
    """Izquierda, arriba, ancho y alto, con todos los monitores."""
    return tuple(user32.GetSystemMetrics(n) for n in (76, 77, 78, 79))


def caja(ventana: int) -> tuple[str, int, int, int, int]:
    """Título, izquierda, arriba, ancho y alto."""
    titulo, r = ctypes.create_unicode_buffer(300), wintypes.RECT()
    user32.GetWindowTextW(ventana, titulo, 300)
    user32.GetWindowRect(ventana, ctypes.byref(r))
    return titulo.value, r.left, r.top, r.right - r.left, r.bottom - r.top


def fotografiar(x: int, y: int, ancho: int, alto: int, foto: str) -> None:
    with _sin_lena():
        codigo, salida = powershell(_CAPTURAR, 15, ASISTENTE_ZONA=f"{x},{y},{ancho},{alto}", ASISTENTE_FOTO=foto)
    if codigo or salida:
        raise Rechazada("Windows no dejó capturar la pantalla.")
