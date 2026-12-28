"""Qué forma va tomando la boca en cada momento de una frase.

Azure dice qué sonido pronuncia y cuándo («visemas»); esa lista viaja dentro del propio WAV. Fish Audio solo dice cuándo
suena cada palabra, y en español basta: se pronuncia casi como se escribe. De las demás voces no se sabe, así que con
ellas la boca solo abre y cierra con el volumen, sin fingir vocales.
"""

import io
import json
import re
import struct
import wave

import numpy as np

POR_SEGUNDO = 60
_TROZO = b"boca"  # dentro del WAV; quien no lo conoce se lo salta
_LABIOS_JUNTOS = 21  # p, b, m
# Por cada visema: cuánto de cada forma del modelo (aa, ih, ou, ee, oh) y cuánto se impone a los sonidos vecinos.
# Al hablar de corrido una «t» casi toma la forma de la vocal de al lado; una «f» no.
_FORMAS = {
    0: ((0, 0, 0, 0, 0), 1),                 # silencio
    1: ((0.75, 0, 0, 0.1, 0), 1),            # æ ə ʌ
    2: ((0.95, 0, 0, 0, 0), 1),              # ɑ
    3: ((0.35, 0, 0, 0, 0.7), 1),            # ɔ
    4: ((0.6, 0, 0, 0.7, 0), 1),             # ɛ ʊ
    5: ((0.2, 0, 0.5, 0, 0.3), 1),           # ɝ
    6: ((0.38, 0.9, 0, 0, 0), 1),            # i ɪ j
    7: ((0.4, 0, 1, 0, 0), 1),               # u w
    8: ((0.1, 0, 0.15, 0, 0.95), 1),         # o
    12: ((0.25, 0, 0, 0, 0), 0.2),           # h
    13: ((0.2, 0, 0.55, 0, 0), 0.6),         # ɹ
    14: ((0.32, 0.1, 0, 0, 0), 0.4),         # l
    15: ((0.05, 0.6, 0, 0, 0), 0.9),         # s z
    16: ((0.2, 0, 0.7, 0, 0), 0.9),          # ʃ tʃ dʒ
    17: ((0.25, 0, 0, 0.1, 0), 0.5),         # ð
    18: ((0.04, 0.1, 0, 0, 0), 2.5),         # f v
    19: ((0.22, 0.15, 0, 0, 0), 0.45),       # t d n θ
    20: ((0.28, 0, 0, 0, 0), 0.3),           # k g ŋ
    _LABIOS_JUNTOS: ((0, 0, 0, 0, 0), 2.5),
}
# Las letras del español y su visema. La «h» no suena.
_LETRAS = {"a": 2, "á": 2, "e": 4, "é": 4, "i": 6, "í": 6, "y": 6, "ll": 6, "o": 8, "ó": 8, "u": 7, "ú": 7, "ü": 7, "w": 7,
           "b": 21, "v": 21, "p": 21, "m": 21, "f": 18, "t": 19, "d": 19, "n": 19, "ñ": 19, "r": 19, "rr": 19, "l": 14,
           "s": 15, "z": 15, "ch": 16, "c": 20, "k": 20, "q": 20, "qu": 20, "g": 20, "gu": 20, "j": 12}
_CIFRAS = dict(zip("0123456789", ("cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve")))
_DIPTONGOS = {9: (2, 7), 10: (8, 6), 11: (2, 6)}  # aʊ, ɔɪ, aɪ: empiezan en una forma y acaban en otra


def de_palabras(palabras: list) -> list:
    """Los visemas de una frase en español, a partir de cuándo empieza y acaba cada palabra: [(desde, hasta, palabra)]."""
    salida = [[0.0, 0]]
    for desde, hasta, palabra in palabras:
        t = re.sub(r"\d", lambda c: _CIFRAS.get(c[0], ""), palabra.lower()).replace("x", "ks")
        t = re.sub("g(?=[eiéí])", "j", re.sub("c(?=[eiéí])", "z", t))
        suenan = [_LETRAS[s] for s in re.findall("qu|gu(?=[eiéí])|ch|ll|rr|[a-zñáéíóúü]", t) if s in _LETRAS]
        pesos = [1.0 if 1 < v < 9 else 0.6 for v in suenan]  # una vocal dura más que una consonante
        for v, peso in zip(suenan, pesos):
            salida.append([round(desde, 3), v])
            desde += (hasta - desde) * peso / sum(pesos)
            pesos = pesos[1:]
        salida.append([round(hasta, 3), 0])
    # Entre dos palabras seguidas no hay silencio: la boca no se cierra.
    return [a for a, b in zip(salida, [*salida[1:], [1e9, 0]]) if a[1] or b[0] - a[0] > 0.05]


def con_visemas(audio: bytes, visemas: list) -> bytes:
    """El mismo WAV con su lista de [segundo, visema] dentro."""
    datos = json.dumps(visemas).encode()
    datos += b" " * (len(datos) % 2)
    audio += _TROZO + struct.pack("<I", len(datos)) + datos
    return audio[:4] + struct.pack("<I", len(audio) - 8) + audio[8:]


def visemas(audio: bytes) -> list:
    i = 12
    while i + 8 <= len(audio):
        largo = struct.unpack("<I", audio[i + 4:i + 8])[0]
        if audio[i:i + 4] == _TROZO:
            return json.loads(audio[i + 8:i + 8 + largo])
        i += 8 + largo + largo % 2
    return []


def movimiento(audio: bytes) -> bytes:
    """Cinco números de 0 a 255 por momento: cuánto de cada forma (aa, ih, ou, ee, oh)."""
    with wave.open(io.BytesIO(audio)) as w:
        x = np.frombuffer(w.readframes(-1), "<i2").astype("float32") / 32768
        x, muestras = x.reshape(-1, w.getnchannels()).mean(1), w.getframerate()
    n = max(1, int(len(x) / muestras * POR_SEGUNDO))
    largo = int(0.04 * muestras)
    trozos = np.pad(x, (largo // 2, largo))[(np.arange(n) * muestras / POR_SEGUNDO).astype(int)[:, None] + np.arange(largo)]
    fuerza = np.sqrt((trozos ** 2).mean(1))
    # Se mide contra lo más fuerte de su propia frase: así también mueve la boca si habla bajito.
    fuerza = np.clip(fuerza / max(np.percentile(fuerza, 92), 0.01), 0, 1)
    lista = visemas(audio)
    formas = _de_visemas(lista, fuerza) if lista else np.outer(np.clip((fuerza - 0.1) / 0.7, 0, 1), (0.42, 0, 0, 0.15, 0))
    return (np.clip(formas, 0, 1) * 255).astype("uint8").tobytes()


def _de_visemas(lista: list, fuerza: np.ndarray) -> np.ndarray:
    t = np.arange(len(fuerza)) / POR_SEGUNDO
    suma, peso, cierre = np.zeros((len(t), 5)), np.full((len(t), 1), 1e-6), np.ones(len(t))
    for (empieza, visema), (acaba, _) in zip(lista, [*lista[1:], [max(t[-1], lista[-1][0]) + 0.1, 0]]):
        partes = _DIPTONGOS.get(visema, (visema,))
        dura = (acaba - empieza) / len(partes)
        for n, parte in enumerate(partes):
            forma, impone = _FORMAS.get(parte, _FORMAS[0])
            centro = empieza + dura * (n + 0.5)
            # Una sílaba dicha con fuerza abre más que una que casi no se oye.
            energia = 0.6 + 0.4 * np.interp(centro, t, fuerza)
            # Cada sonido manda en su momento y se va mezclando con los de al lado.
            cerca = impone * np.exp(-np.clip(np.abs(t - centro) - dura * 0.35, 0, None) / 0.025)[:, None]
            suma += cerca * np.array(forma) * energia
            peso += cerca
        if visema == _LABIOS_JUNTOS:  # lo que más se nota: aquí los labios se tocan siempre, aunque hable rápido
            medio, mitad = (empieza + acaba) / 2, max((acaba - empieza) / 2 - 0.01, 0.025)
            cierre = np.minimum(cierre, np.clip((np.abs(t - medio) - mitad) / 0.04, 0, 1))
    return suma / peso * cierre[:, None]
