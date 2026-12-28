"""Cómo se dijo una frase: volumen, altura, variación y ritmo. Se mide dentro del PC y solo se guardan números."""

import json
import re
from pathlib import Path

import numpy as np

MUESTRAS = 16_000
CUADRO, PASO = 640, 320  # 40 ms cada 20 ms


def _cuadros(audio: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """El audio en trozos y la fuerza de cada uno."""
    cuadros = np.lib.stride_tricks.sliding_window_view(audio, CUADRO)[::PASO].astype(np.float64)
    cuadros = cuadros - cuadros.mean(axis=1, keepdims=True)
    return cuadros, np.sqrt((cuadros ** 2).mean(axis=1)) + 1e-9


def _habla(fuerza: np.ndarray) -> np.ndarray:
    fondo, alto = np.percentile(fuerza, [5, 95])
    return fuerza > max(alto * 0.12, min(fondo * 2, alto * 0.5))  # una frase sin pausas no tiene fondo que medir


def decibeles(fuerza: float) -> float:
    return round(float(20 * np.log10(max(fuerza, 1e-9))), 1)


def volumen(audio: np.ndarray) -> float | None:
    """A qué volumen se habló, sin contar las pausas."""
    if len(audio) < CUADRO:
        return None
    fuerza = _cuadros(audio)[1]
    return decibeles(np.median(fuerza[_habla(fuerza)]))


def pico(bloque: np.ndarray) -> float:
    """Lo más fuerte de un trozo corto."""
    return decibeles(_cuadros(bloque)[1].max())


def medir(audio: np.ndarray, texto: str) -> dict | None:
    """Los rasgos de la voz, o None si hay muy poca para medirla."""
    if len(audio) < CUADRO:
        return None
    cuadros, fuerza = _cuadros(audio)
    habla = _habla(fuerza)
    if habla.sum() < 12 or np.percentile(fuerza, 95) < 1e-5:
        return None
    cuadros, fuerza = cuadros[habla] * np.hanning(CUADRO), fuerza[habla]
    espectro = np.abs(np.fft.rfft(cuadros, 2 * CUADRO)) ** 2
    eco = np.fft.irfft(espectro)[:, :CUADRO]
    ventana = np.fft.irfft(np.abs(np.fft.rfft(np.hanning(CUADRO), 2 * CUADRO)) ** 2)[:CUADRO]
    eco = eco / eco[:, :1] / (ventana / ventana[0] + 1e-3)
    desde, hasta = MUESTRAS // 400, MUESTRAS // 70
    zona = eco[:, desde:hasta]
    sonoro = zona.max(axis=1) > 0.55
    # El primer pico casi tan alto como el mayor: el mayor puede estar una octava más abajo.
    altura = MUESTRAS / (desde + np.argmax(zona > 0.9 * zona.max(axis=1, keepdims=True), axis=1))
    hz = np.fft.rfftfreq(2 * CUADRO, 1 / MUESTRAS)
    graves, agudos = espectro[:, (hz > 80) & (hz < 1000)].sum(), espectro[:, (hz >= 1000) & (hz < 4000)].sum()
    silabas = len(re.findall(r"[aeiouáéíóúü]+", texto.lower()))
    semitonos = 12 * np.log2(altura[sonoro] / 100) if sonoro.sum() >= 6 else None
    return {"volumen": decibeles(np.median(fuerza)),
            "altura": None if semitonos is None else round(float(np.median(semitonos)), 1),
            "variacion": None if semitonos is None else round(float(np.subtract(*np.percentile(semitonos, [85, 15]))), 1),
            "sonoro": round(float(sonoro.mean()), 2),
            "brillo": round(float(10 * np.log10(agudos / graves)), 1),
            "ritmo": round(silabas / (len(fuerza) * PASO / MUESTRAS), 1) if silabas >= 4 else None}


class Costumbre:
    """Cómo suele hablar el usuario, para notar cuándo lo hace distinto.

    No se deduce tristeza ni enojo: con voces de prueba no se distinguían bien, y hablar bajo
    suena igual que estar lejos del micrófono. De eso hablan las palabras.
    """

    MINIMO, MAXIMO = 5, 40
    RUIDO = 20  # decibeles bajo lo habitual: eso no lo dijo quien suele hablarle

    def __init__(self, archivo: Path):
        self.archivo = archivo
        self.frases: list[dict] = []
        try:
            self.frases = list(json.loads(archivo.read_text(encoding="utf-8")))[-self.MAXIMO:]
        except (OSError, ValueError, TypeError):
            pass
        if habitual := self.volumen():
            self.frases = [f for f in self.frases if f["volumen"] > habitual - self.RUIDO]

    def volumen(self) -> float | None:
        """A qué volumen le hablan normalmente, o None si aún no se sabe."""
        return float(np.median([f["volumen"] for f in self.frases])) if len(self.frases) >= 3 else None

    def comparar(self, m: dict | None) -> str:
        """Describe lo que se sale de lo habitual, o "" si suena como siempre. La frase pasa a contar."""
        if not m:
            return ""
        descripcion = self._describir(m)
        if descripcion == "susurrando":  # no es su voz normal: no cuenta para la próxima vez
            return descripcion
        self.frases = [*self.frases, m][-self.MAXIMO:]
        try:
            self.archivo.write_text(json.dumps(self.frases), encoding="utf-8")
        except OSError:
            pass
        return descripcion

    def _describir(self, m: dict) -> str:
        if len(self.frases) < self.MINIMO:
            return "susurrando" if m["sonoro"] < 0.3 and m["brillo"] > -9 else ""

        def cambio(rasgo: str) -> float:
            normal = [f[rasgo] for f in self.frases if f.get(rasgo) is not None]
            return 0.0 if m.get(rasgo) is None or not normal else m[rasgo] - float(np.median(normal))

        if m["sonoro"] < 0.6 and cambio("sonoro") < -0.25 and cambio("brillo") > 1:
            return "susurrando"
        dice = []
        if cambio("altura") >= 3 and (cambio("brillo") >= 2 or cambio("volumen") >= 4):
            dice.append("con mucha más energía que de costumbre")
        if m["ritmo"]:
            normal = [f["ritmo"] for f in self.frases if f["ritmo"]]
            if normal and m["ritmo"] > 1.4 * float(np.median(normal)):
                dice.append("más rápido que de costumbre")
        return " y ".join(dice)
