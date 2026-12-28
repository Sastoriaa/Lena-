"""Reconoce la voz de su dueño, dentro del PC.

Una red pequeña resume cada frase en 256 números que dependen de quién habla, no de lo que dice: dos frases de la misma
persona se parecen, y las de otra no. Al enseñarle su voz solo se guarda ese resumen, nunca el audio.

Modelo: WeSpeaker ResNet34-LM, entrenado con VoxCeleb (Wespeaker en Hugging Face, licencia CC BY 4.0).
"""

import json
import logging
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

from comun import DATOS, normalizar

MODELO = DATOS / "modelos/quien/voxceleb_resnet34_LM.onnx"
ARCHIVO = DATOS / "mi_voz.json"
MUESTRAS = 16_000
CUADRO = 320          # 20 ms
MINIMO = 0.8          # segundos hablando; con menos no se sabe quién fue
LARGO = 3 * MUESTRAS  # de una frase más larga también se mira aparte lo más fuerte, por si venía sonando otra cosa
# Medido con voces sintéticas: la misma da de 0,6 a 0,9, y otra persona rara vez pasa de 0,5. Una real varía más.
BAJO, ALTO = 0.28, 0.40
HOLGURA = 0.12        # lo que se le perdona a quien además la llamó por su nombre

FRASES = (
    "Lena, pon PRIDE de Kendrick Lamar.",
    "Lena, ¿qué tengo mañana en el calendario?",
    "Hoy estuve estudiando pediatría casi toda la tarde y quedé cansado.",
    "Lena, busca mis apuntes de dengue grave.",
    "Súbele un poquito el volumen y después abre YouTube.",
    "Lena, escríbele a mi mamá que llego más tarde.",
    "Quiero descansar un rato, así que cuéntame algo interesante.",
    "Lena, pasa la canción y pon algo de Feid.",
)
NECESARIAS, PARECIDAS = 5, 0.35


def _fuerza(audio: np.ndarray) -> np.ndarray:
    cuadros = audio[: len(audio) // CUADRO * CUADRO].reshape(-1, CUADRO).astype(np.float64)
    return np.sqrt((cuadros ** 2).mean(axis=1))


def segundos_hablando(audio: np.ndarray) -> float:
    fuerza = _fuerza(audio)
    return 0.0 if not len(fuerza) or fuerza.max() <= 0 else float((fuerza > 0.15 * fuerza.max()).sum() * CUADRO / MUESTRAS)


def _lo_mas_fuerte(audio: np.ndarray, muestras: int) -> np.ndarray:
    suma = np.concatenate([[0], np.cumsum(_fuerza(audio) ** 2)])
    n = muestras // CUADRO
    desde = int(np.argmax(suma[n:] - suma[:-n])) * CUADRO
    return audio[desde:desde + muestras]


def _unir(huellas) -> np.ndarray:
    media = np.mean(huellas, axis=0)
    return media / np.linalg.norm(media)


def lo_que_entendio(frase: str, oyo: str) -> float:
    """De 0 a 1, cuánto de la frase oyó bien, palabra por palabra."""
    pedida, oida = normalizar(frase).split(), normalizar(oyo).split()
    limpia = [[p.strip(".,;:¿?¡!") for p in lista] for lista in (pedida, oida)]
    return sum(b.size for b in SequenceMatcher(None, *limpia, autojunk=False).get_matching_blocks()) / len(pedida)


class Quien:
    def __init__(self, archivo: Path | None = None, modelo: Path = MODELO):
        self.archivo, self.modelo = archivo or ARCHIVO, modelo
        self.huella: np.ndarray | None = None
        self.umbral = ALTO
        self._red = self._espectro = None
        try:
            guardado = json.loads(self.archivo.read_text(encoding="utf-8"))
            self.huella, self.umbral = np.array(guardado["huella"], np.float32), float(guardado["umbral"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

    @property
    def lista(self) -> bool:
        return self.modelo.exists()

    @property
    def la_conoce(self) -> bool:
        return self.huella is not None and self.lista

    def _abrir(self) -> None:
        import onnx_asr
        import onnxruntime as ort

        opciones = ort.SessionOptions()
        opciones.intra_op_num_threads = 2
        self._espectro = ort.InferenceSession(str(Path(onnx_asr.__file__).with_name("preprocessors") / "data/wespeaker.onnx"),
                                              providers=["CPUExecutionProvider"])
        self._red = ort.InferenceSession(str(self.modelo), opciones, providers=["CPUExecutionProvider"])

    def sacar(self, audio: np.ndarray) -> np.ndarray:
        """El resumen de una voz."""
        if self._red is None:
            self._abrir()
        audio = np.asarray(audio, np.float32)
        rasgos = self._espectro.run(["features"], {"waveforms": audio[None], "waveforms_lens": np.array([len(audio)], np.int64)})[0]
        huella = self._red.run(None, {"feats": rasgos - rasgos.mean(axis=1, keepdims=True)})[0][0]
        return huella / np.linalg.norm(huella)

    def parecido(self, audio: np.ndarray) -> float | None:
        """Cuánto suena a su dueño, o None si no se puede saber."""
        if not self.la_conoce or segundos_hablando(audio) < MINIMO:
            return None
        try:
            partes = [audio, _lo_mas_fuerte(audio, LARGO // 2)] if len(audio) > LARGO else [audio]
            return max(float(self.sacar(p) @ self.huella) for p in partes)
        except Exception:  # si falla, que no la deje sorda
            logging.exception("No se pudo comparar la voz")
            return None

    def es_suya(self, parecido: float | None, la_llamo: bool = False) -> bool | None:
        """None si no se sabe: no la conoce, o fue muy corto."""
        return None if parecido is None else parecido >= self.umbral - HOLGURA * la_llamo

    def aprender(self, huellas: list[np.ndarray]) -> bool:
        """Se queda con las que se parecen entre sí: en una pudo sonar otra persona. False si no alcanzan."""
        def las_demas(n):
            return [h for k, h in enumerate(huellas) if k != n]

        while len(huellas) >= NECESARIAS:
            # De una en una, y no contra el promedio: con dos personas a medias, el promedio se parecería a ambas.
            entre_si = [float(np.median([h @ o for o in las_demas(n)])) for n, h in enumerate(huellas)]
            peor = int(np.argmin(entre_si))
            if entre_si[peor] >= PARECIDAS:
                notas = [float(h @ _unir(las_demas(n))) for n, h in enumerate(huellas)]
                self.huella = _unir(huellas).astype(np.float32)
                self.umbral = round(float(np.clip(min(notas) - 0.15, BAJO, ALTO)), 2)
                self.archivo.write_text(json.dumps({"huella": [round(float(x), 5) for x in self.huella], "umbral": self.umbral}),
                                        encoding="utf-8")
                logging.info("Voz aprendida: %d frases, se parecen %s, umbral %.2f", len(huellas),
                             " ".join(f"{n:.2f}" for n in notas), self.umbral)
                return True
            huellas = las_demas(peor)
        return False

    def olvidar(self) -> None:
        self.archivo.unlink(missing_ok=True)
        self.huella = None
