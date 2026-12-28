"""Voces naturales dentro del PC, con Supertonic: sin internet y sin cuota."""

import functools
import logging
import time

import nube
from comun import Rechazada
from herramientas import DATOS

CARPETA = DATOS / "modelos/supertonic"
VOCES = [{"id": f"pc-F{n}", "nombre": f"Supertonic {n} (del PC, sin internet)"} for n in range(1, 6)]
RESPALDO = "pc-F4"  # si falla la de internet, o la elegida no habla el idioma de la frase
SIN_USO = 600  # segundos: después suelta el modelo, medio giga, si no es la voz de siempre
_usado = 0.0
RAPIDO, MEJOR = 5, 10  # pasos: más pasos suenan mejor, y cada uno cuesta tiempo


def disponibles() -> list[dict]:
    return VOCES if (CARPETA / "onnx/vector_estimator.onnx").exists() else []


@functools.cache
def _motor():
    from supertonic import TTS
    motor = TTS(model_dir=str(CARPETA), auto_download=False, intra_op_num_threads=4)  # con más hilos no mejora
    motor.synthesize("Uno.", voice_style=motor.get_voice_style(voice_name="F1"), lang="es", total_steps=RAPIDO)
    return motor


def preparar() -> None:
    """Carga el modelo antes de la primera frase, que si no tardaría un segundo más."""
    try:
        _motor()
    except Exception as e:
        logging.warning("Supertonic: %s", e)


def descansar(elegida: str = "", ya: bool = False) -> None:
    """Si solo sirvió de respaldo un rato, suelta el modelo: vuelve a cargarse en segundo y medio. `ya`: está jugando."""
    if _motor.cache_info().currsize and time.monotonic() - _usado > (60 if ya else SIN_USO) and (ya or not elegida.startswith("pc-")):
        _motor.cache_clear()
        logging.info("Suelto la voz de respaldo")


def pasos(texto: str, margen: float) -> int:
    """Los que caben mientras suena lo anterior, según lo medido en un Ryzen 7 5700G."""
    return int(min(MEJOR, max(RAPIDO, (margen - 0.2) / (0.045 + 0.001 * len(texto)))))


def sintetizar(texto: str, voz: str, velocidad: float, margen: float = 0, idioma: str = "es") -> bytes:
    """Un WAV. El margen son los segundos de audio que quedan por sonar."""
    return nube.con_copia(texto, voz, velocidad, idioma,
                          lambda: _sintetizar(texto, voz, velocidad, pasos(texto, margen), idioma))


def muestra(texto: str, idioma: str = "es"):
    """Una frase con la voz del PC, a 16 kHz, sin que suene: para comprobar que el oído no olvida cómo hablan los demás."""
    import io
    import wave

    import numpy as np
    with wave.open(io.BytesIO(_sintetizar(texto, "pc-F1", 1.0, 5, idioma))) as w:
        audio, hz = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768, w.getframerate()
    n = int(len(audio) * 16_000 / hz)
    return np.pad(np.interp(np.arange(n) * hz / 16_000, np.arange(len(audio)), audio).astype(np.float32), 4000)


def _sintetizar(texto: str, voz: str, velocidad: float, cuantos: int, idioma: str) -> bytes:
    global _usado
    import numpy as np
    _usado = time.monotonic()
    try:
        motor = _motor()
        audio, _ = motor.synthesize(texto, voice_style=motor.get_voice_style(voice_name=voz.removeprefix("pc-")),
                                    lang=idioma, total_steps=cuantos, speed=1.05 * velocidad)
    except Exception as e:
        logging.warning("Supertonic: %s", e)
        raise Rechazada("Falló la voz Supertonic. Sigo con la básica.")
    return nube.a_wav(np.asarray(audio, dtype=np.float32).squeeze(), motor.sample_rate)
