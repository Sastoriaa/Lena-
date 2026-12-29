"""Le dice a Windows qué canción pone Lena.

Nuclear suena en otro escritorio, y Windows solo cuenta la música de este: sin esto no la ven el panel de volumen, los widgets ni la barra. Lena la
anuncia en su nombre, con carátula y minuto, y recibe los botones que le opriman. No instala nada: habla con WinRT directamente.
"""

import ctypes
import logging
import re
import threading
import time
import uuid
from ctypes import wintypes
from pathlib import Path

from comun import DATOS

QUIEN, FOTO, ESPERA = "Lena", DATOS / "musica/caratula.jpg", 0.7
SUENA, PAUSA, CERRADA = 3, 4, 0
_BOTONES = {0: "reanudar", 1: "pausar", 6: "siguiente", 7: "anterior"}
_CAMBIO, _SALIR = 0x8001, 0x12  # mensajes: hay algo nuevo que anunciar, y ya no más
_LISTO, _NO_LA_TIENE = 0, -2147467262

combase, shcore, user32, shell32 = ctypes.OleDLL("combase"), ctypes.OleDLL("shcore"), ctypes.WinDLL("user32"), ctypes.OleDLL("shell32")
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, *[ctypes.c_int] * 4, *[ctypes.c_void_p] * 4]
user32.DestroyWindow.argtypes = [wintypes.HWND]


class _Guid(ctypes.Structure):
    _fields_ = [("bytes", ctypes.c_ubyte * 16)]

    def __init__(self, texto: str = ""):
        super().__init__()
        if texto:
            self.bytes[:] = uuid.UUID(texto).bytes_le


_CONTROLES = "99fa3ff4-1742-42a6-902e-087d41f965ec"
_CONTROLES2 = "ea98d2f6-7f3c-4af2-a586-72889808efb1"
_PARA_VENTANA = "ddb0472d-c911-4a1f-86d9-dc3d71a95f5a"
_BOTON = "b7f47116-a56f-4dc8-9e11-92031f4a87c2"
_MOVER = "b4493f88-eb28-4961-9c14-335e44f3e125"
_TIEMPOS = "5125316a-c3a2-475b-8507-93534dc88f15"
_FLUJO, _FLUJOS = "905a0fe1-bc53-11df-8c49-001e4fc686da", "857309dc-3fbf-4e7d-986f-ef3b1a07a964"
_CLASE = "Windows.Media.SystemMediaTransportControls"
_CUALQUIERA = {uuid.UUID("00000000-0000-0000-c000-000000000046"), uuid.UUID("94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90")}  # IUnknown y IAgileObject


def _de_evento(argumentos: str, id_: str) -> uuid.UUID:
    """El nombre que WinRT le calcula al que recibe cada evento: sale de los tipos que lleva."""
    firma = f"pinterface({{9de1c534-6ae1-11e0-84e1-18a905bcc53f}};rc({_CLASE};{{{_CONTROLES}}});rc(Windows.Media.{argumentos};{{{id_}}}))"
    return uuid.uuid5(uuid.UUID("11f47ad5-7b73-42c0-abae-878b1e16adee"), firma)


class _Puntero:
    """Un objeto de Windows. Se suelta solo cuando ya nadie lo usa."""

    def __init__(self, p: int):
        self.p = p

    def __del__(self):
        if self.p:
            self(2)

    def __call__(self, n: int, *valores):
        """Llama a su función número `n`. Cada valor va con su tipo de C, o es otro objeto de estos, que así no se suelta antes de tiempo."""
        tabla = ctypes.cast(ctypes.cast(self.p, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        vuelve = ctypes.c_ulong if n in (1, 2) else ctypes.HRESULT
        tipos = [type(v) if isinstance(v, ctypes._SimpleCData) else ctypes.c_void_p for v in valores]
        return ctypes.WINFUNCTYPE(vuelve, ctypes.c_void_p, *tipos)(tabla[n])(self.p, *(getattr(v, "p", v) for v in valores))

    def dame(self, n: int, *antes) -> "_Puntero":
        sale = ctypes.c_void_p()
        self(n, *antes, ctypes.byref(sale))
        return _Puntero(sale.value)

    def como(self, id_: str) -> "_Puntero":
        return self.dame(0, ctypes.byref(_Guid(id_)))


class _Texto:
    def __init__(self, texto: str):
        self.p = ctypes.c_void_p()
        combase.WindowsCreateString(ctypes.c_wchar_p(texto), len(texto.encode("utf-16-le")) // 2, ctypes.byref(self.p))

    def __del__(self):
        combase.WindowsDeleteString(self.p)


def _fabrica(clase: str, id_: str) -> _Puntero:
    p, nombre = ctypes.c_void_p(), _Texto(clase)
    combase.RoGetActivationFactory(nombre.p, ctypes.byref(_Guid(id_)), ctypes.byref(p))
    return _Puntero(p.value)


class _Oyente:
    """Lo que Windows llama cuando oprimen un botón. Vive lo que viva Lena."""

    _de_id = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p))
    _de_cuenta = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
    _de_aviso = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

    def __init__(self, suyo: uuid.UUID, id_: str, tipo, hacer):
        def es(yo, cual, sale):
            si = uuid.UUID(bytes_le=bytes(cual[0].bytes)) in {suyo, *_CUALQUIERA}
            sale[0] = yo if si else None
            return _LISTO if si else _NO_LA_TIENE

        def aviso(_yo, _quien, datos):
            try:
                valor, p = tipo(), _Puntero(datos)
                try:
                    q = p.como(id_)
                finally:
                    p.p = 0  # es de Windows, no nuestro
                q(6, ctypes.byref(valor))
                threading.Thread(target=hacer, args=(valor.value,), daemon=True).start()
            except OSError:
                logging.exception("Un botón de la música")
            return _LISTO
        self._funciones = self._de_id(es), self._de_cuenta(lambda _: 2), self._de_cuenta(lambda _: 1), self._de_aviso(aviso)
        self._tabla = (ctypes.c_void_p * 4)(*(ctypes.cast(f, ctypes.c_void_p).value for f in self._funciones))
        self._objeto = ctypes.c_void_p(ctypes.addressof(self._tabla))
        self.p = ctypes.addressof(self._objeto)


class Anuncio:
    def __init__(self, al_oprimir, al_mover):
        """`al_oprimir`: reanudar, pausar, siguiente o anterior. `al_mover`: a qué segundo."""
        self._oyentes = (_Oyente(_de_evento("SystemMediaTransportControlsButtonPressedEventArgs", _BOTON), _BOTON, ctypes.c_int,
                                 lambda b: b in _BOTONES and al_oprimir(_BOTONES[b])),
                         _Oyente(_de_evento("PlaybackPositionChangeRequestedEventArgs", _MOVER), _MOVER, ctypes.c_int64, lambda t: al_mover(t / 1e7)))
        self._hilo, self._que, self._candado, self._foto_de = 0, None, threading.Lock(), ""

    def con_foto(self, direccion: str, titulo: str, artista: str, suena: bool, segundo: float, dura: float, al_bajar=lambda: None) -> None:
        """Con su carátula si ya la tiene o llega de una. Si se demora, la anuncia sin ella y avisa con `al_bajar` para que la anuncien otra vez."""
        if direccion and direccion != self._foto_de:
            self._foto_de, self._bajada, antes = direccion, None, time.monotonic()
            hilo = threading.Thread(target=self._traer, args=(direccion, al_bajar), name="carátula", daemon=True)
            hilo.start()
            hilo.join(ESPERA)  # así casi siempre cambia de una vez, y no primero el nombre y después la foto
            segundo += (time.monotonic() - antes) * suena
        self.poner(titulo, artista, suena, segundo, dura, foto=self._bajada if direccion else None)

    def tiene(self, direccion: str) -> bool:
        return direccion == self._foto_de and self._bajada is not None

    def _traer(self, direccion: str, al_bajar) -> None:
        self._cual = (self._cual + 1) % 4  # las de antes las puede estar leyendo alguien
        foto = bajar(direccion, FOTO.with_name(f"caratula-{self._cual}.jpg"))
        if direccion == self._foto_de:  # si no, ya va en otra canción
            self._bajada = foto
            al_bajar()

    _cual, _bajada = 0, None

    def poner(self, titulo: str, artista: str, suena: bool, segundo: float = 0, dura: float = 0, disco: str = "", foto: Path | None = None) -> None:
        with self._candado:
            self._que = (titulo, artista, disco, foto, suena, segundo, dura)
            if self._hilo:
                user32.PostThreadMessageW(self._hilo, _CAMBIO, 0, 0)
                return
            listo = threading.Event()
            threading.Thread(target=self._vivir, args=(listo,), name="anuncio", daemon=True).start()
            listo.wait(5)

    def quitar(self) -> None:
        self._foto_de = ""
        with self._candado:
            if self._hilo:
                user32.PostThreadMessageW(self._hilo, _SALIR, 0, 0)
                self._hilo = 0

    def _vivir(self, listo: threading.Event) -> None:
        ventana = None
        try:
            combase.RoInitialize(1)
            m = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(m), None, 0, 0, 0)  # desde aquí se le pueden dejar mensajes
            ventana = user32.CreateWindowExW(0x80, "Static", QUIEN, 0x80000000, 0, 0, 0, 0, None, None, None, None)  # nunca se ve
            _ponerle_nombre(ventana)
            controles = _fabrica(_CLASE, _PARA_VENTANA).dame(6, wintypes.HWND(ventana), ctypes.byref(_Guid(_CONTROLES)))
            otros = controles.como(_CONTROLES2)
            for n in (11, 13, 17, 25, 27):  # encendidos, y los botones de seguir, pausar, anterior y siguiente
                controles(n, ctypes.c_bool(True))
            fichas = [ctypes.c_int64(), ctypes.c_int64()]
            controles(32, self._oyentes[0], ctypes.byref(fichas[0]))
            otros(13, self._oyentes[1], ctypes.byref(fichas[1]))
            cual = self._anunciar(controles, otros, None)
            self._hilo = ctypes.windll.kernel32.GetCurrentThreadId()
            listo.set()
            while user32.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
                if m.message == _CAMBIO:
                    cual = self._anunciar(controles, otros, cual)
                user32.DispatchMessageW(ctypes.byref(m))
            controles(33, fichas[0])
            otros(14, fichas[1])
            controles(7, ctypes.c_int(CERRADA))
            controles(11, ctypes.c_bool(False))
        except OSError as e:  # solo es para mostrarla: la música sigue
            logging.warning("No pude anunciar la canción: %s", e)
        finally:
            self._hilo = 0
            listo.set()
            if ventana:
                user32.DestroyWindow(ventana)

    def _anunciar(self, controles: _Puntero, otros: _Puntero, antes):
        """Devuelve la canción, para no volver a escribirla si solo cambió el minuto."""
        titulo, artista, disco, foto, suena, segundo, dura = self._que
        controles(7, ctypes.c_int(SUENA if suena else PAUSA))
        if (cual := (titulo, artista, disco, foto)) != antes:
            cartel = controles.dame(8)
            cartel(16)
            cartel(7, ctypes.c_int(1))
            datos, textos = cartel.dame(12), [_Texto(x) for x in (titulo, artista, disco)]
            datos(7, textos[0])
            datos(11, textos[1])
            datos.como("00368462-97d3-44b9-b00f-008afcefaf18")(7, textos[2])
            if foto:
                p = ctypes.c_void_p()
                shcore.CreateRandomAccessStreamOnFile(ctypes.c_wchar_p(str(foto)), 0, ctypes.byref(_Guid(_FLUJO)), ctypes.byref(p))
                flujo = _Puntero(p.value)
                cartel(11, _fabrica("Windows.Storage.Streams.RandomAccessStreamReference", _FLUJOS).dame(8, flujo))
            cartel(17)
        if dura > 0:
            p, nombre = ctypes.c_void_p(), _Texto("Windows.Media.SystemMediaTransportControlsTimelineProperties")
            combase.RoActivateInstance(nombre.p, ctypes.byref(p))
            tiempos = _Puntero(p.value).como(_TIEMPOS)
            for n, s in ((7, 0), (9, dura), (11, 0), (13, dura), (15, min(segundo, dura))):
                tiempos(n, ctypes.c_int64(int(s * 1e7)))
            otros(12, tiempos)
        return cual


def bajar(direccion: str, donde: Path) -> Path | None:
    """Cuadrada, que es como la muestran todos."""
    import requests
    from PySide6.QtGui import QImage

    try:
        r = requests.get(re.sub(r"=w\d+-h\d+", "=w544-h544", direccion), timeout=5)
        r.raise_for_status()
        foto = QImage.fromData(r.content)
        if foto.isNull():
            return None
        ancho, alto = foto.width(), foto.height()
        if "ytimg.com" in direccion and alto * 4 == ancho * 3:  # la de un video trae franjas negras arriba y abajo
            alto = ancho * 9 // 16
        lado = min(ancho, alto)
        foto = foto.copy((ancho - lado) // 2, (foto.height() - lado) // 2, lado, lado)
        donde.parent.mkdir(parents=True, exist_ok=True)
        return donde if foto.save(str(donde), "JPG", 90) else None
    except (OSError, ValueError) as e:
        logging.info("Sin carátula: %s", type(e).__name__)
        return None


class _Propiedad(ctypes.Structure):
    _fields_ = [("cual", _Guid), ("n", wintypes.DWORD)]


class _Valor(ctypes.Structure):
    _fields_ = [("tipo", ctypes.c_ushort), ("_", ctypes.c_ushort * 3), ("texto", ctypes.c_wchar_p), ("__", ctypes.c_void_p)]


def _ponerle_nombre(ventana: int) -> None:
    """Para que Windows diga que la pone Lena, y no Python."""
    p = ctypes.c_void_p()
    shell32.SHGetPropertyStoreForWindow(wintypes.HWND(ventana), ctypes.byref(_Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")), ctypes.byref(p))
    guarda, valor = _Puntero(p.value), _Valor(31, (ctypes.c_ushort * 3)(), QUIEN, None)
    guarda(6, ctypes.byref(_Propiedad(_Guid("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3"), 5)), ctypes.byref(valor))
    guarda(7)
