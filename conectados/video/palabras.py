"""Qué se dice en un audio y cuándo, palabra por palabra: palabras.py <wav de 16 kHz> [idioma]. Lo escribe como lo espera ffmpeg-skill.

Usa Parakeet, el oído de antes de Lena: entiende un poco menos que el de ahora, pero sabe en qué segundo va cada palabra. Todo pasa en este PC.
"""

import json
import sys
import wave
from pathlib import Path

import numpy as np

MODELO = Path.home() / ".lena/modelos/parakeet"
HZ, LARGO = 16_000, 40


def trozos(audio: np.ndarray):
    """De a unos 40 segundos, cortando donde menos suena."""
    desde = 0
    while len(audio) - desde > LARGO * HZ:
        final, v = audio[desde + LARGO * HZ // 2:desde + LARGO * HZ], HZ // 4
        fuerza = [float(np.square(final[i:i + v]).mean()) for i in range(0, len(final) - v, v // 2)]
        hasta = desde + LARGO * HZ // 2 + int(np.argmin(fuerza)) * (v // 2) + v // 2
        yield desde, audio[desde:hasta]
        desde = hasta
    if len(audio) - desde > HZ // 10:
        yield desde, audio[desde:]


def palabras(audio: np.ndarray, modelo) -> list[dict]:
    dichas = []
    for desde, trozo in trozos(audio):
        r = modelo.recognize(trozo, sample_rate=HZ)
        for i, (t, pieza) in enumerate(zip(r.timestamps or (), r.tokens or ())):
            ini = desde / HZ + float(t)
            sigue = desde / HZ + float(r.timestamps[i + 1]) if i + 1 < len(r.timestamps) else (desde + len(trozo)) / HZ
            fin = min(sigue, ini + 0.4)
            if pieza.startswith((" ", "▁")) or not dichas:
                dichas.append({"word": pieza.strip(" ▁"), "start": round(ini, 2), "end": round(fin, 2)})
            else:
                dichas[-1]["word"] += pieza
                dichas[-1]["end"] = round(fin, 2)
    return [p for p in dichas if p["word"]]


def main() -> None:
    import onnx_asr
    with wave.open(sys.argv[1]) as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).reshape(-1, w.getnchannels()).mean(axis=1).astype(np.float32) / 32768
    modelo = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", MODELO, quantization="int8", providers=["CPUExecutionProvider"]).with_timestamps()
    idioma = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] != "auto" else "es"
    print(json.dumps({"language": idioma, "words": palabras(audio, modelo)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
