"""Micrófono limpio: la voz del micrófono de verdad pasa por DeepFilterNet3 y sale por uno virtual, el que usan las demás apps.

Lena no lo usa: con filtro se le entiende peor. Corre aparte de ella, así que cerrarla no deja mudo a nadie.
`prender` lo deja para siempre, también al encender el PC; `apagar` devuelve el micrófono de verdad.
"""

import contextlib
import ctypes as C
import json
import logging
import msvcrt
import subprocess
import sys
import threading
import time
import winreg
from ctypes import wintypes
from pathlib import Path

import numpy as np

LENA = Path.home() / ".lena"
DLL = LENA / "programas/DeepFilterNet/DeepFilterNet.dll"
AJUSTES, CANDADO, REGISTRO = LENA / "microfono-limpio.json", LENA / "microfono-limpio.abierto", LENA / "microfono-limpio.log"
VIRTUAL, ENTRADA, SALIDA = "VB-Audio Virtual Cable", "CABLE Input (VB-Audio Virtual Cable)", "CABLE Output (VB-Audio Virtual Cable)"
RITMO, TROZO = 48_000, 480  # diez milésimas de segundo: lo que el filtro procesa de una vez
COLCHON = 960  # lo que se guarda para que un tropiezo del PC no se oiga
SUELTO = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP


def ajustes() -> dict:
    try:
        return dict(json.loads(AJUSTES.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def guardar(**cambios) -> None:
    nuevo = AJUSTES.with_suffix(".nuevo")
    nuevo.write_text(json.dumps(ajustes() | cambios, ensure_ascii=False), encoding="utf-8")
    nuevo.replace(AJUSTES)


# ---------- Los micrófonos de Windows ----------

def microfonos() -> dict[str, str]:
    """Los que están conectados: su nombre y cómo los identifica Windows."""
    hay, donde = {}, r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Capture"
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, donde) as todos:
        for i in range(winreg.QueryInfoKey(todos)[0]):
            cual = winreg.EnumKey(todos, i)
            with contextlib.suppress(OSError), winreg.OpenKey(todos, cual) as uno, winreg.OpenKey(uno, "Properties") as p:
                if winreg.QueryValueEx(uno, "DeviceState")[0] == 1:
                    nombre, aparato = (winreg.QueryValueEx(p, x)[0] for x in ("{a45c254e-df1c-4efd-8020-67d146a850e0},2", "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"))
                    hay[f"{nombre} ({aparato})"] = "{0.0.1.00000000}." + cual
    return hay


_LISTA = "BCDE0395-E52F-467C-8E3D-C4579291692E", "A95664D2-9614-4F35-A746-DE8DB63617E6"  # la de aparatos de sonido


def _guid(texto: str):
    g = (C.c_ubyte * 16)()
    C.oledll.ole32.CLSIDFromString("{" + texto + "}", g)
    return g


def _llamar(objeto, metodo: int, *datos) -> None:
    tabla = C.cast(objeto, C.POINTER(C.POINTER(C.c_void_p)))[0]
    if (r := C.WINFUNCTYPE(C.c_long, C.c_void_p, *(type(d) for d in datos))(tabla[metodo])(objeto, *datos)) < 0:
        raise OSError(f"Windows no dejó cambiar el sonido: {r & 0xFFFFFFFF:#x}")


@contextlib.contextmanager
def _objeto(clase: str, interfaz: str):
    C.windll.ole32.CoInitializeEx(None, 0)
    o = C.c_void_p()
    C.oledll.ole32.CoCreateInstance(_guid(clase), None, 23, _guid(interfaz), C.byref(o))
    try:
        yield o
    finally:
        _llamar(o, 2)


def predeterminado(papel: int = 0) -> str:
    """Cómo identifica Windows al micrófono que usa ahora. Papeles: 0 y 1, todo; 2, las llamadas."""
    with _objeto(*_LISTA) as e:
        d, texto = C.c_void_p(), C.c_wchar_p()
        _llamar(e, 4, C.c_int(1), C.c_int(papel), C.pointer(d))
        _llamar(d, 5, C.pointer(texto))
        _llamar(d, 2)
        return str(texto.value)


def lo_usan(cual: str) -> bool:
    """Si alguna app está oyendo ese micrófono en este momento."""
    aparato, sesiones, lista, cuantas = C.c_void_p(), C.c_void_p(), C.c_void_p(), C.c_int()
    with _objeto(*_LISTA) as e:
        try:
            _llamar(e, 5, C.c_wchar_p(cual), C.pointer(aparato))
            _llamar(aparato, 3, C.pointer(_guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")), C.c_uint(23), C.c_void_p(), C.pointer(sesiones))
            _llamar(sesiones, 5, C.pointer(lista))
            _llamar(lista, 3, C.pointer(cuantas))
            for i in range(cuantas.value):
                una, como = C.c_void_p(), C.c_int()
                _llamar(lista, 4, C.c_int(i), C.pointer(una))
                _llamar(una, 3, C.pointer(como))
                _llamar(una, 2)
                if como.value == 1:
                    return True
            return False
        finally:
            for o in (lista, sesiones, aparato):
                if o:
                    _llamar(o, 2)


def poner(cual: str) -> None:
    with _objeto("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9", "F8679F50-850A-41CF-9C72-430F290290C8") as o:
        for papel in range(3):
            _llamar(o, 13, C.c_wchar_p(cual), C.c_int(papel))


def el_de_verdad() -> str | None:
    """El que tenía antes de prenderlo o, si lo desconectó, otro que haya."""
    hay = [n for n in microfonos() if VIRTUAL not in n]
    suyo = ajustes().get("microfono")
    return suyo if suyo in hay else hay[0] if hay else None


# ---------- El filtro ----------

class _Efecto(C.Structure):
    pass


_DESPACHO = C.CFUNCTYPE(C.c_ssize_t, C.POINTER(_Efecto), C.c_int32, C.c_int32, C.c_ssize_t, C.c_void_p, C.c_float)
_PROCESO = C.CFUNCTYPE(None, C.POINTER(_Efecto), C.POINTER(C.c_void_p), C.POINTER(C.c_void_p), C.c_int32)
_ANFITRION = C.CFUNCTYPE(C.c_ssize_t, C.c_void_p, C.c_int32, C.c_int32, C.c_ssize_t, C.c_void_p, C.c_float)
_Efecto._fields_ = [
    ("marca", C.c_int32), ("despacho", _DESPACHO), ("viejo", C.c_void_p), ("poner", C.c_void_p), ("leer", C.c_void_p),
    *((n, C.c_int32) for n in ("programas", "ajustes", "entradas", "salidas", "avisos")), ("r1", C.c_ssize_t), ("r2", C.c_ssize_t),
    *((n, C.c_int32) for n in ("demora", "c1", "c2")), ("c3", C.c_float), ("objeto", C.c_void_p), ("suyo", C.c_void_p),
    ("id", C.c_int32), ("version", C.c_int32), ("procesar", _PROCESO), ("doble", C.c_void_p), ("futuro", C.c_char * 56)]


class Filtro:
    """DeepFilterNet3, que viene como un efecto VST2."""

    def __init__(self, dll: Path = DLL):
        self._anfitrion = _ANFITRION(lambda _e, orden, *_: 2400 if orden == 1 else 0)
        self._dll = C.CDLL(str(dll))
        abrir = self._dll.VSTPluginMain
        abrir.restype, abrir.argtypes = C.POINTER(_Efecto), [_ANFITRION]
        self._e = abrir(self._anfitrion)
        if not self._e or self._e.contents.marca != 0x56737450:
            raise OSError("El filtro no abrió")
        for orden, valor, decimal in ((0, 0, 0.0), (10, 0, float(RITMO)), (11, TROZO, 0.0), (12, 1, 0.0)):  # abrir, ritmo, tamaño y arrancar
            self._e.contents.despacho(self._e, orden, 0, valor, None, decimal)
        self._entra, self._sale = np.zeros((2, TROZO), np.float32), np.zeros((2, TROZO), np.float32)
        self._pe, self._ps = ((C.c_void_p * 2)(*(x[k].ctypes.data for k in (0, 1))) for x in (self._entra, self._sale))

    def __call__(self, voz: np.ndarray) -> np.ndarray:
        self._entra[:] = voz
        self._e.contents.procesar(self._e, self._pe, self._ps, TROZO)
        return self._sale[0].copy()


class Paso:
    """Entre el micrófono y el cable. Cada uno lleva su propio reloj: si uno se adelanta, estira o encoge un pelo el sonido."""

    def __init__(self, filtro):
        self.filtro, self.cola, self.candado = filtro, np.zeros(0, np.float32), threading.Lock()
        self.lista, self.media, self.cortes, self.ultimo = False, float(COLCHON), 0, time.monotonic()
        self.descansa = False  # nadie está oyendo: no hace falta filtrar

    def entra(self, datos, _n=0, _tiempo=None, _estado=None) -> None:
        limpia = datos[:, 0].copy() if self.descansa else self.filtro(datos[:, 0])
        with self.candado:
            self.cola = np.concatenate([self.cola, limpia])[-RITMO // 5:]
        self.ultimo = time.monotonic()

    def sale(self, salida, n: int, _tiempo=None, _estado=None) -> None:
        with self.candado:
            hay = len(self.cola)
            if not self.lista and hay < COLCHON + n or hay < n + 1:
                self.cortes += self.lista
                self.lista = False
                salida[:] = 0
                return
            if not self.lista or hay > COLCHON * 4 + n:  # al empezar, o tras un tropiezo: lo viejo no le sirve a nadie
                self.cola, self.lista, self.media = self.cola[-(COLCHON + n):], True, float(COLCHON)
            self.media += .02 * (len(self.cola) - n - self.media)
            toma = n + (self.media > COLCHON + 120) - (self.media < COLCHON - 120)
            trozo, self.cola = self.cola[:toma], self.cola[toma:]
        salida[:] = (trozo if toma == n else np.interp(np.linspace(0, toma - 1, n), np.arange(toma), trozo))[:, None]


# ---------- El trabajo ----------

def _abrir(sd, clase, nombre: str, **mas):
    """Con el formato propio del aparato si se puede: que Windows lo convierta cuesta quince milésimas."""
    lado = "max_input_channels" if clase is sd.InputStream else "max_output_channels"
    for i, d in enumerate(sd.query_devices()):
        if d["name"] == nombre and d[lado] and "WASAPI" in sd.query_hostapis(d["hostapi"])["name"]:
            return clase(device=i, samplerate=RITMO, blocksize=TROZO, dtype="float32", latency="low", channels=d[lado],
                         extra_settings=sd.WasapiSettings(auto_convert=d["default_samplerate"] != RITMO), **mas)
    raise OSError(f"No está {nombre}")


def trabajar() -> None:
    """Pasa la voz hasta que se cierre quien lo vigila."""
    import psutil
    import sounddevice as sd

    threading.Thread(target=lambda: (sys.stdin.read(), C.windll.kernel32.ExitProcess(0)), daemon=True).start()
    psutil.Process().nice(psutil.HIGH_PRIORITY_CLASS)  # un juego no puede dejarle la voz a trozos
    filtro, dicho = Filtro(), ""
    while True:
        try:
            if not (cual := el_de_verdad()):
                raise OSError("No hay ningún micrófono conectado")
            paso = Paso(filtro)
            with _abrir(sd, sd.InputStream, cual, callback=paso.entra), _abrir(sd, sd.OutputStream, ENTRADA, callback=paso.sale):
                logging.info("Limpiando %s", cual)
                dicho, cortes, virtual = "", 0, microfonos()[SALIDA]
                while time.monotonic() - paso.ultimo < 3:
                    paso.descansa = not lo_usan(virtual)
                    time.sleep(.4)
                    if paso.cortes > cortes + 20:
                        logging.info("Se cortó %d veces", paso.cortes - cortes)
                        cortes = paso.cortes
            raise OSError("El micrófono dejó de dar sonido")
        except Exception as e:  # desconectado, ocupado, o el PC viene de estar suspendido
            if str(e) != dicho:
                logging.warning("%s", e)
                dicho = str(e)
            time.sleep(2)
            with contextlib.suppress(Exception):  # la lista de aparatos se lee una sola vez
                sd._terminate()
                sd._initialize()


def vigilar() -> None:
    """Lo mantiene andando. Si no hay manera, devuelve el micrófono de verdad: peor que el ruido es que nadie lo oiga."""
    with CANDADO.open("w") as c:
        try:
            msvcrt.locking(c.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return  # ya hay uno
        seguidas = 0
        while ajustes().get("encendido"):
            desde = time.monotonic()
            hijo = subprocess.Popen([sys.executable, "-X", "utf8", __file__, "trabajar"], stdin=subprocess.PIPE)
            while hijo.poll() is None and ajustes().get("encendido"):
                time.sleep(.5)
            if hijo.poll() is None:
                hijo.stdin.close()
                hijo.wait(5)
                return
            seguidas = seguidas + 1 if time.monotonic() - desde < 60 else 1
            logging.error("Se cerró solo (código %s)", hijo.returncode)
            if seguidas == 3:
                logging.error("No arranca: devuelvo el micrófono de verdad")
                apagar()
                return


# ---------- Lo que se le pide ----------

def _acceso() -> Path:
    from win32com.client import Dispatch
    return Path(Dispatch("WScript.Shell").SpecialFolders("Startup")) / "Micrófono limpio.lnk"


def _andando() -> bool:
    try:
        with CANDADO.open("w") as c:
            msvcrt.locking(c.fileno(), msvcrt.LK_NBLCK, 1)
            c.seek(0)
            msvcrt.locking(c.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    except OSError:
        return True


def prender() -> str:
    from win32com.client import Dispatch

    hay = microfonos()
    if SALIDA not in hay or not DLL.exists():
        return "No está instalado: falta VB-CABLE o el filtro. Sigue con el micrófono de siempre."
    ahora = next((n for n, i in hay.items() if i.lower() == predeterminado().lower()), "")
    guardar(encendido=True, **({"microfono": ahora} if ahora and VIRTUAL not in ahora else {}))
    if not el_de_verdad():
        return "No hay ningún micrófono conectado."
    python = Path(sys.executable).with_name("pythonw.exe")
    acceso = Dispatch("WScript.Shell").CreateShortcut(str(_acceso()))
    acceso.TargetPath, acceso.Arguments, acceso.WorkingDirectory = str(python), f'-X utf8 "{Path(__file__).resolve()}" vigilar', str(LENA)
    acceso.Description = "Quita el ruido del micrófono para las demás apps"
    acceso.Save()
    if not _andando():
        subprocess.Popen([python, "-X", "utf8", Path(__file__).resolve(), "vigilar"], cwd=LENA, creationflags=SUELTO, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    poner(hay[SALIDA])
    return f"El filtro quedó prendido sobre {el_de_verdad()}. Las apps que usan el micrófono predeterminado ya lo reciben sin ruido."


def apagar() -> str:
    guardar(encendido=False)
    if (cual := el_de_verdad()) and VIRTUAL in next((n for n, i in microfonos().items() if i.lower() == predeterminado().lower()), VIRTUAL):
        poner(microfonos()[cual])
    with contextlib.suppress(Exception):
        _acceso().unlink()
    return "El filtro quedó apagado y el micrófono es el de siempre."


def estado() -> str:
    usa = next((n for n, i in microfonos().items() if i.lower() == predeterminado().lower()), "ninguno")
    return f"El filtro está {'prendido' if _andando() else 'apagado'}. Windows usa el micrófono {usa}."


def comparar(segundos: int = 8) -> str:
    """Lo graba y se lo pone sin filtro y con él. No guarda nada."""
    import sounddevice as sd

    if not (cual := el_de_verdad()):
        return "No hay ningún micrófono conectado."
    filtro = Filtro()
    print(f"Habla {segundos} segundos, y deja una pausa con el ruido de siempre...", flush=True)
    trozos: list[np.ndarray] = []
    with _abrir(sd, sd.InputStream, cual, callback=lambda datos, *_: trozos.append(datos[:, 0].copy())):
        time.sleep(segundos)
    voz = np.concatenate(trozos)
    limpia = np.concatenate([filtro(voz[i:i + TROZO]) for i in range(0, len(voz) - TROZO + 1, TROZO)])
    fuerza = min(4.0, .8 / max(1e-3, float(np.abs(voz).max())))  # las dos igual de fuertes, o no se pueden comparar
    for nombre, x in (("Sin filtro", voz), ("Con filtro", limpia)):
        print(nombre, flush=True)
        sd.play(x * fuerza, RITMO, blocking=True)
        time.sleep(.5)
    fondo = [20 * np.log10(np.percentile(np.sqrt(np.mean(x[:len(x) // TROZO * TROZO].reshape(-1, TROZO) ** 2, axis=1)), 10) + 1e-6) for x in (voz, limpia)]
    return f"El ruido de fondo bajó {fondo[0] - fondo[1]:.0f} decibeles."


if __name__ == "__main__":
    logging.basicConfig(filename=REGISTRO, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
    que = {f.__name__: f for f in (prender, apagar, estado, comparar, vigilar, trabajar)}[sys.argv[1] if len(sys.argv) > 1 else "estado"]
    try:
        if dice := que():
            print(dice)
    except OSError as e:
        logging.exception("No se pudo")
        sys.exit(f"No se pudo: {e}")
