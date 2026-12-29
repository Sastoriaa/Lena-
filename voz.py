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
QUEDA = 12      # segundos: si le hablan antes de eso, después de leer algo privado, puede ser de lo mismo
JUNTAS = 250    # letras: lo privado se pide de a varias frases, que suena más seguido, y Azure gratis solo acepta veinte pedidos por minuto
TROPIEZOS = (20, 60, 300)  # segundos sin insistir con una voz que falló por la conexión, según cuántas veces van seguidas


class Voz:
    def __init__(self, enviar):
        self.enviar = enviar      # corrutina que manda un dict a la interfaz
        self.velocidad = 1.0
        self.volumen = 1.0        # baja cuando le susurran
        self.idioma = "es"        # en el que contesta; decide cuando una frase no da pistas
        self.elegida = ""         # una de Supertonic («pc-…») o de internet; vacío usa la básica
        self._descanso = {}       # por cada voz que falló, hasta cuándo no insistir con ella
        self._tropiezos = {}      # por cada voz, cuántas veces seguidas falló por la conexión
        self.cubre = ""           # la que dice lo privado, si él escogió una; si no, la que diga nube.py
        self._privada = False     # lo que contesta sale de algo privado: no se le manda a Fish Audio
        self._acabo = 0.0         # cuándo terminó de contestar eso; 0 si va en la mitad
        self._sigue = False       # esta respuesta es a lo que preguntó justo después: también puede traer algo de eso
        self._guardada = None     # la que sacó de la cola y toca después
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
            siguiente, self._guardada = self._guardada or await self._cola.get(), None
            turno, texto, animo, gesto, adelanto, privada = siguiente
            if turno == self.turno:
                if privada and time.monotonic() < self._suena_hasta:
                    texto = self._juntar(siguiente)
                listo = await (adelanto or self._audio(texto, animo, privada))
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

    def _juntar(self, primera: tuple) -> str:
        """Esa frase y las que ya esperan detrás con el mismo ánimo. La primera de todas va sola, para no demorarse en empezar."""
        turno, texto, animo, _, _, _ = primera
        while not self._cola.empty():
            otra = self._cola.get_nowait()
            if otra[0] != turno or otra[2] != animo or otra[3] or not otra[5] or len(texto) + len(otra[1]) > JUNTAS:
                self._guardada = otra
                break
            texto += " " + otra[1]
            self.faltan -= 1
        return texto

    async def _adelantar(self, turno: int, texto: str, animo: str) -> tuple[bytes, float, bytes] | None:
        async with self._a_la_vez:
            return await self._audio(texto, animo) if turno == self.turno else None

    async def _audio(self, texto: str, animo: str, privada: bool = False) -> tuple[bytes, float, bytes]:
        """Nunca falla: si se cayera aquí, dejaría mudas todas las frases siguientes."""
        for crear in (lambda: self._hablar(texto, animo, privada), lambda: asyncio.to_thread(self.sintetizar, texto)):
            try:
                audio = await crear()
                return audio, _duracion(audio), await asyncio.to_thread(boca.movimiento, audio)
            except Exception:
                logging.exception("Una frase se quedó sin audio")
        return _silencio(), 0.1, b""  # al sonar, la interfaz avisa que terminó

    async def _hablar(self, texto: str, animo: str = "normal", privada: bool = False) -> bytes:
        idioma = idiomas.detectar(texto, self.idioma)
        _, ritmo, tono, _ = animos.ANIMOS[animo]
        velocidad = round(self.velocidad * ritmo, 2)
        for voz in await asyncio.to_thread(self._por_orden, idioma, privada):
            if time.monotonic() < self._descanso.get(voz, 0) or not nube.habla(voz, idioma):
                continue
            try:
                if voz.startswith("pc-"):
                    return await asyncio.to_thread(self._natural, texto, voz, velocidad, idioma)
                audio = await asyncio.to_thread(nube.sintetizar, texto, voz, velocidad, idioma, tono, animo)
                self._tropiezos.pop(voz, None)
                return audio
            except nube.Pasajero as e:
                if time.monotonic() > self._descanso.get(voz, 0):  # si no, es que fallaron varias a la vez
                    van = self._tropiezos[voz] = self._tropiezos.get(voz, 0) + 1
                    self._descanso[voz] = time.monotonic() + TROPIEZOS[min(van, len(TROPIEZOS)) - 1]
                    logging.info("Voz %s: %s", voz, e)
            except (Rechazada, OSError, ValueError) as e:
                logging.warning("Voz %s: %s", voz, e)
                avisado = time.monotonic() < self._descanso.get(voz, 0)  # fallaron varias frases a la vez
                self._descanso[voz] = time.monotonic() + 600
                if voz == self.elegida and not avisado:
                    await self.enviar({"tipo": "error", "texto": str(e) if isinstance(e, Rechazada) else "Falló la voz de internet."})
            except Exception:  # algo raro con esta frase; la siguiente lo vuelve a intentar
                logging.exception("Voz %s", voz)
        return await asyncio.to_thread(self.sintetizar, texto)  # la básica, que solo habla español

    def _por_orden(self, idioma: str = "es", privada: bool = False) -> list[str]:
        """Las voces con que se intenta cada frase, antes de la básica."""
        if not self.elegida or self.elegida.startswith("pc-"):
            return [self.elegida] * bool(self.elegida)
        lista = [self.elegida]
        if self.elegida.startswith(nube.FISH):
            lista = [self.elegida] * (not privada) + [nube.respaldo(idioma, self.cubre)]
        return [v for v in lista if v] + [natural.RESPALDO] * bool(natural.disponibles())

    def reservar(self) -> None:
        """Lo que viene sale de sus correos, su calendario o un documento. Fish Audio puede entrenar con lo que recibe, así
        que esa respuesta no se le manda."""
        if not self.privada():
            logging.info("Voz: paso a la que cubre, por algo privado")
        self._privada, self._acabo, self._sigue = True, 0.0, False

    def soltar(self) -> None:
        """Terminó esa respuesta: vuelve la de siempre."""
        self._privada, self._acabo, self._sigue = self._privada and not self._sigue, time.monotonic(), False

    def empezar(self) -> None:
        """Va a contestar otra cosa. Si le habló enseguida de algo privado, puede ser de lo mismo, aunque ya no lo vuelva a abrir."""
        self._sigue = self._privada and time.monotonic() < max(self._acabo, self._suena_hasta) + QUEDA
        self._privada, self._acabo = self._sigue, 0.0

    def otra_cosa(self) -> None:
        """Lo que le pidió ahora no tiene que ver con lo privado de antes."""
        self._privada, self._sigue = self._privada and not self._sigue, False

    def privada(self) -> bool:
        return self._privada and not self._acabo

    def _natural(self, texto: str, voz: str, velocidad: float, idioma: str) -> bytes:
        return natural.sintetizar(texto, voz, velocidad, self._suena_hasta - time.monotonic(), idioma)

    async def preparar(self) -> None:
        if self.elegida and not self.elegida.startswith("pc-"):
            await asyncio.to_thread(nube.preparar, self.elegida, self.idioma, self.cubre)

    def reintentar(self) -> None:
        self._descanso.clear()
        self._tropiezos.clear()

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

    def encolar(self, texto: str, animo: str = "normal", gesto: bool = False, privada: bool = False) -> None:
        """Lo dice de corrido, sin partirlo en frases. `gesto`: además lo actúa con el cuerpo. `privada`: con la voz que cubre."""
        texto = re.sub(r"\s*\bxd+\b", "", texto, flags=re.I)  # se oiría deletreado
        if re.search(r"\w", texto):
            self.faltan += 1
            texto, adelanto, privada = texto.strip(), None, privada or self.privada()
            if self.elegida.startswith(nube.FISH) and not privada:  # se van pidiendo varias frases a la vez, y así no hay pausas entre ellas
                adelanto = asyncio.create_task(self._adelantar(self.turno, texto, animo))
            self._cola.put_nowait((self.turno, texto, animo, gesto, adelanto, privada))

    def callar(self) -> None:
        self.turno += 1
        self.faltan = 0
        self._suena_hasta = 0.0
        self._resto = self._animo = ""
