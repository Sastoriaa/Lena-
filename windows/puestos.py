"""Qué tiene abierto cada ventana y dónde está, para poder dejarla otra vez igual."""

import base64
import contextlib
import ctypes
import json
import re
import subprocess
import winreg
from ctypes import wintypes
from pathlib import Path
from urllib.parse import unquote

import psutil

import bordes
import botones
import ventanas
from comun import Rechazada, powershell

user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
kernel32.OpenProcess.restype = wintypes.HANDLE
NAVEGADORES = {"zen.exe", "firefox.exe"}  # de los demás no se sabe qué páginas tienen
_PRIVADA = re.compile(r"navegaci[oó]n privada|private browsing|incognito|inprivate", re.I)

# Lo que Office y el Explorador cuentan de sí mismos. Nunca los abre: solo pregunta a los que ya están.
_QUE_TIENEN = r"""
$r = @()
$r += @((New-Object -ComObject Shell.Application).Windows() | ForEach-Object { try { if ($_.FullName -like '*\explorer.exe') {
    [pscustomobject]@{ v = [int64]$_.HWND; tipo = 'carpeta'; abre = $_.Document.Folder.Self.Path } } } catch {} })
function Get-Abierto($n) { try { [Runtime.InteropServices.Marshal]::GetActiveObject($n) } catch { $null } }
$w = Get-Abierto 'Word.Application'
if ($w) { $r += @($w.Documents | ForEach-Object { try { [pscustomobject]@{ v = [int64]$_.ActiveWindow.Hwnd; tipo = 'archivo'; abre = $_.FullName } } catch {} }) }
$e = Get-Abierto 'Excel.Application'
if ($e) { $r += @($e.Workbooks | ForEach-Object { try { [pscustomobject]@{ v = [int64]$_.Windows.Item(1).Hwnd; tipo = 'archivo'; abre = $_.FullName } } catch {} }) }
$p = Get-Abierto 'PowerPoint.Application'
if ($p) { $r += @($p.Presentations | ForEach-Object { try { [pscustomobject]@{ v = [int64]$_.Windows.Item(1).HWND; tipo = 'archivo'; abre = $_.FullName } } catch {} }) }
ConvertTo-Json -Compress -InputObject @($r)
"""


class _Puesto(ctypes.Structure):
    _fields_ = [("medida", wintypes.UINT), ("rasgos", wintypes.UINT), ("estado", wintypes.UINT), ("chica", wintypes.POINT), ("grande", wintypes.POINT), ("caja", wintypes.RECT)]


def donde(ventana: int) -> list[int]:
    """Cómo está (normal, minimizada o maximizada) y su sitio cuando está normal."""
    p = _Puesto(ctypes.sizeof(_Puesto))
    user32.GetWindowPlacement(wintypes.HWND(ventana), ctypes.byref(p))
    return [p.estado, p.caja.left, p.caja.top, p.caja.right, p.caja.bottom]


def poner(ventana: int, sitio: list[int]) -> None:
    p = _Puesto(ctypes.sizeof(_Puesto))
    user32.GetWindowPlacement(wintypes.HWND(ventana), ctypes.byref(p))
    p.rasgos, p.estado, p.caja = 0, sitio[0], wintypes.RECT(*sitio[1:])
    user32.SetWindowPlacement(wintypes.HWND(ventana), ctypes.byref(p))


def _en_el_pc(ruta: str) -> str:
    """Office da la dirección de internet de lo que está en OneDrive: aquí, la del archivo en el PC."""
    if not ruta.lower().startswith("http"):
        return ruta
    raiz = r"Software\SyncEngines\Providers\OneDrive"
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, raiz) as k:
        for i in range(winreg.QueryInfoKey(k)[0]):
            with contextlib.suppress(OSError), winreg.OpenKey(k, winreg.EnumKey(k, i)) as c:
                nube, aqui = (winreg.QueryValueEx(c, n)[0] for n in ("UrlNamespace", "MountPoint"))
                if nube and ruta.lower().startswith(nube.lower()):
                    return str(Path(aqui, *filter(None, unquote(ruta[len(nube):]).split("/"))))
    return ""


def _pid(ventana: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(ventana), ctypes.byref(pid))
    return pid.value


def _aplicacion(pid: int, exe: str) -> str:
    """Las de la tienda no se abren por su archivo, sino por su nombre de paquete."""
    if "\\windowsapps\\" not in exe.lower():
        return exe
    nombre, largo = ctypes.create_unicode_buffer(300), ctypes.c_uint32(300)
    proceso = kernel32.OpenProcess(0x1000, False, pid)
    try:
        return "shell:AppsFolder\\" + nombre.value if not kernel32.GetApplicationUserModelId(wintypes.HANDLE(proceso), ctypes.byref(largo), nombre) else exe
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(proceso))


def _del_bloc(dichos: list[str]) -> list[str]:
    """El Bloc de notas nuevo no recibe la ruta a la vista, sino dentro de un paquete."""
    for a in dichos:
        if a.startswith("/SESSION:"):
            with contextlib.suppress(ValueError):
                crudo = base64.b64decode(a[9:] + "=" * (-len(a[9:]) % 4))
                if (i := crudo.find(":\\".encode("utf-16-le"))) >= 2:
                    return [crudo[i - 2:].decode("utf-16-le", "ignore").split("\0")[0]]
    return []


def mirar() -> tuple[list[dict], list[str]]:
    """Las ventanas, de delante hacia atrás: {v, tipo, abre, sitio, programa}. Y los programas de los que no se pudo saber qué tienen abierto."""
    codigo, salida = powershell(_QUE_TIENEN, 25)
    try:
        cuentan = [c for c in json.loads(salida or "[]") if c.get("abre")] if not codigo else []
    except ValueError:
        cuentan = []
    puestos, dudas = [], []
    for v, titulo, programa in ventanas.listar():
        if bordes.juego(v):
            continue
        comun = {"v": v, "sitio": donde(v), "programa": programa}
        suyo = [(c["tipo"], _en_el_pc(c["abre"])) for c in cuentan if c["v"] == v]
        if suyo:
            puestos += [{**comun, "tipo": t, "abre": [r]} for t, r in suyo if r and Path(r).exists()]
            dudas += [programa] * (not any(r and Path(r).exists() for _, r in suyo))  # sin guardar todavía
            continue
        if programa in NAVEGADORES:
            if _PRIVADA.search(titulo):
                continue  # la abrió así para que no quede en ninguna parte
            with contextlib.suppress(Rechazada):
                if paginas := [d for d in botones.direcciones(v) if d.startswith(("http://", "https://", "file:///"))]:
                    puestos.append({**comun, "tipo": "paginas", "abre": paginas[:30]})
                    continue
            dudas.append(programa)
            continue
        try:
            p = psutil.Process(pid := _pid(v))
            exe, dichos = p.exe(), p.cmdline()[1:]
        except psutil.Error:
            continue
        if exe.lower().endswith(("\\explorer.exe", "\\applicationframehost.exe")):
            continue
        archivos = [a for a in [*dichos, *_del_bloc(dichos)] if re.match(r"[A-Za-z]:\\", a) and Path(a).is_file() and Path(a).suffix.lower() not in (".exe", ".dll")]
        if archivos:
            puestos.append({**comun, "tipo": "archivo", "abre": archivos[:1]})
        else:
            puestos.append({**comun, "tipo": "programa", "abre": [_aplicacion(pid, exe)]})
    return puestos, dudas


def abrir_programa(cual: str) -> None:
    subprocess.Popen(["explorer.exe", cual])  # así no queda como hijo de Lena, ni se cierra con ella
