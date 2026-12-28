"""Prepara el entrenamiento del oído con lo que él leyó en voz alta, y decide si lo nuevo es mejor que lo de antes.

Entrenar lo hace `ajuste.py` en un programa aparte, con su propio PyTorch, para que Lena no cargue con él. Aquí se parte lo
leído en tres: con qué se entrena, con qué se ajusta, y un trozo que nadie mira hasta el final. Con ese trozo, y con frases
que ya entendía, se comparan los dos oídos. Si el nuevo no gana, no se usa.
"""

import contextlib
import ctypes
import json
import logging
import re
import shutil
import subprocess
import sys
import threading
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

import escucha
import pronuncia
import voz_alta
from comun import DATOS, LINUX, SIN_VENTANA, Rechazada, escribir_json, leer_json, normalizar
from oido import _a_volumen

TALLER = DATOS / "entrenar"
PYTHON = next((p for p in (TALLER / "venv/Scripts/python.exe", TALLER / "venv/bin/python") if p.exists()), TALLER / "venv/Scripts/python.exe")
ORIGINAL = TALLER / "modelo"
MINIMO = 10 * 60            # segundos leídos: con menos no hay ni para entrenar ni para comparar
GANA, PIERDE = 0.01, 0.02   # cuánto debe mejorar con lo suyo, y cuánto se le aguanta que empeore en lo demás
PARTES = ("entrenar", "ajustar", "prueba")


def se_puede() -> bool:
    return PYTHON.exists() and (ORIGINAL / "model.safetensors").exists()


def repartir(filas: list[dict]) -> dict[str, list[dict]]:
    """De cada diez pedazos, uno para ajustar y otro para la prueba, repartidos por todo lo que leyó.

    Si leyó dos veces lo mismo va junto: si no, en la prueba saldría algo con lo que ya se entrenó.
    """
    partes: dict[str, list[dict]] = {p: [] for p in PARTES}
    for en in ("es", "en"):
        donde: dict[str, str] = {}
        for f in filas:
            if f["idioma"] == en:
                n = len(donde) % 10
                partes[donde.setdefault(normalizar(f["texto"]), "ajustar" if n == 4 else "prueba" if n == 9 else "entrenar")].append(f)
    return partes


def _audio(p: Path) -> np.ndarray:
    with wave.open(str(p)) as w:
        return _a_volumen(np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768)


def _palabras(texto: str) -> list[str]:
    return re.findall(r"\w+", normalizar(texto))


def fallas(debia: str, oyo: str) -> tuple[int, int]:
    """(palabras de más, de menos o cambiadas; palabras que eran)."""
    a, b = _palabras(debia), _palabras(oyo)
    fila = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        antes, fila[0] = fila[0], i
        for j, y in enumerate(b, 1):
            antes, fila[j] = fila[j], min(fila[j] + 1, fila[j - 1] + 1, antes + (x != y))
    return fila[-1], len(a)


def errar(oido: escucha.Escucha, frases) -> float:
    """De cada palabra, cuántas entiende mal: `frases` son (audio, texto, idioma)."""
    mal = total = 0
    for audio, texto, en in frases:
        m, t = fallas(texto, oido.leer_rapido(oido.preparar(audio), en))
        mal, total = mal + m, total + t
    return mal / max(1, total)


def lo_de_siempre(sintetizar) -> list[tuple[np.ndarray, str, str]]:
    """Frases de todos los días con otra voz: que por aprender la suya no se le olvide lo demás."""
    salida = []
    for grupo, en in (("Órdenes", "es"), ("Español diario", "es"), ("Inglés diario", "en")):
        for f in pronuncia.TEXTOS[grupo][:12]:
            texto = pronuncia.limpia(f)
            try:
                salida.append((_a_volumen(sintetizar(texto, en)), texto, en))
            except Rechazada:
                return []
    return salida


def preparar(oido: escucha.Escucha, partes: dict[str, list[dict]], carpeta: Path) -> None:
    """Lo que necesita `ajuste.py`: el sonido como lo oye Lena, y lo que decía el libro en los pedazos del modelo."""
    carpeta.mkdir(parents=True, exist_ok=True)
    datos, para = {}, []
    for parte in ("entrenar", "ajustar"):
        for f in partes[parte]:
            n = len(para)
            datos[f"r{n}"] = oido.rasgos(_audio(voz_alta.CARPETA / f["audio"]))[0].astype(np.float16)
            datos[f"g{n}"], datos[f"t{n}"] = np.array(oido._guia[f["idioma"]]), np.array(oido._pedazos(f["texto"]))
            para.append(parte)
    np.savez(carpeta / "datos.npz", partes=np.array(para), **datos)


def limpiar() -> None:
    """Lo que quedó de un entrenamiento a medias: también sale de sus grabaciones."""
    for n in ("trabajo", "nuevo"):
        shutil.rmtree(TALLER / n, ignore_errors=True)


@contextlib.contextmanager
def _despierto():
    """Que el PC no se suspenda a mitad. La pantalla sí se puede apagar."""
    avisa = None if LINUX else ctypes.windll.kernel32.SetThreadExecutionState
    if avisa:
        avisa(0x80000001)
    try:
        yield
    finally:
        if avisa:
            avisa(0x80000000)


class Entrenamiento:
    """Uno a la vez. `contar(texto)` recibe en qué va."""

    def __init__(self, contar, sintetizar):
        self.contar, self.sintetizar = contar, sintetizar
        self._proceso: subprocess.Popen | None = None
        self.cancelado = threading.Event()

    def cancelar(self) -> None:
        self.cancelado.set()
        self.contar("Parando el entrenamiento")
        if self._proceso:
            self._proceso.kill()

    def _seguir(self) -> None:
        if self.cancelado.is_set():
            raise Rechazada("Paré el entrenamiento. Tu oído de siempre sigue igual.")

    def hacer(self) -> dict:
        """Entrena, compara y se queda con el mejor. Devuelve {"mejoro", "antes", "despues"}, en errores por palabra."""
        filas = [f for f in voz_alta.guardadas() if f["segundos"] >= 1]
        if not se_puede():
            raise Rechazada("Falta descargar lo que necesito para entrenar.")
        if sum(f["segundos"] for f in filas) < MINIMO:
            raise Rechazada("Todavía es muy poco: léeme al menos 10 minutos.")
        self.contar("Preparando tus lecturas")
        trabajo, nuevo = TALLER / "trabajo", TALLER / "nuevo"
        limpiar()
        partes = repartir(filas)
        ahora = escucha.Escucha(carpeta=escucha.CARPETA)  # se entrena siempre desde el original, no sobre otro entrenamiento
        preparar(ahora, partes, trabajo)
        prueba = [(_audio(voz_alta.CARPETA / f["audio"]), f["texto"], f["idioma"]) for f in partes["prueba"]]
        siempre = lo_de_siempre(self.sintetizar)
        usa = escucha.cual()
        en_uso = ahora if usa == escucha.CARPETA else escucha.Escucha(carpeta=usa)
        antes, antes_siempre = errar(en_uso, prueba), errar(ahora, siempre)
        del ahora, en_uso
        try:
            with _despierto():
                aprendio = self._ajustar(trabajo, nuevo)
            if not aprendio:
                return self._anotar({"mejoro": False, "antes": antes, "despues": antes})
            self.contar("Comparando con el oído de antes")
            for f in ("tokenizer.json", "config.json", "LICENSE"):
                if (escucha.CARPETA / f).exists():
                    shutil.copy2(escucha.CARPETA / f, nuevo / f)
            otro = escucha.Escucha(carpeta=nuevo)
            despues, despues_siempre = errar(otro, prueba), errar(otro, siempre)
            del otro
            logging.info("Oído entrenado: con su voz %.3f → %.3f, con lo demás %.3f → %.3f", antes, despues, antes_siempre, despues_siempre)
            self._seguir()
            mejoro = despues <= antes - GANA and despues_siempre <= antes_siempre + PIERDE
            if mejoro:
                volver()
                escucha.SUYA.parent.mkdir(parents=True, exist_ok=True)
                nuevo.replace(escucha.SUYA)
            return self._anotar({"mejoro": mejoro, "antes": antes, "despues": despues})
        finally:
            limpiar()

    def _anotar(self, r: dict) -> dict:
        escribir_json(TALLER / "ultimo.json", r | {"dia": f"{datetime.now():%Y-%m-%d}", "leido": round(sum(voz_alta.segundos().values()))})
        return r

    def _ajustar(self, trabajo: Path, nuevo: Path) -> bool:
        """Corre `ajuste.py` sin prisa, para que el PC se pueda seguir usando."""
        self._seguir()
        despacio = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
        self._proceso = subprocess.Popen([str(PYTHON), "-X", "utf8", str(Path(__file__).with_name("ajuste.py")), str(ORIGINAL), str(trabajo), str(nuevo)],
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                         creationflags=SIN_VENTANA | despacio)
        if self.cancelado.is_set():  # lo paró justo mientras arrancaba
            self._proceso.kill()
        aprendio, otras = True, []
        for linea in self._proceso.stdout:
            if not linea.startswith("@"):
                otras = [*otras[-20:], linea.rstrip()]
                continue
            m = json.loads(linea[1:])
            if m["que"] == "va":
                falta = round(m["segundos"] * (1 - m["parte"]) / max(m["parte"], 0.01) / 60)
                self.contar(f"Entrenando mi oído · {m['parte']:.0%}" + (f", faltan unos {falta} min" if m["parte"] > 0.03 and falta > 1 else ""))
            elif m["que"] == "convierte":
                self.contar("Guardando lo que aprendí")
            elif m["que"] == "no_aprendio":
                aprendio = False
        fallo = self._proceso.wait()
        self._seguir()
        if fallo:
            logging.error("El entrenamiento falló:\n%s", "\n".join(otras))
            raise Rechazada("El entrenamiento falló. Tu oído de siempre sigue igual.")
        return aprendio


def ultimo() -> dict:
    return leer_json(TALLER / "ultimo.json", {"mejoro": None, "antes": 0.0, "despues": 0.0, "dia": "", "leido": 0})


def volver() -> None:
    """Al oído de siempre. Primero lo aparta de un solo golpe, para que nunca quede uno a medias."""
    if escucha.SUYA.exists():
        viejo = escucha.SUYA.with_name("cohere-viejo")
        shutil.rmtree(viejo, ignore_errors=True)
        escucha.SUYA.replace(viejo)
        shutil.rmtree(viejo, ignore_errors=True)
