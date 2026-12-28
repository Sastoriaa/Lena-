"""Graba una clase como texto y la deja resumida en los apuntes.

El sonido se va convirtiendo en texto dentro del PC y se descarta: no queda ningún audio. El texto se guarda a medida que
llega, para que un apagón no se lleve la clase. El resumen lo escribe Claude; ver `cerebro.resumir_clase`.
"""

import logging
import re
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

import apuntes
import documentos
import sistema
import trabajos
from comun import CASA, Rechazada, normalizar
from oido import MUESTRAS, partir

CARPETA = sistema.carpetas().get("Documentos", CASA) / "Clases de Lena"
AUDIO = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".opus", ".flac", ".wma", ".amr", ".3gp", ".mp4", ".mkv", ".webm", ".mov", ".avi"}
TROZO = 14.0           # segundos: lo que le cabe al oído de una vez
OLVIDADA = 20 * 60     # segundos sin oír ni una palabra: se le olvidó pararla
PACIENTES = re.compile(r"\bpacientes?\b|historias? clinicas?|\bcama \d|\b(?:mi|la|una|esta) (?:consulta|ronda|entrevista)\b|\banamnesis\b")


def _reloj(segundos: float) -> str:
    m, s = divmod(max(0, int(segundos + 0.01)), 60)  # 3699,9999 son 3700
    return f"[{m // 60}:{m % 60:02}:{s:02}]"


def nueva(tema: str) -> Path:
    """El archivo donde se va escribiendo lo que se dice."""
    limpio = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", tema).strip(" .")[:60] or "Clase"
    CARPETA.mkdir(parents=True, exist_ok=True)
    return trabajos.libre(CARPETA / f"{datetime.now():%Y-%m-%d} {limpio[:1].upper()}{limpio[1:]} (transcripción).txt")


def anotar(p: Path, segundos: float, texto: str) -> None:
    if texto := " ".join(texto.split()):
        with p.open("a", encoding="utf-8", newline="\n") as f:
            f.write(f"{_reloj(segundos)} {texto}\n")


class Grabacion:
    def __init__(self, tema: str, fuente: str, oido, suena):
        """`fuente`: «pc» o «microfono». `suena`: si ella está hablando, y eso no es la clase."""
        self.tema, self.fuente, self.oido, self.suena = tema, fuente, oido, suena
        self.empezo = self.oyo = time.monotonic()
        self.palabras = 0
        self.pausada = False
        self.fallo = ""
        self._acabada = threading.Event()
        self._hilo: threading.Thread | None = None
        self.archivo = nueva(tema)

    def empezar(self) -> None:
        if self.fuente == "microfono":
            self.oido.apuntar = self._oida
        else:
            self._hilo = threading.Thread(target=self._oir_pc, daemon=True)
            self._hilo.start()

    def minutos(self) -> int:
        return int((time.monotonic() - self.empezo) / 60)

    def olvidada(self) -> bool:
        return not self.pausada and time.monotonic() - self.oyo > OLVIDADA

    def _oida(self, texto: str, cuando: float) -> None:
        if self.pausada or self._acabada.is_set() and self.fuente == "microfono" or not texto:
            return
        self.oyo = time.monotonic()
        self.palabras += len(texto.split())
        anotar(self.archivo, cuando - self.empezo, texto)

    def _oir_pc(self) -> None:
        from parlantes import Salida

        pendiente, desde, salida = np.zeros(0, np.float32), time.monotonic(), None
        while not self._acabada.is_set():
            try:
                if salida is None:
                    salida = Salida()
                    salida.escuchar(MUESTRAS)
                self._acabada.wait(0.25)
                nuevo = salida.leer()
                if salida.cambio():  # conectó unos audífonos: el sonido sale ahora por otro lado
                    salida.cerrar()
                    salida = None
            except OSError as e:
                logging.warning("Clase: %s", e)
                salida = None
                self._acabada.wait(2)
                continue
            if self.pausada or self.suena():
                nuevo = nuevo[:0]
            if not len(pendiente):
                desde = time.monotonic() - len(nuevo) / MUESTRAS
            pendiente = np.concatenate([pendiente, nuevo])
            callado = len(nuevo) == 0 or float(np.abs(nuevo).max()) < 1e-3
            if len(pendiente) >= TROZO * MUESTRAS or callado and len(pendiente) >= 5 * MUESTRAS:
                primero = partir(pendiente, TROZO)[0]
                self._oida(self._texto(primero), desde)
                desde += len(primero) / MUESTRAS
                pendiente = pendiente[len(primero):]
        if len(pendiente) > MUESTRAS:
            self._oida(self._texto(pendiente), desde)
        if salida:
            salida.cerrar()

    def _texto(self, audio: np.ndarray) -> str:
        try:
            return self.oido.pasar_a_texto(audio)
        except Exception:
            logging.exception("Clase: no se pudo pasar a texto")
            return ""

    def terminar(self) -> Path:
        self._acabada.set()
        self.oido.apuntar = None
        if self._hilo:
            self._hilo.join(30)
        return self.archivo


# ---------- De un archivo ----------

def pasar_a_texto(p: Path, tema: str, oido, avance=lambda parte: None) -> Path:
    """La grabación que hizo con el celular, o un video. `avance` recibe de 0 a 1."""
    import av

    salida = nueva(tema or p.stem)
    try:
        with av.open(str(p)) as c:
            if not c.streams.audio:
                raise Rechazada("Ese archivo no tiene sonido.")
            total = (c.duration or 0) / 1_000_000
            pasar, pendiente, hecho = av.AudioResampler("flt", "mono", MUESTRAS), [], 0.0
            juntas = 0

            def soltar(todo: bool) -> None:
                nonlocal pendiente, juntas, hecho
                audio = np.concatenate(pendiente) if pendiente else np.zeros(0, np.float32)
                pedazos = partir(audio, TROZO)
                for pedazo in pedazos if todo else pedazos[:-1]:
                    anotar(salida, hecho, oido.pasar_a_texto(pedazo))
                    hecho += len(pedazo) / MUESTRAS
                    avance(min(1.0, hecho / total) if total else 0.0)
                pendiente = [] if todo else pedazos[-1:]
                juntas = sum(map(len, pendiente))
            for cuadro in c.decode(audio=0):
                for parte in pasar.resample(cuadro):
                    pendiente.append(parte.to_ndarray().ravel().astype(np.float32))
                    juntas += parte.samples
                if juntas > 3 * TROZO * MUESTRAS:
                    soltar(False)
            soltar(True)
    except av.FFmpegError:
        salida.unlink(missing_ok=True)
        raise Rechazada("No pude leer esa grabación.") from None
    if not salida.exists():
        raise Rechazada("En esa grabación no se entiende que alguien hable.")
    return salida


def leer(transcripcion: Path) -> str:
    try:
        return transcripcion.read_text(encoding="utf-8")
    except OSError:
        return ""


def ultima() -> Path:
    """La transcripción más nueva que se quedó sin resumen."""
    sueltas = [p for p in CARPETA.glob("*(transcripción)*.txt") if not _resumen_de(p).exists()] if CARPETA.exists() else []
    if not sueltas:
        raise Rechazada("No hay ninguna clase sin resumir. Que diga qué grabación es.")
    return max(sueltas, key=lambda p: p.stat().st_mtime)


def _resumen_de(transcripcion: Path) -> Path:
    return transcripcion.with_name(transcripcion.stem.replace(" (transcripción)", "") + ".docx")


def guardar_resumen(transcripcion: Path, texto: str) -> Path:
    """En Word, al lado de la transcripción, y en los apuntes."""
    salida = _resumen_de(transcripcion)
    if salida.exists():
        salida = trabajos.libre(salida)
    documentos.escribir_word(texto, salida)
    apuntes.agregar(salida)
    return salida


def con_pacientes(tema: str) -> bool:
    return bool(PACIENTES.search(normalizar(tema)))
