"""Lo que Windows hace por Lena: programas, carpetas, papelera, portapapeles, volumen, música, energía y claves."""

import contextlib
import ctypes
import json
import os
import re
import subprocess
import time
import winreg
from ctypes import wintypes
from pathlib import Path

from comun import SIN_VENTANA, Rechazada, correr, powershell
from con_que import abrir_con, con_que
from cuidado import EJECUTABLES

NOMBRE = "Windows"
CONSOLA = "PowerShell"
EXPLORADOR = {"explorer.exe"}
user32 = ctypes.windll.user32

# ---------- Programas, carpetas y archivos ----------

# Vacío si no está instalado: entonces se usa el navegador predeterminado.
ZEN = [str(p) for v in ("ProgramFiles", "LOCALAPPDATA") if (p := Path(os.environ.get(v, ""), "Zen Browser", "zen.exe")).is_file()][:1]


def carpetas() -> dict[str, Path]:
    # OneDrive y el idioma de Windows cambian estas rutas, así que se leen del sistema.
    valores = {
        "Escritorio": "Desktop",
        "Documentos": "Personal",
        "Descargas": "{374DE290-123F-4565-9164-39C4925E467B}",
        "Imágenes": "My Pictures",
        "Música": "My Music",
        "Videos": "My Video",
    }
    clave = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    halladas = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, clave) as k:
        for nombre, valor in valores.items():
            try:
                halladas[nombre] = Path(os.path.expandvars(winreg.QueryValueEx(k, valor)[0]))
            except OSError:
                pass
    return halladas


def aplicaciones() -> dict[str, str]:
    """{nombre: cómo abrirla}"""
    codigo, salida = powershell("ConvertTo-Json -Compress @(Get-StartApps)")
    if codigo:
        raise Rechazada("No pude leer la lista de aplicaciones instaladas.")
    return {a["Name"]: a["AppID"] for a in json.loads(salida)}


def abrir_app(cual: str) -> None:
    subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + cual])


def abrir(que: str | Path, con: str = "") -> None:
    """Un archivo, una carpeta o una dirección. Sin `con`, con el programa de siempre."""
    if isinstance(que, Path) and que.is_file() and (con or que.suffix.lower() not in EJECUTABLES) and (cual := con_que(que, con)):
        abrir_con(que, cual)
    else:
        os.startfile(que)


def bajado(p: Path) -> bool:
    """Si vino de internet, y pudo escribirlo cualquiera. Los navegadores le dejan una marca al lado."""
    with contextlib.suppress(OSError):
        if re.search(r"ZoneId=[34]", Path(f"{p}:Zone.Identifier").read_text(encoding="utf-8", errors="replace")):
            return True
    return p.is_relative_to(carpetas().get("Descargas", p))


def a_la_papelera(p: Path) -> None:
    metodo = "DeleteDirectory" if p.is_dir() else "DeleteFile"
    powershell(
        "Add-Type -AssemblyName Microsoft.VisualBasic; "
        f"[Microsoft.VisualBasic.FileIO.FileSystem]::{metodo}"
        "($env:ASISTENTE_RUTA,'OnlyErrorDialogs','SendToRecycleBin')",
        ASISTENTE_RUTA=str(p),
    )


def de_la_papelera(p: Path) -> bool:
    """La devuelve a su sitio. Windows guarda cada cosa como $R… y, al lado, en $I…, dónde estaba y cuándo se borró."""
    halladas = []
    for ficha in Path(p.anchor, "$Recycle.Bin").glob("S-*/$I*"):
        with contextlib.suppress(OSError, ValueError):
            datos = ficha.read_bytes()
            largo = 28 if datos[0] == 2 else 24  # desde Windows 10, la ruta va con su tamaño delante
            if datos[largo:].decode("utf-16-le").split("\0")[0].lower() == str(p).lower():
                halladas.append((int.from_bytes(datos[16:24], "little"), ficha))
    for _, ficha in sorted(halladas, reverse=True):
        guardada = ficha.with_name("$R" + ficha.name[2:])
        if guardada.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            guardada.rename(p)
            ficha.unlink(missing_ok=True)
            return True
    return False


def ejecutar(comando: str) -> tuple[int, str]:
    return powershell(comando)


def extraer(p: Path, carpeta: Path) -> bool:
    return subprocess.run([Path(os.environ["SystemRoot"], "System32", "tar.exe"), "-xf", p, "-C", carpeta], capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=600, creationflags=SIN_VENTANA).returncode == 0


# Un programa de Office aparte, sin macros ni preguntas. PowerPoint comparte el que esté abierto: ese no se cierra.
_OFICINA_A_PDF = r"""
$ErrorActionPreference = 'Stop'
$de = $env:ASISTENTE_DE; $a = $env:ASISTENTE_A
switch ($env:ASISTENTE_CON) {
  'word' { $w = New-Object -ComObject Word.Application
    try { $w.DisplayAlerts = 0; $w.AutomationSecurity = 3
      $d = $w.Documents.Open($de, $false, $true, $false); $d.ExportAsFixedFormat($a, 17); $d.Close([ref]0) } finally { $w.Quit([ref]0) } }
  'excel' { $x = New-Object -ComObject Excel.Application
    try { $x.DisplayAlerts = $false; $x.AutomationSecurity = 3
      $d = $x.Workbooks.Open($de, 0, $true); $d.ExportAsFixedFormat(0, $a); $d.Close($false) } finally { $x.Quit() } }
  'powerpoint' { $p = New-Object -ComObject PowerPoint.Application
    try { $p.AutomationSecurity = 3
      $d = $p.Presentations.Open($de, -1, 0, 0); $d.SaveAs($a, 32); $d.Close() } finally { if ($p.Presentations.Count -eq 0) { $p.Quit() } } }
}
'BIEN'
"""


def oficina_a_pdf(p: Path, tipo: str, salida: Path) -> bool:
    return powershell(_OFICINA_A_PDF, 120, ASISTENTE_CON=tipo, ASISTENTE_DE=str(p), ASISTENTE_A=str(salida))[1].endswith("BIEN")


_SELECCION = r"""
$s = New-Object -ComObject Shell.Application; $h = 0
$ventanas = @($s.Windows() | Where-Object { $_.HWND -eq [int64]$env:ASISTENTE_VENTANA })
if ($env:ASISTENTE_VENTANA -eq '0') { $ventanas = @($s.Windows().FindWindowSW(0, $null, 8, [ref]$h, 1)) }
@($ventanas | ForEach-Object { $_.Document.SelectedItems() } | ForEach-Object { $_.Path }) -join "`n"
"""


def seleccion(ventana: int) -> list[Path]:
    """Lo que tiene marcado en esa ventana del Explorador; `0` es el escritorio."""
    _, salida = powershell(_SELECCION, 15, ASISTENTE_VENTANA=str(ventana))
    return [Path(r) for r in salida.splitlines() if re.match(r"[A-Za-z]:\\", r)]


# ---------- Portapapeles ----------

_TEXTO = 13  # texto normal de Windows
kernel32 = ctypes.WinDLL("kernel32")
user32.GetClipboardData.restype = kernel32.GlobalAlloc.restype = kernel32.GlobalLock.restype = ctypes.c_void_p
user32.SetClipboardData.argtypes = (wintypes.UINT, ctypes.c_void_p)
user32.SetClipboardData.restype = ctypes.c_void_p
kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
kernel32.GlobalLock.argtypes = kernel32.GlobalUnlock.argtypes = kernel32.GlobalFree.argtypes = (ctypes.c_void_p,)


@contextlib.contextmanager
def _portapapeles():
    for _ in range(40):  # solo un programa a la vez, y lo sueltan enseguida
        if user32.OpenClipboard(None):
            break
        time.sleep(0.025)
    else:
        raise Rechazada("Otro programa está usando el portapapeles.")
    try:
        yield
    finally:
        user32.CloseClipboard()


def copiado() -> str:
    with _portapapeles():
        if not (h := user32.GetClipboardData(_TEXTO)):
            return ""
        lugar = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(lugar).replace("\r\n", "\n").strip() if lugar else ""
        finally:
            kernel32.GlobalUnlock(h)


def copiar(texto: str) -> None:
    datos = re.sub(r"\r?\n", "\r\n", texto.replace("\0", "")).encode("utf-16-le") + b"\0\0"
    with _portapapeles():
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(2, len(datos))  # 2: que se pueda mover, como lo pide el portapapeles
        ctypes.memmove(kernel32.GlobalLock(h), datos, len(datos))
        kernel32.GlobalUnlock(h)
        if not user32.SetClipboardData(_TEXTO, h):  # si lo acepta, ya es de Windows y él lo suelta
            kernel32.GlobalFree(h)
            raise Rechazada("Windows no dejó copiar eso.")


_u, _k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
_u.GetClipboardData.restype = _u.SetClipboardData.restype = _u.CreateWindowExW.restype = _k.GlobalAlloc.restype = _k.GlobalLock.restype = ctypes.c_void_p
_u.OpenClipboard.argtypes = _u.DestroyWindow.argtypes = _k.GlobalLock.argtypes = _k.GlobalUnlock.argtypes = _k.GlobalSize.argtypes = ctypes.c_void_p,
_u.SetClipboardData.argtypes = wintypes.UINT, ctypes.c_void_p
_u.CreateWindowExW.argtypes = wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4, *[ctypes.c_void_p] * 4
_k.GlobalAlloc.argtypes = wintypes.UINT, ctypes.c_size_t
_k.GlobalSize.restype = ctypes.c_size_t
_CON_DIBUJO = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}  # no son datos sino dibujos de Windows, que los rehace a partir de los demás
_TEXTO = 13


@contextlib.contextmanager
def _abierto():
    """El portapapeles es de uno a la vez. La ventana, que no se ve, es porque Windows pide un dueño para dejar poner algo."""
    duena = _u.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
    try:
        for _ in range(40):
            if _u.OpenClipboard(duena):
                break
            time.sleep(0.025)
        else:
            raise Rechazada("Otro programa está usando el portapapeles.")
        try:
            yield
        finally:
            _u.CloseClipboard()
    finally:
        _u.DestroyWindow(duena)


def _dato(formato: int) -> bytes | None:
    if not (bloque := _u.GetClipboardData(formato)) or not (donde := _k.GlobalLock(bloque)):
        return None
    try:
        return ctypes.string_at(donde, _k.GlobalSize(bloque))
    finally:
        _k.GlobalUnlock(bloque)


@contextlib.contextmanager
def _prestado():
    """Al salir, el portapapeles queda como estaba, con sus imágenes y su formato."""
    antes, formato = [], 0
    with _abierto():
        while formato := _u.EnumClipboardFormats(formato):
            if formato not in _CON_DIBUJO and (dato := _dato(formato)) is not None:
                antes.append((formato, dato))
    try:
        yield
    finally:
        with _abierto():
            _u.EmptyClipboard()
            # Que no salga repetido en el historial de Windows + V.
            for formato, dato in [*antes, (_u.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing"), b"\0")]:
                bloque = _k.GlobalAlloc(2, len(dato) or 1)
                ctypes.memmove(_k.GlobalLock(bloque), dato, len(dato))
                _k.GlobalUnlock(bloque)
                _u.SetClipboardData(formato, bloque)


@contextlib.contextmanager
def en_el_portapapeles(rutas: list[Path]):
    """Los deja como si los hubiera copiado, y al final devuelve lo que tenía."""
    with _prestado():
        codigo, _ = powershell(r"Set-Clipboard -LiteralPath ($env:ASISTENTE_RUTAS -split '\|')", 15, ASISTENTE_RUTAS="|".join(map(str, rutas)))
        if codigo:
            raise Rechazada("Otro programa está usando el portapapeles.")
        yield


def lo_que_copie(pulsar) -> str:
    """El texto que se copia con `pulsar`. Lo que tenía copiado queda como estaba."""
    with _prestado():
        with _abierto():
            _u.EmptyClipboard()
        antes, limite = _u.GetClipboardSequenceNumber(), time.monotonic() + 1.2
        pulsar()
        while _u.GetClipboardSequenceNumber() == antes:
            if time.monotonic() > limite:
                return ""
            time.sleep(0.03)
        time.sleep(0.08)  # algunos ponen un formato y luego los demás
        with _abierto():
            return (_dato(_TEXTO) or b"").decode("utf-16-le", "replace").split("\0")[0].strip()


# ---------- Sonido y música ----------

def volumen(porcentaje: int | None = None) -> int:
    """Lo pone, si se da, y dice en cuánto está."""
    from parlantes import Salida

    try:
        salida = Salida()
        try:
            return salida.volumen(porcentaje)
        finally:
            salida.cerrar()
    except OSError:
        raise Rechazada("No pude cambiar el volumen.") from None


TECLAS_SONIDO = {"silenciar": 0xAD, "bajar_volumen": 0xAE, "subir_volumen": 0xAF}


def mover_volumen(accion: str) -> None:
    """Diez puntos, o silenciar y volver."""
    for _ in range(5 if "volumen" in accion else 1):  # cada pulsación cambia el volumen 2 puntos
        user32.keybd_event(TECLAS_SONIDO[accion], 0, 0, 0)
        user32.keybd_event(TECLAS_SONIDO[accion], 0, 2, 0)


# Usa los controles multimedia de Windows, los mismos del panel de volumen.
_MULTIMEDIA = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$tipo = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
$props = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties,Windows.Media.Control,ContentType=WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and
  $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Esperar($op, $t) { $k = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); if ($k.Wait(3000)) { $k.Result } }
function Otras { @($gestor.GetSessions() | Where-Object { $_.SourceAppUserModelId -ne 'Lena' -and $_.SourceAppUserModelId -notlike 'com.github.th-ch.*' }) }  # lo de Nuclear y Pear lo maneja ella por otro lado
function Sonando { @(Otras | Where-Object { "$($_.GetPlaybackInfo().PlaybackStatus)" -eq 'Playing' }) }
# Un video, a diferencia de una canción, no es de ningún disco.
function Video($estado) { @(Otras | Where-Object { "$($_.GetPlaybackInfo().PlaybackStatus)" -eq $estado } |
  Where-Object { try { -not (Esperar $_.TryGetMediaPropertiesAsync() $props).AlbumTitle } catch { $true } }) }
$gestor = Esperar ($tipo::RequestAsync()) $tipo
$actual = $gestor.GetCurrentSession()
if ($actual -and $actual.SourceAppUserModelId -eq 'Lena') { $actual = @(Otras)[0] }
switch ($env:ASISTENTE_ORDEN) {
  'reanudar'  { if ($actual -and (Esperar $actual.TryPlayAsync() ([bool]))) { 'BIEN' }; exit }
  'siguiente' { if ($actual -and (Esperar $actual.TrySkipNextAsync() ([bool]))) { 'BIEN' }; exit }
  'anterior'  { if ($actual -and (Esperar $actual.TrySkipPreviousAsync() ([bool]))) { 'BIEN' }; exit }
}
if ($env:ASISTENTE_ORDEN -eq 'seguir_video') {
  $v = @(Video 'Paused')[0]; if (-not $v) { $v = $actual }
  if ($v -and (Esperar $v.TryPlayAsync() ([bool]))) { 'BIEN' }; exit
}
if ($env:ASISTENTE_ORDEN -like 'pausar*') {
  $cuales = if ($env:ASISTENTE_ORDEN -eq 'pausar_video') { @(Video 'Playing') }
  if (-not $cuales) { $cuales = @(Sonando) }
  foreach ($s in $cuales) { [void](Esperar $s.TryPauseAsync() ([bool])) }
  'BIEN'; exit
}
"""


def multimedia(orden: str) -> bool:
    return "BIEN" in powershell(_MULTIMEDIA, 25, ASISTENTE_ORDEN=orden)[1]


# ---------- Configuración y energía ----------

CONFIGURACION = {
    "inicio": "", "bluetooth": "bluetooth", "wifi_y_red": "network", "pantalla": "display", "sonido": "sound",
    "notificaciones": "notifications", "aplicaciones": "appsfeatures", "fondo_y_colores": "personalization",
    "actualizaciones": "windowsupdate", "almacenamiento": "storagesense", "energia": "powersleep",
    "microfono": "privacy-microphone",
}


def configurar(seccion: str) -> str:
    os.startfile("ms-settings:" + CONFIGURACION[seccion])
    return "Abrí la configuración de Windows."


def bloquear() -> None:
    user32.LockWorkStation()


def suspender() -> None:
    subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,0,0"], creationflags=SIN_VENTANA)


def apagar(reiniciar: bool, segundos: int) -> None:
    codigo, salida = correr(["shutdown.exe", "/r" if reiniciar else "/s", "/t", str(segundos)], 10)
    if codigo:
        raise Rechazada(f"Windows no lo permitió: {salida}")


def cancelar_apagado() -> bool:
    return correr(["shutdown.exe", "/a"], 10)[0] == 0


# ---------- Claves ----------

class _Bloque(ctypes.Structure):
    _fields_ = [("largo", wintypes.DWORD), ("datos", ctypes.POINTER(ctypes.c_char))]


def _dpapi(funcion: str, datos: bytes) -> bytes:
    entrada = _Bloque(len(datos), ctypes.cast(ctypes.create_string_buffer(datos, len(datos)), ctypes.POINTER(ctypes.c_char)))
    salida = _Bloque()
    if not getattr(ctypes.windll.crypt32, funcion)(ctypes.byref(entrada), None, None, None, None, 1, ctypes.byref(salida)):
        raise Rechazada("Windows no pudo cifrar o leer la clave.")
    try:
        return ctypes.string_at(salida.datos, salida.largo)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(salida.datos, ctypes.c_void_p))


def guardar_secreto(ruta: Path, secreto: str) -> None:
    """Windows lo cifra: solo se puede leer con esta sesión."""
    ruta.write_bytes(_dpapi("CryptProtectData", secreto.encode()))


def leer_secreto(ruta: Path) -> str:
    return _dpapi("CryptUnprotectData", ruta.read_bytes()).decode()
