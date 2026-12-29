"""Las canciones que tiene en archivo, en su carpeta Música. Nuclear pregunta primero aquí, y solo si no está se la pide a YouTube.

El complemento de Lena para Nuclear pregunta por título, artista y duración en `/mi-musica`, y el archivo sale de ahí mismo. Los nombres vienen
de cualquier forma («01 - PRIDE.», «Kendrick Lamar - PRIDE. (Official Audio) [abc]»), así que se comparan sin lo que no cambia la canción. Un vivo,
un remix o un cover sí la cambia: ese no sirve si pidió la de siempre.
"""

import hashlib
import logging
import re
import threading
import time
from pathlib import Path

import sistema
from comun import DATOS, escribir_json, leer_json, normalizar

CARPETA = sistema.carpetas().get("Música", Path.home() / "Music")
GUARDADO = DATOS / "en_archivo.json"
SIRVEN = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".flac": "audio/flac", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".wav": "audio/wav", ".webm": "audio/webm"}
MAXIMO = 20_000    # archivos
CADA = 15          # segundos entre una mirada a la carpeta y la siguiente
CERCA = 10         # segundos que puede distar de la que pidió: un video trae a veces una entrada
MUY_CERCA = 3      # y cuando el archivo no dice de quién es

_ADORNO = re.compile(r"(?:(?:official|oficial|music|musica|lyrics?|letra|con|audio|video|videoclip|visuali[sz]er|hd|hq|4k|explicit|bonus|track|full|song)(?: |$))+|original mix|album version|copia"
                     r"|(?:\d{4} )?(?:digital(?:ly)? )?remaster(?:ed|izad[oa])?(?: \d{4})?(?: version)?")
_OTRA_VERSION = re.compile(r"\b(?:acoustic|acustic[ao]|live|en vivo|concert|concierto|unplugged|remix|karaoke|cover|instrumental|sped up|slowed|nightcore|tribute|8d|lofi)\b")
_VIDEO = re.compile(r"\[([\w-]{11})\]\s*$")
_SITIO = re.compile(r"(?i)\b[\w-]+\.(?:com|net|org|io|cc|app|mobi|nu|info|download|online)\b")
_candado = threading.Lock()
_hay: dict[str, dict] = {}  # clave: {ruta, sello, titulo, artista, album, segundos}
_mirada = -CADA
_dichas: dict[str, set[str]] = {}  # de cada archivo, las palabras de su nombre y su título: para descartar rápido
_vistas: dict[tuple, str] = {}     # lo que ya se buscó con lo que hay ahora


def _fila(texto: str) -> list[str]:
    limpio = re.sub(r"['’`´]", "", normalizar(texto or "")).replace("&", " and ").replace("_", " ")
    return ["part" if p == "pt" else p for p in re.findall(r"\w+", limpio)]


def _pelado(nombre: str) -> str:
    """«The Beatles - Topic», «KendrickLamarVEVO»: el nombre solo."""
    junto = re.sub(r"^the(?=.)", "", "".join(_fila(nombre)))
    return re.sub(r"(?:vevo|topic|official|oficial|musica|music|band|banda|tv)+$", "", junto) or junto


def _nombres(texto: str) -> list[str]:
    return [n for n in (texto, *re.split(r"(?i)\s*(?:,|;|/|&|\bfeat\b\.?|\bft\b\.?|\sx\s|\sy\s)\s*", texto or "")) if n and _pelado(n)]


def _que_es(titulo: str, quienes: list[str]) -> str:
    """Un título sin lo que no cambia la canción: ni el artista, ni los invitados, ni «Official Video»."""
    partes: list[str] = []
    suelto = re.sub(r"[(\[]([^)\]]*)[)\]]", lambda m: partes.append(m[1]) or " ", titulo or "")
    suelto = re.sub(r"(?i)\s(?:official|oficial)\s+(?:(?:music|lyrics?|hd|4k)\s+)?(?:video|audio)\s*$|\bprod(?:\.|uced)? (?:by )?.*$|\b(?:feat|ft|featuring)\b\.?.*$", " ", suelto)
    quedan = []
    for parte in [*re.split(r"\s+[-–—|·]+\s+|\s*\|\s*", suelto), *partes]:
        p = _fila(parte)
        if p and not re.match(r"prod|feat$|ft$|featuring$|with$|con$|w$", p[0]) and not _ADORNO.fullmatch(" ".join(p)):
            quedan.append(" ".join(p))
    suyas, pelados = {p for q in quienes for p in _fila(q)}, {_pelado(q) for q in quienes}
    sin = [p for p in quedan if _pelado(p) not in pelados and not all(x in suyas or x in ("and", "x", "y", "vevo") for x in p.split())]
    return " ".join(sin or quedan[:1]) or " ".join(_fila(titulo))


def _del_nombre(archivo: str) -> str:
    """El nombre del archivo, sin lo que le pegan las páginas ni el número de la pista."""
    n = _SITIO.sub(" ", _VIDEO.sub("", Path(archivo).stem).replace("_", " "))
    n = re.sub(r"(?i)[(\[]?\b\d{2,3}\s?k(?:bps)?\b[)\]]?|\((?:\d{1,2})\)\s*$|[(\[]\s*[)\]]", " ", n)
    return re.sub(r"^[\s\-–|]*(?:\d{1,3}\s*[-._)]+\s*(?=\D))?", "", n).strip(" -–|")


def _parecido(a: dict, titulo: str, quienes: list[str], segundos: float) -> float | None:
    """Cuánto dista de la que pidió, o None si es otra."""
    quienes = [n for q in quienes for n in _nombres(q)]
    pelados, pedida = {_pelado(q) for q in quienes}, _que_es(titulo, quienes)
    if not pedida or (rara := _OTRA_VERSION.findall(normalizar(a["album"]))) and not any(v in normalizar(titulo) for v in rara):
        return None
    suyo = any(_pelado(n) in pelados for n in _nombres(a["artista"]))
    for texto, conoce in ((a["titulo"], suyo), (_del_nombre(a["ruta"]), suyo)):
        que, filas = _que_es(texto, quienes), sorted((" ".join(_fila(q)) for q in quienes), key=len, reverse=True)
        junto = " ".join(_fila(texto))
        for q in filas:  # «Kendrick Lamar PRIDE.», sin guion
            if q and que != pedida and (que.startswith(q + " ") or que.endswith(" " + q)):
                que = que.removeprefix(q + " ").removesuffix(" " + q)
        partes = re.split(r"\s+[-–—|]+\s+", texto)
        conoce = conoce or len(partes) > 1 and any(_pelado(x) in pelados for x in partes) or any(q and re.search(rf"\b{re.escape(q)}\b", junto) and junto != pedida for q in filas)
        if que != pedida or not conoce and (a["artista"] or not segundos or not a["segundos"]):
            continue
        dista = abs(a["segundos"] - segundos) if segundos and a["segundos"] else 0.0
        if dista <= (CERCA if conoce else MUY_CERCA):
            return dista
    return None


def _leer(ruta: Path) -> dict:
    """Lo que dice de sí el archivo. Si está dañado, queda sin duración y no se usa."""
    import av

    try:
        with av.open(str(ruta)) as c:
            sonido = c.streams.audio[0]
            dice = {k.lower(): v for k, v in ({**sonido.metadata, **c.metadata}).items()}
            largo = c.duration / 1e6 if c.duration else float(sonido.duration * sonido.time_base) if sonido.duration else 0.0
        return {"titulo": dice.get("title", "").strip()[:200], "artista": (dice.get("artist") or dice.get("album_artist") or "").strip()[:200], "album": dice.get("album", "").strip()[:200], "segundos": round(largo, 1)}
    except Exception:  # av tiene muchos errores distintos, y un archivo malo no puede callar la música
        logging.warning("Un archivo de la carpeta Música no se pudo leer")
        return {"titulo": "", "artista": "", "album": "", "segundos": 0.0}


def mirar(ya: bool = False) -> dict[str, dict]:
    """Lo que hay en la carpeta. Solo abre los archivos nuevos o cambiados."""
    global _hay, _mirada, _dichas
    with _candado:
        if not ya and time.monotonic() - _mirada < CADA:
            return _hay
        antes = _hay or leer_json(GUARDADO, {})
        ahora = {}
        try:
            for p in CARPETA.rglob("*"):
                if p.suffix.lower() not in SIRVEN or not p.is_file():
                    continue
                e, clave = p.stat(), hashlib.sha256(str(p).encode("utf-8", "replace")).hexdigest()[:24]
                sello = f"{e.st_mtime_ns}-{e.st_size}"
                if not e.st_size or time.time() - e.st_mtime < 2:  # se está copiando
                    continue
                viejo = antes.get(clave)
                ahora[clave] = viejo if isinstance(viejo, dict) and viejo.get("sello") == sello else {"ruta": str(p), "sello": sello} | _leer(p)
                if len(ahora) >= MAXIMO:
                    break
        except OSError as e:
            logging.warning("No pude mirar la carpeta Música: %s", type(e).__name__)
        if ahora != antes:
            escribir_json(GUARDADO, ahora)
        if ahora != _hay or len(_dichas) != len(ahora):
            _dichas = {k: set(_fila(f"{a['titulo']} {Path(a['ruta']).stem}")) for k, a in ahora.items()}
            _vistas.clear()
        _hay, _mirada = ahora, time.monotonic()
        return _hay


def cual(titulo: str, quienes: list[str], segundos: float = 0, id_: str = "") -> str:
    """La clave del archivo de esa canción, o vacío si no la tiene."""
    hay, esta = mirar(), (titulo, tuple(quienes), round(segundos), id_)
    if not hay or esta in _vistas:
        return _vistas.get(esta, "")
    dichas, pedida = _dichas, set(_que_es(titulo, [n for q in quienes for n in _nombres(q)]).split())
    mejor = (float("inf"), "")
    for clave, a in hay.items():
        if not a["segundos"]:
            continue
        if id_ and (v := _VIDEO.search(Path(a["ruta"]).stem)) and v[1] == id_:
            mejor = (0, clave)
            break
        if pedida <= dichas.get(clave, set()) and (dista := _parecido(a, titulo, quienes, segundos)) is not None:
            mejor = min(mejor, (dista, clave))
    if len(_vistas) > 5000:
        _vistas.clear()
    _vistas[esta] = mejor[1]
    return mejor[1]


def buscar(titulo: str, quienes: list[str], segundos: float = 0, id_: str = "") -> dict:
    """Lo que se le contesta al complemento: la clave y cuánto dura, o nada."""
    clave = cual(titulo, quienes, segundos, id_)
    a = mirar().get(clave) if clave else None
    return {"clave": clave, "ms": round(a["segundos"] * 1000)} if a else {}


def tiene(pista: dict) -> bool:
    """Una canción como la entiende Nuclear."""
    return bool(mirar()) and bool(cual(pista["title"], [a["name"] for a in pista.get("artists", [])], (pista.get("durationMs") or 0) / 1000, pista["source"]["id"]))


def ruta(clave: str) -> Path | None:
    """El archivo de esa clave, si sigue ahí. Solo sale lo que está en la carpeta."""
    a = mirar().get(clave)
    return p if a and (p := Path(a["ruta"])).is_file() else None


def resumen(listas: list[tuple[str, list[dict]]]) -> str:
    """Cuántas tiene en archivo, y de cada lista cuáles le faltan."""
    hay = mirar(ya=True)
    malos = sum(not a["segundos"] for a in hay.values())
    dice = [f"En archivo tiene {len(hay) - malos} canciones, en {CARPETA}." + (f" Otros {malos} archivos no se pudieron leer." if malos else "")
            + " Esas suenan de ahí, sin YouTube, y las que agregue se ven solas."]
    for nombre, pistas in listas:
        faltan = [p for p in pistas if not tiene(p)]
        if len(faltan) < len(pistas):
            dice.append(f"«{nombre}»: tiene {len(pistas) - len(faltan)} de {len(pistas)}." + (" Le faltan, entre otras: " if len(faltan) > 25 else " Le faltan: " if faltan else "")
                        + "; ".join(f"«{p['title']}», de {p['artists'][0]['name']}" for p in faltan[:25]))
    return "\n".join(dice)
