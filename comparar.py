"""Página para oír las mismas frases con Evelyn, Fish Audio e Inworld. Va aparte de Lena y no le cambia nada.

Las claves las pega el usuario en la página; Windows las guarda cifradas y no vuelven a salir de aquí. Los audios de
prueba quedan solo en memoria.
"""

import base64
import contextlib
import http.client
import io
import json
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import wave
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

import animos
import nube
import sistema
from comun import Rechazada
from herramientas import DATOS, ZEN

PUERTO = 8766
DIRECCION = f"http://127.0.0.1:{PUERTO}/"
SIN_USO = 3600  # segundos sin que la página pida nada para cerrarse sola
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; media-src blob:; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
MODELO_FISH = "s3-pro-free"  # con una sola letra mal, Fish usa el de pago sin avisar
SERVIDORES = {"fish": "api.fish.audio", "inworld": "api.inworld.ai"}
NOMBRES = {"fish": "Fish Audio", "inworld": "Inworld"}

# Lo que dice, el ánimo con que lo diría Lena y cómo se le pide a cada servicio.
FRASES = {
    "saludo": ("Saludo", "Hey, you're back! I kept everything ready for you.", "saludo", "[happy]", "[say warmly and excitedly]"),
    "espanol": ("En español", "Listo, ya puse tu música. ¿Necesitas hacer algo más?", "alegre", "[happy]", "[say cheerfully]"),
    "diario": ("De diario", "Your class starts at two, and it looks like rain, so take an umbrella.", "normal", "", ""),
    "orgullo": ("Orgullo", "You passed? I knew it! I'm so proud of you!", "celebra", "[excited]",
                "[overwhelmed with excitement, high pitch and fast pace]"),
    "broma": ("Broma", "Okay, okay, five more minutes. But then we're studying, and I'm counting.", "picara", "[playful, teasing]",
              "[say playfully, teasing, holding back a laugh]"),
    "carino": ("Cariño", "It's been a long day, huh? Just breathe. I'm right here with you.", "tierna", "[soft, tender]",
               "[quietly with a warm and gentle tone]"),
    "mezcla": ("Los dos idiomas", "Done! I added «Parcial de pediatría» to your calendar for Monday.", "alegre", "[happy]", "[say cheerfully]"),
}

# Voces artificiales: las hizo un programa a partir de una descripción, no imitan a nadie. La única que sale de una
# persona es la japonesa, y Fish Audio la marca con los derechos resueltos.
FISH = (
    ("28d27dadce5a41a68565c7d20ff43988", "Paula", "cercana y natural; nació en español"),
    ("81953f2b736a441bba2214d463cb07a1", "Jade", "suave y soñadora, para personajes de juegos"),
    ("333bdc0a320a4cb3aa90d6ed9320e36e", "Kaia", "viva y juguetona, para personajes de juegos"),
    ("efe9b388ce8d44499b51b53123541b12", "Aventurera", "muy aguda y con mucha energía"),
    ("d2a6f1d480704101b9ddff5a610e8a33", "Heroína de anime", "actriz japonesa; puede tener acento"),
    ("e7de86b388864b8cbd50d0d70a3494e5", "Mia", "alegre y burbujeante, australiana"),
    ("606aa33cd0964bbeaddd77071e4ec8b8", "Kendall", "amable, suave y relajada"),
    ("4f14b263c4ee418b9193de6ab1123015", "Sadie", "amigable, pensada para acompañar"),
    ("933563129e564b19a115bedd57b7406a", "Sarah", "suave y cercana; la más usada"),
)
# Las de Inworld que más le van a Lena, por delante de las otras.
INWORLD = {
    "Yuki": "suave, ligera y algo melancólica; estilo anime",
    "Riley": "juguetona, para personajes de juegos",
    "Hana": "viva y alegre, para historias y juegos",
    "Valentina": "colombiana; clara, cantadita y animada",
    "Regina": "mexicana; aguda y alegre, para personajes de juegos",
    "Luciana": "latina; suave y natural, para acompañar",
    "Carmen": "latina; aguda, susurrada y dulce",
    "Antonia": "chilena; clara y conversadora",
    "Lupita": "mexicana; ligera, tierna y con energía",
    "Piper": "alegre y juguetona, para asistentes",
    "Zoe": "animada y expresiva, para acompañar",
    "Zadie": "atrevida y muy expresiva",
    "Harriet": "ligera y dulce, británica",
    "Maisie": "alegre y chispeante, británica",
    "Sienna": "susurrada y juguetona, australiana",
    "Deborah": "cálida y tranquila, para acompañar",
    "Celeste": "casi un susurro, muy suave",
    "Evelyn": "tierna y cercana; no es la de ahora, solo se llama igual",
}

_ultimo = time.monotonic()
_audios: dict[tuple, tuple[bytes, float]] = {}
_conexiones: dict[str, http.client.HTTPSConnection] = {}
_turno = {"azure": threading.Semaphore(1), "fish": threading.Semaphore(4), "inworld": threading.Semaphore(2)}  # a la vez, gratis


# ---------- Claves ----------

def _archivo(servicio: str) -> Path:
    return nube.CLAVE_FISH if servicio == "fish" else DATOS / f"prueba-{servicio}.clave"  # la de Fish es la misma de Lena


def _clave(servicio: str) -> str:
    try:
        return sistema.leer_secreto(_archivo(servicio))
    except FileNotFoundError:
        raise Rechazada(f"Primero pega tu clave de {NOMBRES[servicio]}.") from None


def _autorizar(servicio: str, clave: str) -> dict:
    return {"Authorization": ("Bearer " if servicio == "fish" else "Basic ") + clave}


# ---------- Servicios ----------

def _conectar(servicio: str) -> None:
    """Lena abre la conexión mientras piensa, así que ese rato no cuenta en lo que tarda una voz."""
    if servicio == "azure":
        nube.preparar()
    elif servicio not in _conexiones:
        k = http.client.HTTPSConnection(SERVIDORES[servicio], timeout=30)
        with contextlib.suppress(OSError):  # si no hay internet, lo dirá la petición
            k.connect()
            _conexiones[servicio] = k


def _pedir(servicio: str, ruta: str, clave: str, cuerpo: dict | None = None, cabeceras: dict = {}) -> bytes:
    """Reutiliza la conexión, como haría Lena."""
    cabeceras = {"User-Agent": "Lena", "Content-Type": "application/json", **_autorizar(servicio, clave), **cabeceras}
    datos = json.dumps(cuerpo).encode() if cuerpo else None
    while True:
        reutilizada = servicio in _conexiones
        k = _conexiones.pop(servicio, None) or http.client.HTTPSConnection(SERVIDORES[servicio], timeout=30)
        try:
            k.request("POST" if datos else "GET", ruta, datos, cabeceras)
            r = k.getresponse()
            salida = r.read()
            break
        except (OSError, http.client.HTTPException):
            k.close()
            if not reutilizada:
                raise Rechazada(f"No pude conectar con {NOMBRES[servicio]}.") from None
    if not r.will_close:
        _conexiones[servicio] = k
    if r.status == 200:
        return salida
    nombre = NOMBRES[servicio]
    if r.status == 401:
        raise Rechazada(f"{nombre} no aceptó la clave. Cópiala otra vez, entera.")
    if r.status == 402:
        raise Rechazada(f"{nombre} dice que no queda saldo gratis.")
    if r.status == 403 and r.getheader("x-fish-error-code") == "insufficient_scope":
        raise Rechazada("A tu clave de Fish Audio le falta el permiso «Text to Speech».")
    if r.status == 403:
        raise Rechazada(f"{nombre} no deja usar esa voz con tu clave.")
    if r.status == 429:
        raise Rechazada(f"{nombre} pide ir más despacio. Espera un momento y prueba otra vez.")
    raise Rechazada(f"{nombre} respondió con un error {r.status}.")


def _voces_inworld(clave: str) -> list[dict]:
    filtro = 'source="SYSTEM" AND gender="female" AND (lang_code="en" OR lang_code="es")'
    todas = json.loads(_pedir("inworld", "/voices/v1/voices?" + urllib.parse.urlencode({"filter": filtro, "pageSize": 200}), clave))
    puestos = {n: i for i, n in enumerate(INWORLD)}
    orden = sorted((v for v in todas.get("voices", []) if v.get("ageGroup") != "elderly" and v.get("languageCode") != "es-ES"),
                   key=lambda v: (puestos.get(v["voiceId"], 99), v.get("ageGroup") != "young"))
    return [{"id": v["voiceId"], "nombre": v.get("displayName") or v["voiceId"],
             "detalle": INWORLD.get(v["voiceId"]) or v.get("description", "")[:140]} for v in orden]


def _fish_habla(clave: str) -> bool:
    """Hay claves de Fish Audio que valen pero no dejan hablar: el permiso se activa en su página, sin cambiar de clave."""
    datos = json.loads(_pedir("fish", "/apikey/self", clave))
    return datos.get("key_type") != "scoped" or "tts:write" in datos.get("effective_scopes", [])


def _texto(frase: str, servicio: str) -> str:
    _, texto, _, fish, inworld = FRASES[frase]
    if servicio == "fish":
        return f"{fish} {texto}".strip().translate({ord("«"): None, ord("»"): None})
    texto = re.sub(r"«([^»]*)»", r'<lang lang="es-MX">\1</lang>', texto)
    return f"{inworld} {texto}".strip()


def _crear(servicio: str, voz: str, frase: str) -> bytes:
    idioma = "es" if frase == "espanol" else "en"
    if servicio == "azure":
        ajustes = json.loads((DATOS / "ajustes.json").read_text(encoding="utf-8"))
        _, ritmo, tono, _ = animos.ANIMOS[FRASES[frase][2]]
        return nube._sintetizar_azure(nube.leer_clave(), FRASES[frase][1], voz, round(ajustes.get("velocidad", 1) * ritmo, 2), idioma, tono)
    clave = _clave(servicio)
    if servicio == "fish":
        return _pedir("fish", "/v1/tts", clave, {"text": _texto(frase, "fish"), "reference_id": voz, "format": "wav", "sample_rate": 44_100},
                      {"model": MODELO_FISH})
    return base64.b64decode(json.loads(_pedir("inworld", "/tts/v1/voice", clave, {
        "text": _texto(frase, "inworld"), "voiceId": voz, "modelId": "inworld-tts-2", "language": nube.ACENTOS[idioma],
        "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": 24_000}}))["audioContent"])


def _muestra(voz: str) -> bytes:
    """La que Fish Audio publica de cada voz: se oye sin clave, pero dice otra cosa."""
    def bajar(url: str) -> bytes:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Lena"}), timeout=20) as r:
            return r.read(20_000_000)
    try:
        muestra = json.loads(bajar(f"https://{SERVIDORES['fish']}/model/{voz}"))["samples"][0]["audio"]
        if not muestra.startswith("https://platform.r2.fish.audio/"):
            raise ValueError(muestra)
        return bajar(muestra)
    except (OSError, ValueError, LookupError):
        raise Rechazada("No pude traer la muestra de Fish Audio.") from None


def igualar(audio: bytes) -> bytes:
    """Todas al mismo volumen: si no, la que suena más fuerte parece mejor."""
    import av
    import numpy as np
    with av.open(io.BytesIO(audio)) as archivo:
        pasar = av.AudioResampler("flt", "mono", 24_000)
        trozos = [f.to_ndarray()[0] for c in archivo.decode(audio=0) for f in pasar.resample(c)]
        trozos += [f.to_ndarray()[0] for f in pasar.resample(None)]
    onda = nube.recortar(np.concatenate(trozos), 24_000)
    voz = onda[np.abs(onda) > 0.02]
    if len(voz):
        onda = onda * min(0.12 / float(np.sqrt(np.mean(voz ** 2))), 0.97 / float(np.abs(onda).max()))
    memoria = io.BytesIO()
    with wave.open(memoria, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24_000)
        w.writeframes((onda * 32767).astype("<i2").tobytes())
    return memoria.getvalue()


# ---------- Página ----------

def pagina(_: Request) -> Response:
    return FileResponse(Path(__file__).with_name("comparar.html"), headers={"Content-Security-Policy": CSP, "Cache-Control": "no-store",
                                                                           "Referrer-Policy": "no-referrer"})


def _voz_de_lena() -> str:
    voz = json.loads((DATOS / "ajustes.json").read_text(encoding="utf-8")).get("voz", "")
    return voz if voz in nube.BILINGUES and nube.CLAVE.exists() else nube.respaldo("en")


def estado() -> dict:
    voz = _voz_de_lena()
    e = {"frases": {k: (f[0], f[1]) for k, f in FRASES.items()},
         "azure": [{"id": voz, "nombre": nube.BILINGUES[voz], "detalle": "la de Azure que usa Lena"}] if voz else [],
         "fish": [{"id": i, "nombre": n, "detalle": d} for i, n, d in FISH], "inworld": [],
         "claves": {s: _archivo(s).exists() for s in SERVIDORES}, "fish_habla": False, "aviso": ""}
    for servicio, dato, mirar in (("fish", "fish_habla", _fish_habla), ("inworld", "inworld", _voces_inworld)):
        if e["claves"][servicio]:
            try:
                with _turno[servicio]:
                    e[dato] = mirar(_clave(servicio))
            except Rechazada as fallo:
                e["aviso"] = str(fallo)
    return e


def guardar(servicio: str, clave: str) -> dict:
    """Solo la guarda si el servicio la acepta. Vacía, la olvida."""
    if servicio not in SERVIDORES:
        raise Rechazada("No conozco ese servicio.")
    if not clave:
        _archivo(servicio).unlink(missing_ok=True)
        return estado()
    if not re.fullmatch(r"[A-Za-z0-9_\-+/=.]{16,1000}", clave):
        raise Rechazada("Eso no parece una clave. Cópiala entera, sin espacios.")
    with _turno[servicio]:
        _fish_habla(clave) if servicio == "fish" else _voces_inworld(clave)
    sistema.guardar_secreto(_archivo(servicio), clave)
    return estado()


def decir(servicio: str, voz: str, frase: str) -> tuple[bytes, float]:
    """El audio y cuánto tardó en llegar entero."""
    validas = {"fish": {v[0] for v in FISH}, "azure": {_voz_de_lena()}}
    if (servicio not in _turno or frase not in (*FRASES, "muestra") or voz not in validas.get(servicio, {voz})
            or not re.fullmatch(r"[\w .\-]{1,100}", voz)):
        raise Rechazada("No conozco esa voz o esa frase.")
    if (cual := (servicio, voz, frase)) not in _audios:
        with _turno[servicio]:
            _conectar(servicio)
            antes = time.monotonic()
            audio = _muestra(voz) if frase == "muestra" and servicio == "fish" else _crear(servicio, voz, frase)
            tardo = time.monotonic() - antes
        _audios[cual] = igualar(audio), tardo
    return _audios[cual]


async def ordenes(peticion: Request) -> Response:
    # Otra página abierta en el navegador no puede mandar esta cabecera, así que no puede gastar la cuota ni tocar las claves.
    if peticion.headers.get("x-lena") != "1" or peticion.headers.get("origin", DIRECCION[:-1]) != DIRECCION[:-1]:
        return JSONResponse({"error": "No permitido."}, 403)
    global _ultimo
    _ultimo = time.monotonic()
    try:
        m = await peticion.json()
        campo = lambda c: str(m.get(c, ""))
        match peticion.path_params["orden"]:
            case "estado":
                return JSONResponse(await run_in_threadpool(estado))
            case "clave":
                return JSONResponse(await run_in_threadpool(guardar, campo("servicio"), campo("clave").strip()))
            case "decir":
                audio, tardo = await run_in_threadpool(decir, campo("servicio"), campo("voz"), campo("frase"))
                return Response(audio, media_type="audio/wav", headers={"X-Tardo": f"{tardo:.2f}"})
        return JSONResponse({"error": "No existe."}, 404)
    except Rechazada as e:
        return JSONResponse({"error": str(e)}, 400)
    except Exception as e:  # el tipo basta para saber qué pasó, y así nunca sale una clave
        return JSONResponse({"error": f"Algo falló ({type(e).__name__})."}, 500)


app = Starlette(routes=[Route("/", pagina), Route("/{orden}", ordenes, methods=["POST"])],
                middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])])


def _abrir() -> None:
    subprocess.Popen([*ZEN, DIRECCION]) if ZEN else sistema.abrir(DIRECCION)


def main(abrir: bool = True) -> None:
    try:
        urllib.request.urlopen(DIRECCION, timeout=2).close()
        return _abrir() if abrir else None  # ya estaba en marcha
    except OSError:
        pass
    servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PUERTO, log_level="warning", log_config=None))

    def vigilar() -> None:
        while not servidor.started:
            time.sleep(0.05)
        if abrir:
            _abrir()
        while time.monotonic() - _ultimo < SIN_USO:
            time.sleep(30)
        servidor.should_exit = True
    threading.Thread(target=vigilar, daemon=True).start()
    servidor.run()


if __name__ == "__main__":
    import sys
    main("--sin-abrir" not in sys.argv)
