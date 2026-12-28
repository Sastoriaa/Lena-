"""Convierte la respuesta en audio, frase por frase: con la voz elegida o, si falla, con la básica."""

import asyncio
import base64
import io
import logging
import re
import threading
import time
import wave

import animos
import boca
import idiomas
import natural
import nube
import tiempos
from comun import Rechazada
from herramientas import DATOS


def _duracion(audio: bytes) -> float:
    with wave.open(io.BytesIO(audio)) as w:
        return w.getnframes() / w.getframerate()


def _silencio() -> bytes:
    memoria = io.BytesIO()
    with wave.open(memoria, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24_000)
        w.writeframes(bytes(4_800))
    return memoria.getvalue()


CEDE = 15 * 60  # segundos: lo más que se aguanta una respuesta porque le están hablando


class Voz:
    def __init__(self, enviar):
        self.enviar = enviar      # corrutina que manda un dict a la interfaz
        self.velocidad = 1.0
        self.volumen = 1.0        # baja cuando le susurran
        self.idioma = "es"        # en el que contesta; decide cuando una frase no da pistas
        self.elegida = ""         # una de Supertonic («pc-…») o de internet; vacío usa la básica
        self._descanso = {}       # por cada voz que falló, hasta cuándo no insistir con ella
        self._reservada = 0.0     # hasta cuándo no decir nada con Fish Audio
        self._a_la_vez = asyncio.Semaphore(4)  # Fish Audio acepta cinco
        self.turno = 0            # cambia al callar; la interfaz descarta audio de turnos viejos
        self._suena_hasta = 0.0   # cuándo termina de sonar lo ya enviado
        self.espera = lambda: False  # () -> bool: le están hablando, y contestar ahora sería interrumpir
        self.faltan = 0           # frases de este turno que aún no tienen audio
        self._resto = ""
        self._animo = ""          # con cuál va diciendo esta respuesta
        self._estrena = False     # la próxima frase es la primera con ese ánimo
        self._cola: asyncio.Queue = asyncio.Queue()
        self._voz = None
        self._cargando = threading.Lock()

    async def trabajar(self) -> None:
        if not self.elegida:  # con otra voz solo sirve si falla todo lo demás: se carga si llega a hacer falta
            self._voz = await asyncio.to_thread(self._cargar)
        if self.elegida.startswith("pc-"):
            await asyncio.to_thread(natural.preparar)
        while True:
            turno, texto, animo, gesto, adelanto = await self._cola.get()
            if turno == self.turno:
                listo = await (adelanto or self._audio(texto, animo))
                limite = time.monotonic() + CEDE
                while self.espera() and turno == self.turno and time.monotonic() < limite:
                    await asyncio.sleep(0.1)
                if turno != self.turno:
                    continue
                audio, dura, labios = listo
                self.faltan -= 1
                self._suena_hasta = max(time.monotonic(), self._suena_hasta) + dura
                tiempos.marca("audio")
                await self.enviar({"tipo": "audio", "turno": turno, "volumen": self.volumen, "faltan": self.faltan,
                                   "animo": animo, "gesto": gesto, "boca": base64.b64encode(labios).decode(),
                                   "wav": base64.b64encode(audio).decode()})

    async def _adelantar(self, turno: int, texto: str, animo: str) -> tuple[bytes, float, bytes] | None:
        async with self._a_la_vez:
            return await self._audio(texto, animo) if turno == self.turno else None

    async def _audio(self, texto: str, animo: str) -> tuple[bytes, float, bytes]:
        """Nunca falla: si se cayera aquí, dejaría mudas todas las frases siguientes."""
        for crear in (lambda: self._hablar(texto, animo), lambda: asyncio.to_thread(self.sintetizar, texto)):
            try:
                audio = await crear()
                return audio, _duracion(audio), await asyncio.to_thread(boca.movimiento, audio)
            except Exception:
                logging.exception("Una frase se quedó sin audio")
        return _silencio(), 0.1, b""  # al sonar, la interfaz avisa que terminó

    async def _hablar(self, texto: str, animo: str = "normal") -> bytes:
        idioma = idiomas.detectar(texto, self.idioma)
        _, ritmo, tono, _ = animos.ANIMOS[animo]
        velocidad = round(self.velocidad * ritmo, 2)
        for voz in await asyncio.to_thread(self._por_orden):
            if time.monotonic() < self._descanso.get(voz, 0) or not nube.habla(voz, idioma):
                continue
            try:
                if voz.startswith("pc-"):
                    return await asyncio.to_thread(self._natural, texto, voz, velocidad, idioma)
                return await asyncio.to_thread(nube.sintetizar, texto, voz, velocidad, idioma, tono, animo)
            except nube.MuySeguido:
                self._descanso[voz] = time.monotonic() + 20
            except (Rechazada, OSError, ValueError) as e:
                logging.warning("Voz %s: %s", voz, e)
                avisado = time.monotonic() < self._descanso.get(voz, 0)  # fallaron varias frases a la vez
                self._descanso[voz] = time.monotonic() + 600
                if voz == self.elegida and not avisado:
                    await self.enviar({"tipo": "error", "texto": str(e) if isinstance(e, Rechazada) else "Falló la voz de internet."})
            except Exception:  # algo raro con esta frase; la siguiente lo vuelve a intentar
                logging.exception("Voz %s", voz)
        return await asyncio.to_thread(self.sintetizar, texto)  # la básica, que solo habla español

    def _por_orden(self) -> list[str]:
        """Las voces con que se intenta cada frase, antes de la básica."""
        if not self.elegida or self.elegida.startswith("pc-"):
            return [self.elegida] * bool(self.elegida)
        lista = [self.elegida]
        if self.elegida.startswith(nube.FISH):
            lista = [self.elegida] * (time.monotonic() > self._reservada) + [nube.respaldo()]
        return [v for v in lista if v] + [natural.RESPALDO] * bool(natural.disponibles())

    def reservar(self) -> None:
        """Lo que viene sale de sus correos, su calendario o un documento. Fish Audio puede entrenar con lo que recibe, así
        que esa respuesta no se le manda."""
        if time.monotonic() > self._reservada:
            logging.info("Voz: paso a la de respaldo por algo privado")
        self._reservada = time.monotonic() + 180

    def soltar(self) -> None:
        """Terminó esa respuesta. Queda un momento más, por si pregunta algo de lo mismo."""
        self._reservada = min(self._reservada, time.monotonic() + 30)

    def _natural(self, texto: str, voz: str, velocidad: float, idioma: str) -> bytes:
        return natural.sintetizar(texto, voz, velocidad, self._suena_hasta - time.monotonic(), idioma)

    async def preparar(self) -> None:
        if self.elegida and not self.elegida.startswith("pc-"):
            await asyncio.to_thread(nube.preparar, self.elegida)

    def reintentar(self) -> None:
        self._descanso.clear()

    @staticmethod
    def _cargar():
        from piper_tts import PiperVoice
        return PiperVoice.load(str(DATOS / "modelos/voz/voz.onnx"))

    def sintetizar(self, texto: str) -> bytes:
        from piper_tts import SynthesisConfig
        memoria = io.BytesIO()
        with self._cargando:
            self._voz = self._voz or self._cargar()
        with wave.open(memoria, "wb") as w:
            self._voz.synthesize_wav(texto, w, syn_config=SynthesisConfig(length_scale=1 / self.velocidad))
        return memoria.getvalue()

    def recibir(self, trozo: str, animo: str = "") -> None:
        """`animo` empieza en este trozo y dura hasta que llegue otro."""
        if animo:
            self._frase(self._resto)
            self._resto, self._animo, self._estrena = "", animo, True
        self._resto += trozo
        while corte := re.match(r"(?s).*?(?:[.!?…]+(?=\s)|\n)", self._resto):
            self._resto = self._resto[corte.end():]
            self._frase(corte[0])

    def terminar(self) -> None:
        self._frase(self._resto)
        self._resto = self._animo = ""

    def _frase(self, texto: str) -> None:
        if not re.search(r"\w", texto):
            return
        if not self._animo:
            self._animo, self._estrena = animos.adivinar(texto), True
        self.encolar(texto, self._animo, self._estrena)
        self._estrena = False

    def encolar(self, texto: str, animo: str = "normal", gesto: bool = False) -> None:
        """Lo dice de corrido, sin partirlo en frases. `gesto`: además lo actúa con el cuerpo."""
        texto = re.sub(r"\s*\bxd+\b", "", texto, flags=re.I)  # se oiría deletreado
        if re.search(r"\w", texto):
            self.faltan += 1
            texto, adelanto = texto.strip(), None
            if self.elegida.startswith(nube.FISH):  # se van pidiendo varias frases a la vez, y así no hay pausas entre ellas
                adelanto = asyncio.create_task(self._adelantar(self.turno, texto, animo))
            self._cola.put_nowait((self.turno, texto, animo, gesto, adelanto))

    def callar(self) -> None:
        self.turno += 1
        self.faltan = 0
        self._suena_hasta = 0.0
        self._resto = self._animo = ""
