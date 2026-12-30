"""Escucha el micrófono y entiende lo que se dice, todo dentro del PC.

El audio vive solo en memoria. Lo que no va dirigido al asistente se descarta
en `Atencion` sin guardarse, mostrarse ni enviarse a ningún lado.
"""

import contextlib
import logging
import queue
import re
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from difflib import SequenceMatcher
from typing import NamedTuple

import numpy as np

import atajos
import canciones
import fallos
import monologo
import pronuncia
import quien
import tono
import vocabulario
from comun import DATOS, Rechazada, leer_json, normalizar
from escucha import Escucha

LIMPIO = DATOS / "microfono-limpio.json"  # lo deja `conectados/microfono`
MUESTRAS = 16_000
BLOQUE = 4096            # 0,256 s
SILENCIO = 4             # bloques callados que cierran una frase
PRONTO = 2               # y desde cuántos se va entendiendo lo dicho, por si ya terminó
ESPERA = 5               # y los que se le dan de más si quedó a medias: «Lena, búscame…»
ANTES = 3                # bloques de antes de la voz que se guardan, para no comerse el comienzo
MAXIMO = 60              # bloques: 15 s
SIN_USO = 90             # segundos sin oír nada para ella que aguarda en un juego antes de soltar el modelo
RESPIRO = 2              # bloques callados que cortan un pedazo cuando lee de corrido: medio segundo, lo de un punto
ENCIMA, DESDE = 5, 8     # bloques en que se busca su voz mientras ella habla, y hasta dónde se mira atrás para no perder su comienzo
CORTA = 27                # hasta aquí, casi siete segundos, si quedó a medias se vuelve a oír todo junto; una más larga va por pedazos
SEGUIDO = 6.0             # segundos: si sigue hablando tan pronto, no había terminado
SALTO, CAIDA = 14, 18    # decibeles entre el ruido del cuarto y quien habla cerca
SALUDOS = {"oye", "hola", "hey", "ey", "ok", "eh"}
SONIDOS = {"m", "mm", "mmm", "hm", "hmm", "mhm", "uh", "um", "uhm", "eh", "ah", "oh", "h"}  # así se transcribe una tos
# Nadie termina una frase aquí: está pensando cómo sigue.
A_MEDIAS = set("""a al ante con de del desde e el en entre hacia hasta la las lo los mi mis o para pero por porque que se si sin sobre su sus
tu tus u un una unas unos y este esta ese esa pon ponme abre abreme cierra busca buscame escribe escribele manda mandale dile dime reproduce
eh em este mm""".split())
CALLAR = {"para", "callate", "detente", "silencio", "basta", "olvidalo", "nada"}


# Con estas empieza una orden o una pregunta. Detrás de un nombre mal oído, confirman que era con el asistente.
CASI_LLAMADA = 10.0  # y si detrás viene un «¿me escuchas?»: sin su nombre, la diferencia no baja de 14
CASI_IGUAL = 5.6  # cuánto menos probable puede ser su nombre que lo que se oyó; con otras palabras y un pedido detrás, la diferencia pasa de 8
ORDENES = set("""abre abreme cierra pon ponme po pom quita sube subele baja bajale para pausa sigue continua reproduce
siguiente anterior silencia busca buscame dime di cuentame explicame ayudame lee leeme escribe escribele manda mandale
envia enviale responde respondele contesta crea haz hazme borra mueve copia guarda recuerdame agenda apaga reinicia
bloquea minimiza maximiza muestra muestrame mira revisa resume resumeme traduce traduceme puedes podrias quiero
necesito recuerda acuerdate olvida que cual cuales como cuando donde quien cuanto cuanta cuantos cuantas""".split())


# Con lo que uno arranca antes de llamarla: «a ver, Lena…», «bueno, Lena…», «no, Lena, esa no».
MULETILLAS = SALUDOS | set("""a ver bueno buenas buenos dias tardes noches mira mire no si ya listo listos entonces pues pero y gracias espera esperate escucha
escuche escuchame que la ahora dale eche aja vale ay ah uy oiga okay bien perfecto tranquila perdon perdona disculpa venga vamos hoy o sea este
claro nombe ombe hombe men mejor tambien ademas luego despues otra cosa por favor porfa""".split())
# Ante estas, su nombre al final es de quien se habla: «ella es Lena», «le puse Lena», «le dije a Lena».
NOMBRANDO = set("a es era soy fue puse puso pusieron llama llamo llamaba llame de del con la para por y o como dice dijo digo decir dije sin mi tu su sobre que".split())
DE_ELLA = r"(?:se llama|me dijo|le dijo|nos dijo|dijo|dice que|puso|tiene|es (?:mi|la|el|una?|muy|de)|era)\b"  # «Lena se llama mi asistente»
# Esto solo se le dice a alguien que está oyendo: detrás de un nombre parecido al suyo, era con ella aunque falte la coma.
LE_HABLA = re.compile(r"(?:(?:ya|no|si|tu|ahora|todavia|aun|por ?que|es que|acaso) )*(?:me (?:escuchas?te|escuchas|oyes|oiste|oistes|entiendes|entendiste|copias|respondes|contestas|haces caso)"
                      r"|(?:me (?:escucha|oye)|estas|despierta)$|(?:estas|sigues|andas) (?:ahi|aqui|despierta|dormida|viva|lista|ocupada|sorda|bien)|te (?:estoy hablando|hablo|dormiste|fuiste|moriste|quedaste)"
                      r"|(?:contesta|responde|habla|escucha|oye|atiende)me|despiertate|respondes|contestas)\b")
MAL_PON = r"(?i)^(pom?|(?:con|por)(?= m[uú]sica))\b"  # así se oye a veces «pon»


def a_medias(texto: str) -> bool:
    """Si la frase quedó en el aire. «Para» o «dime» solas, tras su nombre, sí son una orden completa."""
    palabras = re.findall(r"\w+", normalizar(texto))
    if not palabras or texto.rstrip().endswith("?"):
        return False
    return palabras[-1] in A_MEDIAS and not (len(palabras) <= 2 and palabras[-1] in ("para", "dime", "si", "esta", "este", "esa", "ese"))


def _solo(texto: str) -> str:
    return " ".join(re.findall(r"\w+", normalizar(texto)))


def _parecido(dicha: str, nombre: str) -> float:
    return SequenceMatcher(None, dicha, nombre).ratio()


def le_habla(texto: str) -> bool:
    """«¿Me escuchas?», «¿estás ahí?», «contéstame»."""
    return LE_HABLA.match(_solo(texto)) is not None


def _al_comienzo(texto: str, buscado: str) -> str | None:
    """La orden de una frase que empieza llamando al asistente, aunque su nombre se haya oído mal."""
    palabras = list(re.finditer(r"\w+", texto))
    saludo = ""
    for n, m in enumerate(palabras[:3]):
        dicha, resto = normalizar(m[0]), texto[m.end():].strip(" ,.;:!¡")
        if dicha == buscado:  # «hoy Lena, pon…» es un «oye» mal oído; «hoy Lena vino» no
            return None if saludo == "hoy" else resto
        sigue = normalizar(palabras[n + 1][0]) if n + 1 < len(palabras) else ""
        parecido = _parecido(dicha, buscado)
        if parecido >= 0.75:
            # «Elena, abre…», «Plena abre…» y «Oye, Elena» son un «Lena» mal oído; «Elena viene a cenar» no.
            if re.match(r"\s*[,.!:]\s*\W*\w", texto[m.end():]) or sigue in ORDENES or re.match(MAL_PON, resto) or le_habla(resto):
                return resto
            if saludo not in ("", "hola", "hoy") or (not sigue and not saludo and parecido > 0.75):
                return resto
        # «Lenapon música» o «Le napon música»: el nombre quedó pegado a la orden.
        for hasta in palabras[n:n + 2]:
            junto = normalizar(re.sub(r"\W", "", texto[m.start():hasta.end()]))
            if junto.startswith(buscado) and junto[len(buscado):] in ORDENES:
                return junto[len(buscado):] + texto[hasta.end():].rstrip(" .")
        if dicha not in SALUDOS and dicha != "hoy":
            break
        saludo = dicha
    return None


def _entre_medias(frase: str, buscado: str) -> str | None:
    """La orden cuando la nombra a mitad de la frase: «bueno, Lena, pon…», «esa no es, Lena, pon la otra». Hablar de ella no es
    llamarla: «esta es Lena, mi asistente», «le dije a Lena que…»."""
    for m in re.finditer(r"\w+", frase):
        if normalizar(m[0]) != buscado or not (antes := re.findall(r"\w+", normalizar(frase[:m.start()]))):
            continue
        resto = frase[m.end():]
        pausa, resto = re.match(r"\s*[,:;!]", resto) is not None, resto.strip(" ,.;:!¡¿")
        sigue = normalizar(palabra[0]) if (palabra := re.match(r"\w+", resto)) else ""
        pide = sigue in ORDENES or sigue in CALLAR or re.match(MAL_PON, resto) is not None
        if len(antes) <= 5 and set(antes) <= MULETILLAS and (pausa or pide or not resto):
            return resto
        if frase[:m.start()].rstrip().endswith(","):
            if pausa and pide:
                return resto
            if antes[0] in ORDENES and (not resto or re.match(r"(?i)por fa|gracias", resto)):  # «Abre la calculadora, Lena, por favor»
                return frase[:m.start()].strip(" ,")
    return None


def separar_nombre(texto: str, nombre: str) -> str | None:
    """Lo que se le pide al asistente, o None si no lo llamaron por su nombre."""
    buscado = normalizar(nombre)
    texto = re.sub(rf"(?i)^(\W*(?:oye|hey|ey))({re.escape(nombre)})\b", r"\1 \2", texto) if nombre else texto  # «Oyelena»
    # También cuenta si llaman tras otra frase: «No sé. Lena, abre…», o con un video sonando de fondo.
    comienzos = [m.end() for m in re.finditer(r"(?:^|[.!?…]\s)", texto)]
    for n in comienzos:
        orden = _al_comienzo(texto[n:], buscado)
        if orden is not None and not re.match(rf"\W*{re.escape(buscado)} +{DE_ELLA}", normalizar(texto[n:])):
            return re.sub(MAL_PON, "pon", orden)
    for n in comienzos:
        orden = _entre_medias(texto[n:], buscado)
        if orden is not None:
            return re.sub(MAL_PON, "pon", orden)
    # «Abre la calculadora, Lena»
    palabras = list(re.finditer(r"\w+", texto))
    if len(palabras) > 1:
        primera, penultima, ultima = (normalizar(palabras[n][0]) for n in (0, -2, -1))
        coma = texto[palabras[-2].end():palabras[-1].start()].strip() != ""
        if (ultima == buscado and (coma or penultima not in NOMBRANDO or primera in ORDENES)) \
                or (_parecido(ultima, buscado) > 0.75 and primera in ORDENES):
            return texto[:palabras[-1].start()].strip(" ,.")
    return None


def llama_a_alguien(texto: str, desde: int = 0) -> bool:
    """«¿Me escuchas?», o «Leila, ¿me escuchas?»: hasta dos palabras antes, que pueden ser un nombre."""
    dicho = _solo(texto).split()
    return len(dicho) <= 8 and any(le_habla(" ".join(dicho[n:])) for n in range(desde, 3))


def quiza_su_nombre(texto: str, nombre: str) -> bool:
    """Si el comienzo se parece a su nombre, para mirarlo con más cuidado. Es solo un primer filtro: casi todo lo que se oye no va con ella."""
    if llama_a_alguien(texto, 1):
        return True
    comienzo = re.sub(r"[^a-z]", "", normalizar(re.sub(r"(?i)^\W*(?:oye|hoy|hey|ey|hola)\b", "", texto)))[:len(nombre) + 3]
    buscado = normalizar(nombre)
    return any(_parecido(comienzo[a:a + n], buscado) >= 0.7 for a in range(3) for n in range(len(buscado) - 1, len(buscado) + 2) if len(comienzo[a:]) >= n)


def pide_algo(orden: str | None) -> bool:
    """Si es claramente una orden, y no el resto de una charla."""
    if not orden:
        return False
    primera = normalizar(re.match(r"\W*(\w*)", orden)[1])
    return primera in ORDENES or le_habla(orden) or set(re.findall(r"\w+", normalizar(orden))) <= CALLAR or atajos.buscar(orden) is not None or canciones.puede_ser(orden)


def el_de_verdad(sd) -> int | None:
    """Cuál abrir cuando las demás apps usan el micrófono sin ruido: con ese filtro se le entiende peor. None es el de Windows."""
    d = leer_json(LIMPIO, {"encendido": False, "microfono": ""})
    if not d["encendido"] or not d["microfono"]:
        return None
    # En la primera lista, la que usa ella, los nombres vienen cortados.
    return next((i for i, x in enumerate(sd.query_devices()) if x["max_input_channels"] and x["name"] and d["microfono"].startswith(x["name"])), None)


_SI = r"(?:si+|dale|ok|okey|okay|vale|claro|listo|hazlo|hagale|adelante|de una|permite|permitelo|permitido|confirmo|por favor|porfa|que si)"
_NO = r"(?:no+|nada|cancela|cancelalo|dejalo|deja|mejor|espera|todavia|asi|lo|hagas|gracias)"


def si_o_no(texto: str) -> bool | None:
    """Lo que contestó a «¿lo hago?». None si dijo otra cosa."""
    t = " ".join(re.findall(r"\w+", normalizar(texto)))
    if re.fullmatch(rf"{_SI}(?: {_SI})*", t):
        return True
    return False if re.fullmatch(rf"(?:no+|nada|cancela|cancelalo|dejalo|mejor no)(?: {_NO})*", t) else None


class Atencion:
    """Decide qué frases son para el asistente."""

    SEGUNDOS = 8
    SUYOS = 30   # si reconoce la voz de su dueño, le puede seguir la charla más rato sin que la nombre
    JUGANDO = 40  # y en un juego hay que darle tiempo de pensar
    CONTANDO = 90  # o si están armando una historia: se queda callado imaginándola y sigue
    MARGEN = 14  # decibeles que puede bajar la voz entre que la llaman y lo que sigue

    def __init__(self, nombre: str, piso=lambda: None):
        self.nombre = nombre
        self.piso = piso          # () -> decibeles por debajo de los cuales nadie le está hablando
        self.hasta = self.hasta_suya = 0.0
        self.llamada: float | None = None  # a qué volumen dijeron su nombre
        self.jugando = False
        self.contando = lambda: False
        self.pregunto = lambda: False  # le está pidiendo permiso para algo
        self.motivo = ""          # por qué no le hizo caso a lo último

    def atender(self) -> None:
        ahora = time.monotonic()
        self.hasta, self.hasta_suya = ahora + (self.JUGANDO if self.jugando else self.SEGUNDOS), ahora + (self.CONTANDO if self.contando() else self.JUGANDO if self.jugando else self.SUYOS)

    def soltar(self) -> None:
        self.hasta = self.hasta_suya = 0.0

    def _es_ruido(self, texto: str, volumen: float | None) -> bool:
        if set(re.findall(r"\w+", normalizar(texto))) <= SONIDOS:
            return True
        if volumen is None:
            return False
        piso = self.piso()
        if self.llamada is None:  # le escribieron, o habló por su cuenta
            return piso is not None and volumen < piso
        # Lo habitual no puede dejar por fuera a quien acaba de llamarla más bajito, o con otro micrófono.
        limite = self.llamada - self.MARGEN
        return volumen < (limite if piso is None else max(limite, min(piso, self.llamada - 6)))

    def decidir(self, texto: str, inicio: float, ocupada: bool, volumen: float | None = None, suya: bool | None = None,
                encima: bool = False, dijo: str = "") -> tuple[str, str] | None:
        """('llamada'|'callar'|'orden', texto), o None si no era con el asistente.

        `ocupada` indica que hablaba o pensaba: entonces cuenta su nombre, o una orden clara y tan fuerte como cuando la
        llamó, que no sea lo que ella está diciendo (`dijo`), porque el micrófono también oye los altavoces. Sin su nombre,
        además tiene que sonar como quien la llamó, y no como el ruido del cuarto.
        `suya`: es la voz de su dueño, y no hay que mirar el volumen; None si la frase fue muy corta para saberlo.
        `encima`: habló mientras ella hablaba.
        """
        orden, self.motivo = separar_nombre(texto, self.nombre), ""
        if orden is None:
            # Un «sí» o un «pausa» no alcanza para reconocer la voz, pero si suena tan cerca como quien la llamó, es la misma persona.
            cerca = suya is None and None not in (volumen, self.llamada) and volumen >= self.llamada - 6
            contesta = self.pregunto() and (suya or cerca) and si_o_no(texto) is not None
            clara = (suya or cerca) and atajos.buscar(texto) is not None or cerca and set(re.findall(r"\w+", normalizar(texto))) <= CALLAR
            limite = self.hasta_suya if suya or cerca and clara else self.hasta
            if contesta:
                return "orden", texto.strip()
            if ocupada and not (clara and _solo(texto) not in _solo(dijo)):
                self.motivo = "estaba ocupada"
            elif not encima and not ocupada and inicio > limite:
                self.motivo = "sin mi nombre"
            elif self._es_ruido(texto, None if suya else volumen):
                self.motivo = "muy bajito"
            if self.motivo:
                return None
            orden = texto.strip()
        else:
            self.llamada = volumen
            if not orden:
                return "llamada", ""
        if set(normalizar(re.sub(r"[^\w ]", "", orden)).split()) <= CALLAR:
            return "callar", ""
        return "orden", orden


class Fondo:
    """Reconoce el ruido de siempre del cuarto, para no gastar procesador en transcribirlo."""

    MINIMO, GUARDA, MARGEN, VIGENCIA = 5, 12, 6, 90  # frases, frases, decibeles, segundos
    PRUEBA = 2  # una de cada tantas sí se transcribe: si resulta que la llamaban, no era ruido

    def __init__(self, piso=lambda: None):
        self.piso = piso  # el mismo de Atencion
        self.oidos: list[tuple[float, float]] = []
        self.saltados = 0

    def parece(self, volumen: float, ahora: float) -> bool:
        """Si suena al de siempre, sin tomar nota."""
        piso = self.piso()
        vigentes = [v for t, v in self.oidos if ahora - t < self.VIGENCIA][-self.GUARDA:]
        return piso is not None and volumen < piso and len(vigentes) >= self.MINIMO and volumen < np.median(vigentes) + self.MARGEN

    def es_ruido(self, volumen: float, ahora: float) -> bool:
        piso = self.piso()
        if piso is None or volumen >= piso:
            return False
        conocido = self.parece(volumen, ahora)
        self.oidos = [(t, v) for t, v in self.oidos if ahora - t < self.VIGENCIA][-self.GUARDA:]
        self.oidos.append((ahora, volumen))
        if not conocido:
            return False
        self.saltados += 1
        return self.saltados % self.PRUEBA != 0

    def la_llamaron(self) -> None:
        """Hablan así de bajito, por ejemplo con otro micrófono: hay que aprender el fondo de nuevo."""
        self.oidos.clear()


class Toma:
    """Un rato de micrófono que otro pide entero, para dictar o reconocer una canción. Nada de eso es una orden para ella."""

    def __init__(self, desde: float):
        self.desde = self.visto = desde
        self.bloques: list[np.ndarray] = []

    def sumar(self, ahora: float, previos, bloque: np.ndarray) -> None:
        if not self.bloques:
            self.bloques = [b for i, b in enumerate(reversed(previos), 1) if ahora - i * BLOQUE / MUESTRAS > self.desde][::-1]
        if ahora > self.desde:
            self.bloques.append(bloque)
        self.visto = ahora

    def hasta(self, cuando: float) -> np.ndarray:
        """Lo que entró hasta entonces, aunque el oído venga atrasado."""
        limite = time.monotonic() + max(0.0, cuando - time.monotonic()) + 10
        while self.visto < cuando:
            if time.monotonic() > limite:
                raise Rechazada("El micrófono no está dando sonido.")
            time.sleep(0.03)
        return np.concatenate(self.bloques) if self.bloques else np.zeros(0, np.float32)


class Oida(NamedTuple):
    """Lo que se sacó de una frase antes de estar seguros de que terminó."""
    parecido: float | None
    atenta: bool
    versiones: list[str]  # vacía si no se transcribió


def partir(audio: np.ndarray, maximo: float = 14.0) -> list[np.ndarray]:
    """En pedazos que le quepan al oído, cortando donde menos suena."""
    pedazos, largo, ventana = [], int(maximo * MUESTRAS), MUESTRAS // 5
    while len(audio) > largo:
        final = audio[largo // 2:largo]
        fuerza = [float(np.square(final[i:i + ventana]).mean()) for i in range(0, len(final) - ventana, ventana // 2)]
        corte = largo // 2 + int(np.argmin(fuerza)) * (ventana // 2) + ventana // 2
        pedazos.append(audio[:corte])
        audio = audio[corte:]
    return [*pedazos, audio] if len(audio) else pedazos


def _a_volumen(audio: np.ndarray) -> np.ndarray:
    """Un micrófono dinámico da muy poca señal: se lleva la voz siempre al mismo volumen."""
    pico = float(np.percentile(np.abs(audio), 99.5))
    return np.clip(audio * min(0.5 / max(pico, 1e-6), 50), -1, 1).astype(np.float32)


class Oido:
    def __init__(self, al_oir, ocupada, al_fallar, piso=lambda: None, atenta=lambda _: False, dueno=None, suena=lambda: False,
                 al_interrumpir=lambda: None, al_extrano=lambda: None,
                 al_microfono=lambda hay: None, al_seguir=lambda texto, espera: None, cuenta=lambda: False):
        self.al_oir = al_oir          # (texto, inicio, ocupada, rasgos de la voz, volumen, otras versiones, fin, suya, encima)
        self.ocupada = ocupada        # () -> bool
        self.al_fallar = al_fallar    # (mensaje)
        self.piso = piso
        self.fondo = Fondo(piso)
        self.dueno = dueno or quien.Quien()
        self.solo_dueno = True        # no hacerle caso a nadie más
        self.suena = suena            # () -> bool: ella está hablando por los parlantes
        self.al_interrumpir = al_interrumpir  # apenas nota que su dueño le habla encima
        self.al_extrano = al_extrano  # la llamó alguien que no parece él
        self.al_microfono = al_microfono  # (hay): dejó de haber micrófono, o volvió
        self.al_seguir = al_seguir    # (lo que lleva dicho, cuánto se le va a esperar): sigue con la palabra
        self.cuenta = cuenta          # () -> bool: están con una de sus historias
        self.le_habla = False         # su dueño le está hablando ahora mismo: que no empiece a contestar
        self._fin = self._hablo = self._de_mas = 0.0  # cuándo terminó lo último que le dijo, cuánto duró, y lo que se le espera de más por haberlo cortado
        self.leer = None              # mientras aprende su voz: (texto, audio, volumen)
        self.seguir = None            # mientras lee un libro: (audio)
        self.apuntar = None           # mientras graba una clase: (texto, inicio)
        self.toma: Toma | None = None
        self._turno = threading.RLock()  # el modelo lo usan también quien dicta y quien graba una clase
        self._seguidas = 0
        self.atenta = atenta          # (cuándo) -> bool: lo dicho entonces puede ser con ella aunque no la nombren
        self.nombre = ""
        self.activo = threading.Event()
        self._nombres: list[str] = []
        self._cola: queue.Queue = queue.Queue(maxsize=400)
        self._modelo = None
        self._ligero = self._soltado = False  # en un juego suelta el modelo, y lo carga si le hablan
        self._usado = 0.0
        self._recien = None           # lo que oyó el modelo en la última frase, todavía sin pasar a palabras
        self._ultima: tuple[list[str], dict] | None = None  # y en la última que iba con ella; la siguiente la reemplaza
        self._adelanta = ThreadPoolExecutor(1, "adelanta")

    def iniciar(self) -> None:
        self.activo.set()
        threading.Thread(target=self._trabajar, daemon=True).start()

    def _trabajar(self) -> None:
        try:
            import sounddevice as sd
            from faster_whisper.vad import get_vad_model

            pronuncia.empezar_con(self.dueno.archivo.with_name("lectura.json"))
            self._palabras, self._nombres = (vocabulario.cambios, pronuncia.cambios), vocabulario.todas()
            self._modelo = Escucha(self._nombres, self.nombre)
            pronuncia.arreglar(["pon lista"], self._nombres)  # la primera vez tarda medio segundo: que no le toque a él
            self._vad = get_vad_model()
        except Exception:
            logging.exception("No se pudo preparar el oído")
            self.al_fallar("No pude preparar el oído. Puedes seguir escribiéndome.")
            return
        avisado = False
        while True:
            self.activo.wait()
            try:
                with sd.InputStream(device=el_de_verdad(sd), samplerate=MUESTRAS, channels=1, dtype="float32",
                                    blocksize=BLOQUE, callback=self._recibir):
                    if avisado:
                        logging.info("Micrófono: ya lo encontré")
                        self.al_microfono(True)
                    avisado = False
                    self._escuchar()
            except Exception as e:  # micrófono ausente, ocupado o desconectado
                self.le_habla = False  # si no, se quedaría esperando a que él termine
                if not isinstance(e, (sd.PortAudioError, OSError, ValueError, queue.Empty)):  # el micrófono está: falló Lena, y sigue oyendo
                    logging.exception("Falló el oído")
                    time.sleep(1)
                    continue
                if not avisado:
                    logging.warning("Micrófono: %s", e)
                    self.al_fallar("No encuentro el micrófono, o el sistema no me deja usarlo.")
                    self.al_microfono(False)
                    avisado = True
                time.sleep(3)
                with contextlib.suppress(Exception):  # la lista de micrófonos se lee una sola vez: sin esto, el que se conecte después no existe
                    sd._terminate()
                    sd._initialize()

    def _recibir(self, datos, _cuadros, _tiempo, _estado) -> None:
        try:
            self._cola.put_nowait((time.monotonic(), datos[:, 0].copy()))
        except queue.Full:
            pass

    def _escuchar(self) -> None:
        while not self._cola.empty():
            self._cola.get_nowait()
        previos: deque = deque(maxlen=ANTES)
        frase: list = []
        picos: list = []  # de los trozos con voz
        ultimos: deque = deque(maxlen=DESDE)
        callados, limite, encima, inicio, ocupada, interrumpio = 0, SILENCIO, 0, 0.0, False, False
        adelanto: Future | None = None
        mono: monologo.Monologo | None = None  # lo que lleva dicho, mientras se sabe si ya terminó
        de_otro, self.le_habla = False, False
        while self.activo.is_set():
            ahora, bloque = self._cola.get(timeout=5)  # si no llega audio, se perdió el micrófono
            if toma := self.toma:
                toma.sumar(ahora, previos, bloque)
                previos.append(bloque)
                frase, mono = [], self._entregar(mono)
                continue
            voz, pico = self.hay_voz(np.concatenate([*list(previos)[-2:], bloque])), tono.pico(bloque)
            ultimos.append(bloque)
            if self._la_interrumpe(ultimos, voz, pico):
                self.al_interrumpir()
                # Empezó donde subió el volumen: lo de antes es ella, por los altavoces.
                antes = [tono.pico(b) for b in ultimos]
                alto = max(antes[-ENCIMA:]) - 10
                desde = next(k for k in range(max(0, len(antes) - ENCIMA), len(antes)) if antes[k] > alto)
                while desde > 0 and antes[desde - 1] > alto:
                    desde -= 1
                desde = max(0, desde - 1)
                frase, picos, callados, limite = list(ultimos)[desde:-1], antes[-3:-1], 0, SILENCIO
                encima, inicio, ocupada, interrumpio = 0, ahora - (len(antes) - desde) * BLOQUE / MUESTRAS, False, True
            if not frase:
                picos, interrumpio, adelanto, de_otro = [], False, None, False
                self.le_habla = mono is not None
            # La mediana, y no lo más fuerte: un golpe en la mesa o una tecla haría pasar por silencio el resto de la frase.
            fuerte = float(np.median(picos)) if picos else pico
            # El ruido del cuarto a veces parece voz. Si alguien empieza a hablar encima, lo de antes no cuenta;
            # y cuando termina, el ruido que queda no alarga su frase. Un solo trozo fuerte es un golpe, no alguien.
            encima = encima + 1 if voz and pico > fuerte + SALTO and len(picos) >= ANTES else 0
            if encima == 2:
                frase = []
            elif pico < fuerte - CAIDA and len(picos) >= ANTES:
                voz = False
            if not frase:
                if voz:
                    frase, picos, callados, limite = [*previos, bloque], [pico], 0, SILENCIO
                    inicio, ocupada = ahora - (encima > 0) * BLOQUE / MUESTRAS, self.ocupada()
                    encima = 0
                elif mono and ahora >= mono.vence:
                    mono = self._entregar(mono)
                previos.append(bloque)
                continue
            previos.append(bloque)
            frase.append(bloque)
            if voz:
                if not encima:
                    picos.append(pico)
                callados, limite, adelanto = 0, SILENCIO, None
                if len(picos) == ENCIMA and (mono or ocupada and self.atenta(inicio)) and self.dueno.la_conoce:
                    es_el = self.dueno.es_suya(self.dueno.parecido(np.concatenate(frase[-ENCIMA:])))
                    de_otro, self.le_habla = es_el is False, bool(mono or es_el)
            else:
                callados += 1
                if callados == PRONTO and not (interrumpio or self.leer or self.seguir or self.apuntar):
                    adelanto = self._adelanta.submit(self._adelantar, np.concatenate(frase), inicio, mono is not None)
            if mono and de_otro and ahora >= mono.vence:  # lo que suena ahora es otra persona, o un video
                mono = self._entregar(mono)
            if self.seguir and (callados >= RESPIRO or len(frase) >= MAXIMO):
                frase = self._pedazo_leido(frase, callados)
                previos = deque([] if frase else [bloque], maxlen=ANTES)  # sin la cola de lo que ya leyó
                continue
            if callados < limite and len(frase) < MAXIMO and not (limite == SILENCIO and adelanto and adelanto.done() and self._ya_esta(adelanto.result())):
                continue
            resto: list = []
            if callados < SILENCIO and len(frase) >= MAXIMO:  # no ha parado en 15 segundos: se corta donde menos suena, y lo demás sigue
                frase, resto = self._cortar(frase)
                adelanto, limite = None, SILENCIO
            cortado, dura = bool(resto), (len(frase) - callados * (not resto)) * BLOQUE / MUESTRAS
            if limite == SILENCIO:  # si ya se esperó de más y no dijo nada, vale lo que se había entendido
                ocupada = not interrumpio and (ocupada or self.ocupada())
                audio = np.concatenate(frase)
                volumen = tono.volumen(audio)
                if self.leer:
                    self.leer(self.transcribir(audio, True)[0], audio, volumen)
                    frase, inicio = resto, inicio + dura
                    continue
                if self.apuntar and not interrumpio and not self.suena():
                    dicho = self.transcribir(audio, True)[0]
                    if separar_nombre(dicho, self.nombre) is None:  # si la nombran, sigue el camino de siempre
                        if self.apuntar:
                            self.apuntar(dicho, inicio)
                        frase, inicio = resto, inicio + dura
                        continue
                if not interrumpio and self.fondo.es_ruido(volumen, inicio):
                    frase, inicio = resto, inicio + dura
                    continue
                oida = adelanto.result() if adelanto else None
                parecido = oida.parecido if oida else self.dueno.parecido(audio)
                # Lo que claramente dijo otro ni se transcribe. Si no es tan claro, se mira si la llamó.
                if parecido is not None and self.solo_dueno and not interrumpio and parecido < self.dueno.umbral - 2 * quien.HOLGURA:
                    logging.info("Oído: %.1f s, %.0f dB, otra voz (%.2f)", len(audio) / MUESTRAS, volumen, parecido)
                    fallos.descarto(len(audio) / MUESTRAS, volumen, parecido)
                    frase, inicio = resto, inicio + dura
                    continue
                if not interrumpio and self.dueno.es_suya(parecido) and self.suena():  # fue tan corto que no se notó a tiempo
                    ocupada, interrumpio = False, True
                    self.al_interrumpir()
                atenta = interrumpio or mono is not None or self.atenta(inicio)
                versiones = oida.versiones if oida and oida.versiones and oida.atenta == atenta else self._entender(audio, atenta)
                texto = versiones[0]
                orden = separar_nombre(texto, self.nombre)
                if not mono and len(frase) <= CORTA and (orden is not None or atenta) and a_medias(texto if orden is None else orden):
                    limite += ESPERA  # se quedó pensando: si sigue hablando, es la misma frase
                    continue
            frase = resto
            suya = True if interrumpio else self.dueno.es_suya(parecido, orden is not None)
            if suya is not False and orden is not None:
                self.fondo.la_llamaron()
            # Para poder ajustar el oído, sin guardar nada de lo dicho.
            logging.info("Oído: %.1f s, %.0f dB, %s%s%s", len(audio) / MUESTRAS, volumen,
                         "me llamaron" if orden is not None else "sin mi nombre" if texto else "no se entendió",
                         "" if parecido is None else f", voz {parecido:.2f}", ", me interrumpió" if interrumpio else "")
            desde, inicio = inicio, inicio + dura
            if suya is False and self.solo_dueno:
                fallos.descarto(len(audio) / MUESTRAS, volumen, parecido)
                if orden is not None:
                    self.al_extrano()
                continue
            # Si la interrumpió, se avisa aunque no se entienda nada: está callada, esperando a saber qué quería.
            if not (texto or interrumpio) or mono and not suya and volumen < mono.volumen - SALTO:
                continue
            if orden is not None and set(_solo(orden).split()) <= CALLAR and orden:  # «Lena, olvídalo»: ya no quiere que conteste a eso
                mono = None
            fin = ahora if resto else ahora - callados * BLOQUE / MUESTRAS
            if mono is None:
                # Si se le estaba contestando y él siguió, no había terminado: que la próxima vez tenga más paciencia.
                sigue = orden is None and ocupada and desde - self._fin < SEGUIDO and self._hablo >= monologo.LARGA / 2
                if desde - self._fin > monologo.RATO:
                    self._de_mas = 0.0
                elif sigue:
                    self._de_mas = min(self._de_mas + 1.0, monologo.TOPE_DE_MAS)
                mono = monologo.Monologo(self.nombre, desde, ocupada, interrumpio, volumen, self._hablo if sigue else 0.0)
            elif mono.pedazos and set(_solo(texto).split()) <= SONIDOS:  # «mmm»: está pensando cómo sigue
                mono.vence = max(mono.vence, ahora + 1.5)
                continue
            mono.sumar(texto, orden, versiones, audio, dura, fin, suya, cortado)
            espera = self._paciencia(mono, orden if orden is not None else texto) if orden is not None or atenta else 0.0
            if (resto and (orden is not None or atenta) or espera) and mono.segundos < monologo.MAS_LARGO:
                mono.vence, self.le_habla = ahora + espera, True
                try:
                    self.al_seguir(mono.texto(), espera)
                except Exception:  # es solo para mostrarlo: no vale perder lo que lleva dicho
                    logging.exception("No se pudo mostrar lo que va diciendo")
                continue
            mono = self._entregar(mono)

    def _paciencia(self, m: monologo.Monologo, ultimo: str) -> float:
        """Segundos que se le van a esperar, además del de siempre, por si está pensando cómo sigue."""
        if m.pedazos == 1 and (not ultimo or atajos.buscar(ultimo) is not None):
            return 0.0
        return monologo.paciencia(ultimo, m.segundos + m.llevaba, m.aviso, self.cuenta(), a_medias(ultimo), self._de_mas)

    def _entregar(self, m: monologo.Monologo | None) -> None:
        """Ya terminó: que le contesten."""
        if m and self.activo.is_set():
            self._fin, self._hablo = m.fin, m.segundos + m.llevaba
            if m.pedazos > 1:
                logging.info("Oído: %.0f s seguidos, en %d pedazos", m.segundos, m.pedazos)
            texto = m.texto() if m.pedazos > 1 else m.versiones[0]
            self.al_oir(texto, m.inicio, m.ocupada, tono.medir(m.audio, texto), m.volumen, m.otras(), m.fin, m.suya, m.interrumpio)

    def _cortar(self, frase: list) -> tuple[list, list]:
        """Hasta donde menos suena, y lo que sigue."""
        audio = np.concatenate(frase)
        n = round(len(partir(audio)[0]) / BLOQUE)
        return frase[:n], frase[n:]

    def _entender(self, audio: np.ndarray, atenta: bool) -> list[str]:
        with self._turno:
            versiones, sonido = self.transcribir(audio, atenta), self._recien
        if atenta or separar_nombre(versiones[0], self.nombre) is not None:
            versiones = self._como_lo_dice(versiones)
            self._ultima = versiones, sonido
        return versiones

    # ---------- Volver a oír lo último que le dijeron ----------

    def oyo(self, orden: str) -> bool:
        """Si eso es lo último que le dijeron, y no algo escrito."""
        return self._ultima is not None and any(orden.strip() in (v.strip(), separar_nombre(v, self.nombre)) for v in self._ultima[0])

    def elegir(self, orden: str, armar) -> tuple[list[tuple[float, object]], int]:
        """Cuáles de las frases que arme `armar(modelo)` suenan más a lo último que le dijeron. Ver `Escucha.elegir`."""
        if not self.oyo(orden):
            return [], 1
        sonido = self._ultima[1]
        with self._turno:
            modelo = self._con_modelo()
            return modelo.elegir(sonido, armar(modelo))

    def versiones(self, orden: str) -> list[str]:
        """Las formas en que se pudo oír lo último que le dijeron, con su nombre si la nombró. Nada, si lo escribió."""
        return self._ultima[0] if self.oyo(orden) else []

    def en_su_sitio(self, orden: str, comienzos: list[str], nombres: list[tuple[str, object]], **como) -> list[tuple[float, object, str]]:
        """Qué nombres suenan más en un sitio de lo último que le dijeron. Ver `Escucha.en_su_sitio`."""
        if not (comienzos and nombres and self.oyo(orden)):
            return []
        sonido = self._ultima[1]
        with self._turno:
            modelo = self._con_modelo()
            return modelo.en_su_sitio(sonido, comienzos, modelo.lista(nombres), **como)

    def _adelantar(self, audio: np.ndarray, inicio: float, sigue: bool) -> Oida | None:
        """En otro hilo, mientras se confirma que ya terminó de hablar. Si sigue hablando, se tira."""
        try:
            parecido, atenta = self.dueno.parecido(audio), sigue or self.atenta(inicio)
            de_otro = parecido is not None and self.solo_dueno and parecido < self.dueno.umbral - 2 * quien.HOLGURA
            return Oida(parecido, atenta, [] if de_otro or self.fondo.parece(tono.volumen(audio), inicio) else self._entender(audio, atenta))
        except Exception:  # se hará como siempre, al terminar
            logging.exception("Al adelantar lo que dijo")
            return None

    def _ya_esta(self, oida: Oida | None) -> bool:
        """Una orden corta que no puede seguir de otra manera, como «pausa»: no hay que esperar el resto del silencio."""
        if not oida or not oida.versiones:
            return False
        orden = separar_nombre(oida.versiones[0], self.nombre)
        return (orden is not None or oida.atenta) and (not self.solo_dueno or self.dueno.es_suya(oida.parecido, orden is not None) is not False) \
            and atajos.completa(oida.versiones[0] if orden is None else orden)

    def _pedazo_leido(self, frase: list, callados: int) -> list:
        """Entrega lo que leyó. Si no ha parado en 15 segundos, corta donde menos suena y devuelve lo que sigue."""
        audio, resto = np.concatenate(frase), []
        if callados < RESPIRO:
            audio, *partes = partir(audio)
            resto = [p for parte in partes for p in np.split(parte, range(BLOQUE, len(parte), BLOQUE))]
        parecido = self.dueno.parecido(audio)
        # Ni la voz de otra persona ni la de ella: de aquí se aprende.
        if not self.suena() and (parecido is None or not self.solo_dueno or parecido >= self.dueno.umbral - 2 * quien.HOLGURA):
            self.seguir(audio)
        return resto

    def _la_interrumpe(self, ultimos: deque, voz: bool, pico: float) -> bool:
        """Si su dueño le está hablando encima. El micrófono también la oye a ella, así que solo cuenta esa voz."""
        if not (voz and self.dueno.la_conoce and self.suena() and not self.leer and not self.seguir) or ((piso := self.piso()) is not None and pico < piso):
            self._seguidas = 0
            return False
        parecido = self.dueno.parecido(np.concatenate(list(ultimos)[-ENCIMA:]))
        if parecido is None:  # aún es muy poco para saber
            return False
        self._seguidas = self._seguidas + 1 if self.dueno.es_suya(parecido) else 0
        if self._seguidas >= 2 or (self._seguidas and parecido >= self.dueno.umbral + 0.15):
            self._seguidas = 0
            return True
        return False

    def listo(self) -> bool:
        return (self._modelo is not None or self._soltado) and hasattr(self, "_vad")

    # ---------- Pesar menos mientras juega o falta memoria ----------

    def aligerar(self, si: bool) -> None:
        self._ligero = si
        if not si and self._soltado:  # ya puede tardar: que esté listo cuando le hable
            self._adelanta.submit(self.transcribir, np.zeros(MUESTRAS, np.float32))

    def puede_soltar(self) -> bool:
        """Si tiene un modelo que soltar y no lo está usando nadie."""
        return bool(self._ligero and self._modelo and not (self.toma or self.leer or self.seguir or self.apuntar))

    def descansar(self) -> bool:
        """Suelta el modelo, medio giga, si lleva un rato sin hacer falta. Cierto si lo soltó."""
        if not self.puede_soltar() or time.monotonic() - self._usado < SIN_USO:
            return False
        with self._turno:
            self._modelo, self._soltado, self._recien, self._ultima = None, True, None, None
        logging.info("Oído: suelto el modelo hasta que haga falta")
        return True

    def _con_modelo(self) -> Escucha:
        """Se llama con el turno tomado."""
        self._usado = time.monotonic()
        if self._soltado:
            self._modelo, self._soltado = Escucha(self._nombres, self.nombre), False
            logging.info("Oído: cargué el modelo en %.1f s", time.monotonic() - self._usado)
        return self._modelo

    @contextlib.contextmanager
    def tomando(self, desde: float):
        if not self.activo.is_set():
            raise Rechazada("Enciende el micrófono, que lo tengo apagado.")
        if self.toma or not self.listo():
            raise Rechazada("El oído está ocupado. Prueba en un momento.")
        self.toma = Toma(desde)
        try:
            yield self.toma
        finally:
            self.toma = None

    def pasar_a_texto(self, audio: np.ndarray) -> str:
        """Todo lo que se dijo, por largo que sea. Vacío si no habló nadie."""
        dicho = []
        for pedazo in partir(audio):
            entero = pedazo[: len(pedazo) // 512 * 512]
            if len(entero) and np.max(self._vad(entero)) > 0.5:
                dicho.append(self.transcribir(pedazo, True)[0])
        return " ".join(filter(None, dicho))

    def hay_voz(self, audio: np.ndarray) -> bool:
        audio = audio[: len(audio) // 512 * 512]
        return bool(np.max(self._vad(audio)[-BLOQUE // 512:]) > 0.5)

    def como_suena(self, audio: np.ndarray) -> list[str]:
        """Lo que se oye sin inclinarlo hacia nada, y después lo demás: para aprender cómo pronuncia."""
        with self._turno:
            versiones = self._transcribir(audio, True)
            modelo = self._con_modelo()
            oido = modelo.preparar(_a_volumen(audio))
            return list(dict.fromkeys([modelo.leer_rapido(oido) or versiones[0], *versiones]))

    def cambiar(self) -> None:
        """Empieza a usar el oído recién entrenado, o vuelve al de antes."""
        if self._modelo:  # si lo había soltado, al volver carga el nuevo
            nuevo = Escucha(self._nombres, self.nombre)
            with self._turno:
                self._modelo, self._palabras, self._soltado = nuevo, None, False

    def lo_leido(self, audio: np.ndarray, idioma: str = "es") -> str:
        """Tal como suena, sin inclinarlo hacia los nombres que ella espera."""
        with self._turno:
            modelo = self._con_modelo()
            return modelo.leer_rapido(modelo.preparar(_a_volumen(audio)), idioma)

    def _como_lo_dice(self, versiones: list[str]) -> list[str]:
        """Los nombres que él quiso decir, según cómo pronuncia."""
        jugando = vocabulario.ahora()
        entiende = lambda v: atajos.buscar(v if (o := separar_nombre(v, self.nombre)) is None else o) is not None
        try:
            return pronuncia.arreglar(versiones, jugando or self._nombres, bool(jugando), entiende, self.nombre)
        except Exception:  # si falla, que quede lo que se oyó
            logging.exception("Pronunciación")
            return versiones

    def transcribir(self, audio: np.ndarray, atenta: bool = False) -> list[str]:
        """Lo que se dijo, y otras formas en que se pudo oír."""
        with self._turno:
            return self._transcribir(audio, atenta)

    def _transcribir(self, audio: np.ndarray, atenta: bool) -> list[str]:
        modelo = self._con_modelo()
        if (self._palabras, modelo.nombre) != ((vocabulario.cambios, pronuncia.cambios), self.nombre):
            self._palabras, modelo.nombre = (vocabulario.cambios, pronuncia.cambios), self.nombre
            self._nombres = vocabulario.todas()
            modelo.esperar(self._nombres)
        oido = self._recien = modelo.preparar(_a_volumen(audio))
        rapido = modelo.leer_rapido(oido)
        la_llaman = separar_nombre(rapido, self.nombre) is not None
        if rapido and not la_llaman and quiza_su_nombre(rapido, self.nombre):
            # «Plena por normal», «Le enable YouTube»: si oírlo como su nombre es casi igual de probable y detrás viene un pedido, era con ella.
            saludo = re.match(r"\W*(\w+)", rapido)[1]
            como_nombre, menos = modelo.si_empezara(oido, f"{saludo}, {self.nombre}" if normalizar(saludo) in SALUDOS and le_habla(_solo(rapido).split(" ", 2)[-1]) else self.nombre)
            pedido = separar_nombre(como_nombre, self.nombre)
            if menos >= -(CASI_LLAMADA if le_habla(pedido or "") else CASI_IGUAL) and pide_algo(pedido):
                logging.info("Oído: su nombre sonó raro (%.1f)", menos)
                rapido, la_llaman = como_nombre, True
        # Lo que no va con ella, que es casi todo, se mira una sola vez.
        if not rapido or not (atenta or la_llaman):
            return [rapido]
        versiones = modelo.leer(oido)[:3]
        if la_llaman:  # que inclinarse hacia una canción no le borre el nombre
            versiones = sorted([*versiones, rapido], key=lambda v: separar_nombre(v, self.nombre) is None)
        # Los nombres en inglés se le dan mejor oyéndolos como inglés.
        return list(dict.fromkeys(v for v in (*versiones, modelo.leer_rapido(oido, "en")) if v)) or [rapido]
