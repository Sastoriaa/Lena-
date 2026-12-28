"""«¿Qué canción es esta?»: saca del sonido una huella, como la de un dedo, y le pregunta a Shazam de quién es.

La huella son los puntos más altos del dibujo del sonido: cuándo y en qué tono. Con ella no se puede volver a oír lo que
había, así que no sale de aquí ninguna voz. Shazam no ofrece esto oficialmente: si un día lo cambian, deja de funcionar.
"""

import base64
import contextlib
import json
import struct
import time
import urllib.request
import uuid
import zlib

import numpy as np

from comun import Rechazada

MUESTRAS = 16_000
PASO, VENTANA = 128, 2048
PRIMERO, MAXIMO = 7, 12  # segundos: si con los primeros no la reconoce, oye hasta el máximo
_BANDAS = ((250, 520), (520, 1450), (1450, 3500), (3500, 5500))  # hercios
_VECINOS = (-10, -7, -4, -3, 1, 2, 5, 8)                          # tonos de al lado
_MOMENTOS = (-53, -45, *range(-91, -55, 7), *range(-42, -6, 7))   # momentos cercanos, contados desde el último
_ORILLA = 100


def _picos(audio: np.ndarray) -> list[list[tuple[int, int, int]]]:
    """Por cada banda: (momento, fuerza, tono) de lo que sobresale entre lo que tiene cerca."""
    n = len(audio) // PASO
    todo = np.concatenate([np.zeros(VENTANA - PASO), np.clip(audio[:n * PASO], -1, 1) * 32767])
    trozos = np.lib.stride_tricks.sliding_window_view(todo, VENTANA)[::PASO] * np.hanning(VENTANA + 2)[1:-1]
    fuerza = np.maximum(np.abs(np.fft.rfft(trozos)) ** 2 / (1 << 17), 1e-10)
    fuerza = np.concatenate([np.zeros((_ORILLA, fuerza.shape[1])), fuerza])
    # Cada punto fuerte tapa a los flojos que tiene al lado, en tono y en tiempo.
    ancho = fuerza.copy()
    ancho[:, :-2] = np.maximum(np.maximum(fuerza[:, :-2], fuerza[:, 1:-1]), fuerza[:, 2:])
    for k in range(_ORILLA, len(ancho)):
        mayor = ancho[k]
        for antes in (1, 3, 6):
            mayor = ancho[k - antes] = np.maximum(ancho[k - antes], mayor)
    tonos = np.arange(10, 1015)
    bandas: list[list] = [[] for _ in _BANDAS]
    for k in range(_ORILLA + 47, len(ancho) + 1):  # k: el siguiente al último que ya se conoce
        este, tapa = fuerza[k - 46], ancho[k - 49]
        alto = este[tonos]
        cerca = np.max([tapa[tonos + v] for v in _VECINOS], axis=0)
        lejos = np.max([ancho[k + m][tonos - 1] for m in _MOMENTOS], axis=0)
        for t in tonos[(alto >= 1 / 64) & (alto >= tapa[tonos - 1]) & (alto > np.maximum(cerca, lejos))]:
            medio, uno, otro = (np.log(max(1 / 64, este[x])) * 1477.3 + 6144 for x in (t, t - 1, t + 1))
            curva = medio * 2 - uno - otro
            tono = t * 64 + ((otro - uno) * 32 / curva if curva else 0)
            hz = tono * MUESTRAS / 2 / 1024 / 64
            banda = next((b for b, (desde, hasta) in enumerate(_BANDAS) if desde <= hz < hasta), None)
            if banda is not None:
                bandas[banda].append((k - _ORILLA - 46, int(medio), int(tono)))
    return bandas


def huella(audio: np.ndarray) -> bytes:
    """En el formato que entiende Shazam."""
    cuerpo = b""
    for banda, picos in enumerate(_picos(audio)):
        if not picos:
            continue
        datos, antes = b"", 0
        for cuando, fuerza, tono in picos:
            if cuando - antes >= 255:
                datos += b"\xff" + struct.pack("<I", cuando)
                antes = cuando
            datos += struct.pack("<BHH", cuando - antes, fuerza, tono)
            antes = cuando
        cuerpo += struct.pack("<II", 0x60030040 + banda, len(datos)) + datos + b"\0" * (-len(datos) % 4)
    largo = len(cuerpo) + 8
    resto = struct.pack("<II12xI8xII", largo, 0x94119C00, 3 << 27, int(len(audio) + MUESTRAS * 0.24), (15 << 19) + 0x40000) \
        + struct.pack("<II", 0x40000000, largo) + cuerpo
    return struct.pack("<II", 0xCAFE2580, zlib.crc32(resto)) + resto


def preguntar(audio: np.ndarray) -> dict | None:
    """{"titulo", "artista", "album", "año"}, o None si no la conoce."""
    ahora = int(time.time() * 1000)
    datos = {"timezone": "America/New_York", "timestamp": ahora, "geolocation": {},  # no se le dice desde dónde
             "signature": {"uri": "data:audio/vnd.shazam.sig;base64," + base64.b64encode(huella(audio)).decode(),
                           "samplems": len(audio) * 1000 // MUESTRAS, "timestamp": ahora}}
    sitio = f"https://amp.shazam.com/discovery/v5/en/US/android/-/tag/{str(uuid.uuid4()).upper()}/{uuid.uuid4()}?sync=true&webv3=true" \
            "&sampling=true&connected=&shazamapiversion=v3&sharehub=true&video=v3"
    pedido = urllib.request.Request(sitio, json.dumps(datos).encode(), {"Content-Type": "application/json", "Content-Language": "en_US",
                                                                       "User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(pedido, timeout=10) as r:
            cancion = json.load(r).get("track")
    except (OSError, ValueError) as e:
        raise Rechazada("Shazam pidió esperar un rato." if getattr(e, "code", 0) == 429 else "Shazam no contestó.") from None
    if not cancion:
        return None
    extra = {m.get("title"): m.get("text") for s in cancion.get("sections") or [] for m in s.get("metadata") or []}
    return {k: v for k, v in (("titulo", cancion.get("title")), ("artista", cancion.get("subtitle")), ("album", extra.get("Album")),
                              ("año", extra.get("Released"))) if v}


def suena_el_pc() -> bool:
    from parlantes import Salida

    try:
        salida = Salida()
    except OSError:
        return False
    try:
        return any(salida.nivel() > 0.002 or time.sleep(0.05) for _ in range(12))
    except OSError:
        return False
    finally:
        salida.cerrar()


def alrededor(oido) -> dict | None:
    """Si el PC está sonando, es eso. Si no, lo que entre por el micrófono."""
    from parlantes import Salida

    if suena_el_pc():
        with contextlib.suppress(OSError):
            salida = Salida()
            try:
                salida.escuchar(MUESTRAS)
                trozos, empezo = [], time.monotonic()

                def oir(segundos: float) -> np.ndarray:
                    while time.monotonic() < empezo + segundos:
                        time.sleep(0.05)
                        trozos.append(salida.leer())
                    return np.concatenate(trozos)
                return reconocer(oir)
            finally:
                salida.cerrar()
    empezo = time.monotonic()
    with oido.tomando(empezo) as toma:
        return reconocer(lambda segundos: toma.hasta(empezo + segundos))


def reconocer(oir) -> dict | None:
    """`oir(segundos)` devuelve el sonido desde que empezó hasta entonces, a 16 000 muestras por segundo."""
    for segundos in (PRIMERO, MAXIMO):
        audio = oir(segundos)
        if len(audio) < 3 * MUESTRAS or np.abs(audio).max() < 1e-4:
            raise Rechazada("No oigo nada sonando.")
        if hallada := preguntar(audio):
            return hallada
    return None
