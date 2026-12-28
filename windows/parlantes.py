"""El sonido que va para los parlantes, tal como lo entrega Windows («loopback»)."""

import ctypes
from ctypes import wintypes

import numpy as np

RITMO = 12_000  # muestras por segundo: para el pulso basta


class _Guid(ctypes.Structure):
    _fields_ = [("datos", ctypes.c_ubyte * 16)]

    def __init__(self, texto: str):
        super().__init__()
        ctypes.oledll.ole32.CLSIDFromString("{" + texto + "}", ctypes.byref(self))


class _Formato(ctypes.Structure):
    _pack_ = 1
    _layout_ = "ms"
    _fields_ = [("etiqueta", wintypes.WORD), ("canales", wintypes.WORD), ("ritmo", wintypes.DWORD), ("bytes_segundo", wintypes.DWORD),
                ("bloque", wintypes.WORD), ("bits", wintypes.WORD), ("extra", wintypes.WORD)]


def _llamar(objeto, metodo: int, *argumentos):
    """Un método de un objeto COM, por su lugar en la tabla. Si falla, lanza OSError."""
    tabla = ctypes.cast(objeto, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    tipos = [ctypes.c_void_p, *(type(a) if isinstance(a, ctypes._SimpleCData) else ctypes.c_void_p for a in argumentos)]
    r = ctypes.WINFUNCTYPE(ctypes.c_long, *tipos)(tabla[metodo])(
        objeto, *(a if isinstance(a, ctypes._SimpleCData) else ctypes.cast(a, ctypes.c_void_p) for a in argumentos))
    if r < 0:
        raise OSError(f"Windows no dio el sonido: {r & 0xFFFFFFFF:#x}")
    return r


def _soltar(*objetos) -> None:
    for o in objetos:
        if o:
            _llamar(o, 2)


class Salida:
    """Los parlantes o audífonos que Windows usa ahora. Se abre y se usa siempre desde el mismo hilo."""

    _ENUMERADOR = "BCDE0395-E52F-467C-8E3D-C4579291692E", "A95664D2-9614-4F35-A746-DE8DB63617E6"
    _CLIENTE, _CAPTURA = "1CB9AD4C-DBFA-4C32-B178-C2F568A703B2", "C8ADBD64-E71E-48A0-A4DE-185C395CD317"
    _MEDIDOR, _VOLUMEN = "C02216F6-8C67-4B5B-9D00-D008E73E0064", "5CDF2C82-841E-4546-9722-0CF74078229A"

    def __init__(self, id_: str = ""):
        ctypes.windll.ole32.CoInitializeEx(None, 0)
        self._enumerador, self._equipo, self._medidor, self._volumen = (ctypes.c_void_p() for _ in range(4))
        self._cliente, self._captura = ctypes.c_void_p(), ctypes.c_void_p()
        clase, interfaz = map(_Guid, self._ENUMERADOR)
        ctypes.oledll.ole32.CoCreateInstance(ctypes.byref(clase), None, 1, ctypes.byref(interfaz), ctypes.byref(self._enumerador))
        try:
            if id_:
                _llamar(self._enumerador, 5, ctypes.c_wchar_p(id_), ctypes.byref(self._equipo))
            else:
                _llamar(self._enumerador, 4, ctypes.c_int(0), ctypes.c_int(1), ctypes.byref(self._equipo))
            self._medidor, self._volumen = self._activar(self._MEDIDOR), self._activar(self._VOLUMEN)
        except OSError:
            self.cerrar()
            raise
        self.id = self._id(self._equipo)

    def _activar(self, interfaz: str) -> ctypes.c_void_p:
        objeto = ctypes.c_void_p()
        _llamar(self._equipo, 3, ctypes.byref(_Guid(interfaz)), ctypes.c_uint(1), ctypes.c_void_p(), ctypes.byref(objeto))
        return objeto

    @staticmethod
    def _id(equipo) -> str:
        texto = ctypes.c_wchar_p()
        _llamar(equipo, 5, ctypes.byref(texto))
        id_ = str(texto.value)
        ctypes.windll.ole32.CoTaskMemFree(texto)
        return id_

    def cambio(self) -> bool:
        """Si ahora el sonido sale por otro lado, como al conectar unos audífonos."""
        otro = ctypes.c_void_p()
        _llamar(self._enumerador, 4, ctypes.c_int(0), ctypes.c_int(1), ctypes.byref(otro))
        try:
            return self._id(otro) != self.id
        finally:
            _soltar(otro)

    def nivel(self) -> float:
        """El volumen de lo que suena en este instante, sin escucharlo. Cero si el PC está silenciado."""
        pico, callado = ctypes.c_float(), ctypes.c_int()
        _llamar(self._volumen, 15, ctypes.byref(callado))
        if callado.value:
            return 0.0
        _llamar(self._medidor, 3, ctypes.byref(pico))
        return pico.value

    def escuchar(self, ritmo: int = RITMO) -> None:
        self._cliente = self._activar(self._CLIENTE)
        formato = _Formato(3, 1, ritmo, ritmo * 4, 4, 32, 0)
        # Compartido, de lo que va saliendo, y que Windows lo convierta a este formato.
        _llamar(self._cliente, 3, ctypes.c_int(0), ctypes.c_uint(0x20000 | 0x80000000 | 0x08000000), ctypes.c_longlong(5_000_000),
                ctypes.c_longlong(0), ctypes.byref(formato), ctypes.c_void_p())
        _llamar(self._cliente, 14, ctypes.byref(_Guid(self._CAPTURA)), ctypes.byref(self._captura))
        _llamar(self._cliente, 10)

    def leer(self) -> np.ndarray:
        """Lo que sonó desde la última vez."""
        trozos, datos, cuantas, avisos = [], ctypes.c_void_p(), ctypes.c_uint(), ctypes.c_uint()
        while True:
            _llamar(self._captura, 5, ctypes.byref(cuantas))
            if not cuantas.value:
                return np.concatenate(trozos) if trozos else np.zeros(0, np.float32)
            _llamar(self._captura, 3, ctypes.byref(datos), ctypes.byref(cuantas), ctypes.byref(avisos), ctypes.c_void_p(), ctypes.c_void_p())
            n = cuantas.value
            callado = avisos.value & 2 or not datos.value
            trozos.append(np.zeros(n, np.float32) if callado else
                          np.ctypeslib.as_array(ctypes.cast(datos, ctypes.POINTER(ctypes.c_float)), (n,)).copy())
            _llamar(self._captura, 4, ctypes.c_uint(n))

    def volumen(self, porcentaje: int | None = None) -> int:
        """Lo pone, si se da, y dice en cuánto está."""
        if porcentaje is not None:
            _llamar(self._volumen, 14, ctypes.c_int(0), ctypes.c_void_p())  # que no siga silenciado
            _llamar(self._volumen, 7, ctypes.c_float(porcentaje / 100), ctypes.c_void_p())
        nivel = ctypes.c_float()
        _llamar(self._volumen, 9, ctypes.byref(nivel))
        return round(nivel.value * 100)

    def cerrar(self) -> None:
        if self._cliente:
            _llamar(self._cliente, 11)
        _soltar(self._captura, self._cliente, self._volumen, self._medidor, self._equipo, self._enumerador)
        self._captura = self._cliente = self._volumen = self._medidor = self._equipo = self._enumerador = None
