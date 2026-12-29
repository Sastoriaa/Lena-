"""Voces de Azure, ElevenLabs o Fish Audio, opcionales. Las claves las escribe el usuario; cómo se guardan está en sistema.py."""

import base64
import contextlib
import functools
import hashlib
import http.client
import io
import json
import re
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from xml.sax.saxutils import escape

import boca
import idiomas
import sistema
from comun import Rechazada
from herramientas import DATOS

CLAVE = DATOS / "voz.clave"
CLAVE_FISH = DATOS / "voz-fish.clave"  # aparte, porque la de Azure sigue haciendo falta: es la de respaldo
GUARDADAS = DATOS / "frases"
PREFERIDA = "es-CO-SalomeNeural"
RESPALDO = "en-US-EvelynMultilingualNeural"  # cubre a Paula en inglés
CUBRE = "es-MX-LarissaNeural"  # y en español: Evelyn lo habla, pero como extranjera. De las latinas de Azure, la que más se parece a Paula
FISH = "fish-"  # así empiezan sus voces
PAULA = FISH + "28d27dadce5a41a68565c7d20ff43988"
MODELO_FISH = "s3-pro"  # cobra por letra, del saldo del usuario; «s3-pro-free» es gratis y tarda 15 segundos por frase
_API_FISH = "api.fish.audio"
RESPUESTAS = 550  # las que salen por un dólar, más o menos: medido con las suyas
# A Fish el ánimo se le pide dentro del texto, y al pagar cuenta como letras: por eso son cortas. Ninguna pide un ruido:
# con «[chuckling]» soltaba casi un segundo de risa antes de cada frase, también en mitad de un chiste.
_ANIMO_FISH = {"saludo": "[happy]", "alegre": "[happy]", "celebra": "[excited]", "risa": "[amused]", "tierna": "[soft tone]",
               "timida": "[shy]", "picara": "[playful]", "sorpresa": "[surprised]", "triste": "[sad]", "seria": "[serious]",
               "duda": "[uncertain]"}
MUESTRAS = 24_000
VIVA = 60  # segundos que se confía en una conexión sin usar
_AZURE = "tts.speech.microsoft.com"
_abiertas: dict[str, tuple[http.client.HTTPSConnection, float]] = {}
_hablando = threading.Lock()  # Azure dice los sonidos de una frase a la vez
# Azure no dice de qué región es una clave, así que se prueban estas.
REGIONES = ("eastus", "eastus2", "brazilsouth", "southcentralus", "westus", "westus2", "westus3", "centralus",
            "northcentralus", "westcentralus", "canadacentral", "westeurope", "northeurope", "francecentral",
            "uksouth", "swedencentral", "germanywestcentral", "italynorth", "switzerlandnorth")
PAISES = {"es-CO": "Colombia", "es-MX": "México", "es-AR": "Argentina", "es-CL": "Chile", "es-PE": "Perú",
          "es-VE": "Venezuela", "es-EC": "Ecuador", "es-CR": "Costa Rica", "es-US": "Estados Unidos"}
# Voces de origen inglés que también hablan español. Las que solo hablan inglés no: leerían mal los nombres.
BILINGUES = {f"en-{n}MultilingualNeural": n[3:] for n in ("US-Evelyn", "US-Ava", "US-Emma", "US-Phoebe", "US-Amanda", "US-Cora",
                                                          "US-Lola", "GB-Ada")}
ACENTOS = {"es": "es-MX", "en": "en-US"}


class Pasajero(Rechazada):
    """Un tropiezo de la conexión o del servicio: puede que la frase siguiente ya salga."""


class MuySeguido(Pasajero):
    """Se superó el límite por minuto; en unos segundos vuelve a funcionar."""


def guardar_clave(cuenta: dict | None) -> None:
    """Sin cuenta, las olvida todas."""
    if not cuenta:
        CLAVE.unlink(missing_ok=True)
        CLAVE_FISH.unlink(missing_ok=True)
    elif cuenta.get("servicio") == "fish":
        sistema.guardar_secreto(CLAVE_FISH, cuenta["clave"])
    else:
        sistema.guardar_secreto(CLAVE, json.dumps(cuenta))


def leer_clave() -> dict:
    return json.loads(sistema.leer_secreto(CLAVE))


def respaldo(idioma: str = "es", otra: str = "") -> str:
    """La que habla cuando no puede o no debe hacerlo la de Fish Audio. `otra`: la que él escogió. Vacío si no hay cuenta de Azure."""
    if otra.startswith("pc-"):
        return otra
    with contextlib.suppress(Rechazada, OSError, ValueError, KeyError):
        if leer_clave()["servicio"] == "azure":
            return otra if otra and habla(otra, idioma) else CUBRE if idioma == "es" else RESPALDO
    return ""


def _conexion(servidor: str) -> tuple[http.client.HTTPSConnection, bool]:
    """Reutiliza la última si es reciente: abrir otra añade medio segundo a cada frase."""
    k, usada = _abiertas.pop(servidor, (None, 0.0))
    if k and time.monotonic() - usada < VIVA:
        return k, True
    return http.client.HTTPSConnection(servidor, timeout=12), False


def _pedir(url: str, cabeceras: dict, cuerpo: bytes | None = None) -> bytes:
    servidor, _, ruta = url.removeprefix("https://").partition("/")
    while True:
        k, reutilizada = _conexion(servidor)
        try:
            k.request("POST" if cuerpo else "GET", "/" + ruta, cuerpo, {"User-Agent": "Lena", **cabeceras})
            r = k.getresponse()
            datos = r.read()
            break
        except (OSError, http.client.HTTPException) as e:
            k.close()
            if not reutilizada or isinstance(e, TimeoutError):  # repetir lo que ya tardó sería esperar el doble
                raise Pasajero("No pude conectar con el servicio de voz.") from None
    if not r.will_close:
        _abiertas[servidor] = k, time.monotonic()
    if r.status == 200:
        return datos
    detalle = datos[:2000].decode("utf-8", "replace").lower()
    if "quota" in detalle or "credit" in detalle or r.status == 402 and servidor == _API_FISH:
        raise Rechazada("Se acabó el saldo de esa voz. Mientras, uso otra.")
    if r.status == 429:
        raise MuySeguido("El servicio de voz pide ir más despacio.")
    if r.status == 401:
        raise Rechazada("El servicio de voz no aceptó la clave.")
    if r.status in (402, 403):
        raise Rechazada("Tu plan del servicio de voz no permite esa voz.")
    raise (Pasajero if r.status >= 500 else Rechazada)(f"El servicio de voz respondió con un error {r.status}.")


def preparar(voz: str = "", idioma: str = "es", otra: str = "") -> None:
    """Deja las conexiones abiertas mientras Claude piensa, para que la primera frase no espere por ellas."""
    servidores = [_API_FISH] if voz.startswith(FISH) else []
    with contextlib.suppress(Rechazada, OSError, KeyError, ValueError):
        cuenta = leer_clave()
        if cuenta["servicio"] == "azure":
            _sintetizador(cuenta["region"], cuenta["clave"], _finura(respaldo(idioma, otra) if voz.startswith(FISH) else voz))[1].open(True)
        else:
            servidores.append("api.elevenlabs.io")
    for servidor in servidores:
        with contextlib.suppress(OSError, http.client.HTTPException):
            k, abierta = _conexion(servidor)
            if not abierta:
                k.connect()
            _abiertas[servidor] = k, time.monotonic()


def _azure(cuenta: dict, ruta: str) -> bytes:
    return _pedir(f"https://{cuenta['region']}.{_AZURE}/cognitiveservices/{ruta}", {"Ocp-Apim-Subscription-Key": cuenta["clave"]})


def _eleven(cuenta: dict, ruta: str, cuerpo: bytes | None = None) -> bytes:
    return _pedir("https://api.elevenlabs.io/v1/" + ruta,
                  {"xi-api-key": cuenta["clave"], "Content-Type": "application/json"}, cuerpo)


def _fish(clave: str, ruta: str, cuerpo: bytes | None = None) -> bytes:
    return _pedir(f"https://{_API_FISH}/{ruta}",
                  {"Authorization": "Bearer " + clave, "Content-Type": "application/json", "model": MODELO_FISH}, cuerpo)


def gastado() -> str:
    """Cuánto lleva gastado en Fish Audio, según su propia cuenta. Vacío si no la usa."""
    if not CLAVE_FISH.exists():
        return ""
    try:
        d = json.loads(_fish(sistema.leer_secreto(CLAVE_FISH), "wallet/self/api-credit"))
        queda, puso = max(0.0, float(d["credit"])), float(d["cumulative_top_up"])
    except (Rechazada, OSError, KeyError, TypeError, ValueError):
        return "No pude consultar tu saldo de Fish Audio. También lo ves en su página."
    dolares = lambda n: f"{n:.2f}".replace(".", ",")
    resto = f"Te quedan {dolares(queda)}, unas {round(queda * RESPUESTAS, -1):.0f} respuestas." if queda >= 0.01 else "Ya no te queda saldo."
    return f"Con Paula llevas gastados {dolares(max(0.0, puso - queda))} USD de los {dolares(puso)} que has recargado. {resto}"


def reconocer(clave: str) -> dict:
    """De qué servicio y región es la clave. Falla si ninguno la acepta."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,200}", clave):
        raise Rechazada("Eso no parece una clave. Cópiala entera, sin espacios.")
    if clave.startswith("sk_"):
        cuenta = {"servicio": "elevenlabs", "clave": clave}
        voces(cuenta)
        return cuenta
    if clave.startswith("sk-fish-"):
        datos = json.loads(_fish(clave, "apikey/self"))
        if datos.get("key_type") == "scoped" and "tts:write" not in datos.get("effective_scopes", []):
            raise Rechazada("A esa clave de Fish Audio le falta el permiso «Text to Speech». Se activa en su página.")
        return {"servicio": "fish", "clave": clave}

    def probar(region: str):
        cuenta = {"servicio": "azure", "region": region, "clave": clave}
        try:
            voces(cuenta)
            return cuenta
        except Rechazada as e:
            return e

    with ThreadPoolExecutor(len(REGIONES)) as grupo:
        resultados = list(grupo.map(probar, REGIONES))
    if cuenta := next((r for r in resultados if isinstance(r, dict)), None):
        return cuenta
    if all("conectar" in str(r) for r in resultados):
        raise resultados[0]
    raise Rechazada("Azure no aceptó la clave. Comprueba que sea de un recurso de Voz (Speech), mejor en la región East US.")


def voces(cuenta: dict) -> list[dict]:
    if cuenta["servicio"] == "azure":
        todas = json.loads(_azure(cuenta, "voices/list"))
        lista = [v for v in todas
                 if v["Locale"] in PAISES and v["Gender"] == "Female" and v.get("VoiceType") == "Neural"
                 and re.fullmatch(r"es-[A-Z]{2}-[A-Za-z]+Neural", v["ShortName"])]  # sin las HD, que no son gratis
        lista.sort(key=lambda v: list(PAISES).index(v["Locale"]))
        hay = {v["ShortName"] for v in todas}
        return [{"id": v["ShortName"], "nombre": f"{v['LocalName']} ({PAISES[v['Locale']]})"} for v in lista] + \
            [{"id": k, "nombre": f"{n} (inglés y español)"} for k, n in BILINGUES.items() if k in hay]
    salida = []
    for v in json.loads(_eleven(cuenta, "voices"))["voices"]:
        etiquetas = v.get("labels") or {}
        detalle = ", ".join(str(etiquetas[k]) for k in ("gender", "accent") if etiquetas.get(k))
        salida.append({"id": v["voice_id"], "nombre": v["name"] + (f" ({detalle})" if detalle else "")})
    return salida


def voces_fish() -> list[dict]:
    return [{"id": PAULA, "nombre": "Paula (español, gasta tu saldo de Fish Audio)"}] if CLAVE_FISH.exists() else []


def habla(voz: str, idioma: str) -> bool:
    """Todas hablan español. Inglés, las multilingües, las de ElevenLabs y las de Fish Audio."""
    return idioma == "es" or "Multilingual" in voz or not re.match(r"[a-z]{2}-[A-Z]{2}-", voz)


def con_copia(texto: str, voz: str, velocidad: float, idioma: str, crear, tono: int = 0) -> bytes:
    """Las frases cortas se guardan en el PC: repetirlas no gasta ni tarda."""
    firma = hashlib.sha256(f"{voz}|{velocidad}|{texto}{'|en' * (idioma == 'en')}{f'|{tono:+d}' * bool(tono)}".encode()).hexdigest()[:32]
    copia = GUARDADAS / f"{firma}.wav"
    if copia.exists():
        audio = copia.read_bytes()
        if not re.match(r"[a-z]{2}-[A-Z]{2}-", voz) or boca.visemas(audio):  # las viejas de Azure no los traen
            return audio
    audio = crear()
    if len(texto) <= 60:
        GUARDADAS.mkdir(exist_ok=True)
        nueva = copia.with_suffix(".tmp")
        nueva.write_bytes(audio)
        nueva.replace(copia)  # si se corta a la mitad, no queda una copia dañada
        for vieja in sorted(GUARDADAS.glob("*.wav"), key=lambda p: p.stat().st_mtime)[:-500]:
            vieja.unlink(missing_ok=True)
    return audio


def sintetizar(texto: str, voz: str, velocidad: float, idioma: str = "es", tono: int = 0, animo: str = "normal") -> bytes:
    """Un WAV con una voz de internet. `tono`, en %: más aguda o más grave de lo que es. Fish usa el ánimo en su lugar."""
    if voz.startswith(FISH):
        como = _ANIMO_FISH.get(animo, "")
        return con_copia(texto, voz + como, velocidad, idioma, lambda: _sintetizar_fish(texto, voz, velocidad, idioma, como))

    def crear() -> bytes:
        cuenta = leer_clave()
        servicio = _sintetizar_azure if cuenta["servicio"] == "azure" else _sintetizar_eleven
        return servicio(cuenta, texto, voz, velocidad, idioma, tono)
    return con_copia(texto, voz + "|48" * (_finura(voz) > MUESTRAS), velocidad, idioma, crear, tono)


def _finura(voz: str) -> int:
    """Con cuántas muestras por segundo se le pide a Azure. Las de un solo idioma dan el doble, y se les nota en los agudos; las multilingües no."""
    return 48_000 if re.fullmatch(r"[a-z]{2}-[A-Z]{2}-[A-Za-z]+Neural", voz) and "Multilingual" not in voz else MUESTRAS


def _sobra(audio, muestras: int) -> tuple[int, int]:
    import numpy as np
    suena = np.flatnonzero(np.abs(audio) > 0.01)
    if not len(suena):
        return 0, len(audio)
    return max(0, suena[0] - int(0.04 * muestras)), suena[-1] + int(0.25 * muestras)


def recortar(audio, muestras: int):
    """Quita el silencio de delante, que es espera, y parte del de detrás."""
    desde, hasta = _sobra(audio, muestras)
    return audio[desde:hasta]


def a_wav(audio, muestras: int) -> bytes:
    import numpy as np
    memoria = io.BytesIO()
    with wave.open(memoria, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(muestras)
        w.writeframes((np.clip(recortar(audio, muestras), -1, 1) * 32767).astype("<i2").tobytes())
    return memoria.getvalue()


def _wav(pcm: bytes, visemas: list = [], muestras: int = MUESTRAS) -> bytes:
    import numpy as np
    audio = np.frombuffer(pcm[:len(pcm) // 2 * 2], "<i2").astype("float32") / 32768
    if not visemas:
        return a_wav(audio, muestras)
    quitado = _sobra(audio, muestras)[0] / muestras
    return boca.con_visemas(a_wav(audio, muestras), [[round(t - quitado, 3), v] for t, v in visemas])


def _pronunciar(texto: str, voz: str, idioma: str) -> str:
    """Marca lo que no está en el idioma de origen de la voz, si sabe hablar los dos."""
    if "Multilingual" not in voz:
        return escape(idiomas.sin_marcas(texto))
    # En inglés, lo que va entre «» es de alguien que escribe en español: un evento, un recordatorio.
    trozos = re.split(r"«([^»]*)»", texto) if idioma == "en" else [texto]
    salida = ""
    for n, t in enumerate(map(idiomas.sin_marcas, trozos)):
        suyo = idiomas.detectar(t) if n % 2 else idioma
        salida += escape(t) if suyo == voz[:2] or not re.search(r"\w", t) else f"<lang xml:lang='{ACENTOS[suyo]}'>{escape(t)}</lang>"
    return salida


def _sintetizar_azure(cuenta: dict, texto: str, voz: str, velocidad: float, idioma: str, tono: int) -> bytes:
    dentro = _pronunciar(texto, voz, idioma)
    if como := f" rate='{round((velocidad - 1) * 100):+d}%'" * (velocidad != 1) + f" pitch='{tono:+d}%'" * bool(tono):
        dentro = f"<prosody{como}>{dentro}</prosody>"  # esta etiqueta también se cobra como texto
    ssml = f"<speak version='1.0' xml:lang='{voz[:5]}'><voice name='{voz}'>{dentro}</voice></speak>"
    return _wav(*_decir_azure(cuenta, ssml, _finura(voz)), _finura(voz))


@functools.lru_cache(2)
def _sintetizador(region: str, clave: str, muestras: int = MUESTRAS):
    """Quien habla con Azure y su conexión, que queda abierta de una frase a otra."""
    import azure.cognitiveservices.speech as sdk
    config = sdk.SpeechConfig(subscription=clave, region=region)
    config.set_speech_synthesis_output_format(getattr(sdk.SpeechSynthesisOutputFormat, f"Raw{muestras // 1000}Khz16BitMonoPcm"))
    sintetizador = sdk.SpeechSynthesizer(speech_config=config, audio_config=None)
    return sintetizador, sdk.Connection.from_speech_synthesizer(sintetizador)


def _decir_azure(cuenta: dict, ssml: str, muestras: int = MUESTRAS) -> tuple[bytes, list]:
    """El sonido y sus visemas: [segundo, cuál]. Va por la librería de Microsoft porque la web normal no los da."""
    visemas = []
    with _hablando:
        sintetizador, _ = _sintetizador(cuenta["region"], cuenta["clave"], muestras)
        sintetizador.viseme_received.connect(lambda e: visemas.append((e.audio_offset / 1e7, e.viseme_id)))
        try:
            r = sintetizador.speak_ssml_async(ssml).get()
        finally:
            sintetizador.viseme_received.disconnect_all()
        if not (fallo := r.cancellation_details):
            return r.audio_data, visemas
        _sintetizador.cache_clear()
    codigo, detalle = fallo.error_code.name if fallo.error_code else "", (fallo.error_details or "").lower()
    if "quota" in detalle:
        raise Rechazada("Se acabó lo gratis de este mes para la voz. Mientras, uso otra.")
    if codigo == "TooManyRequests":
        raise MuySeguido("El servicio de voz pide ir más despacio.")
    if codigo in ("AuthenticationFailure", "Forbidden"):
        raise Rechazada("El servicio de voz no aceptó la clave.")
    if codigo == "BadRequest":
        raise Rechazada("El servicio de voz no entendió la frase.")
    raise Pasajero("No pude conectar con el servicio de voz.")


def _sintetizar_fish(texto: str, voz: str, velocidad: float, idioma: str, como: str) -> bytes:
    limpio = texto.translate({ord(c): None for c in "«»[]"})  # lo que va entre corchetes lo tomaría por una indicación
    eventos = _fish(sistema.leer_secreto(CLAVE_FISH), "v1/tts/stream/with-timestamp", json.dumps({
        "text": f"{como} {limpio}".strip(), "reference_id": voz.removeprefix(FISH), "format": "pcm", "sample_rate": MUESTRAS,
        "language": idioma, "prosody": {"speed": velocidad, "volume": -8}}).encode())  # a la par de Evelyn, para que no salte
    pcm, partes = b"", {}
    for linea in eventos.splitlines():
        if linea.startswith(b"data:"):
            e = json.loads(linea[5:])
            pcm += base64.b64decode(e.get("audio_base64") or "")
            if e.get("alignment"):  # cada uno reemplaza al anterior de su parte
                partes[e["chunk_seq"]] = e["chunk_audio_offset_sec"], e["alignment"]["segments"]
    if not pcm:
        raise Rechazada("Fish Audio no devolvió la voz.")
    palabras = [(desde + s["start"], desde + s["end"], s["text"]) for _, (desde, lista) in sorted(partes.items()) for s in lista]
    return _wav(pcm, boca.de_palabras(palabras) if idioma == "es" else [])


def _sintetizar_eleven(cuenta: dict, texto: str, voz: str, velocidad: float, idioma: str, _tono: int) -> bytes:
    return _wav(_eleven(cuenta, f"text-to-speech/{voz}?output_format=pcm_{MUESTRAS}", json.dumps({
        "text": texto, "model_id": "eleven_flash_v2_5", "language_code": idioma,  # el que menos créditos gasta
        "voice_settings": {"speed": min(1.2, max(0.7, velocidad)), "stability": 0.5, "similarity_boost": 0.75}}).encode()))
