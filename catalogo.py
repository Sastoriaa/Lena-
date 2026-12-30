"""YouTube Music por dentro: buscar, descubrir y, si entró a su cuenta, sus me gusta y sus listas.

Usa ytmusicapi, que no es de Google: hace los mismos pedidos que la página. Sin cuenta se puede casi todo; lo de su cuenta se le
pide a la página donde ya entró, la del tocadiscos.
"""

import json
import logging
import random
import re
import threading
import time
from collections import Counter
from datetime import date
from difflib import SequenceMatcher
from functools import lru_cache

import gustos
from comun import DATOS, Rechazada, escribir_json, leer_json, normalizar
from nuclear import pista
from reproductor import MUSICA
from tocadiscos import TOCADISCOS

PAIS = "CO"
MEZCLA = "RDTMAK5uy_kset8DisdE7LSD4TNjEVvrKRTmG7a56sY"  # «Mi supermezcla»: el mismo nombre para todos, y a cada quien le suena la suya
ME_GUSTA = "LM"
LISTAS = DATOS / "mis_listas.json"  # una copia de sus me gusta y sus listas: así suenan de una, y son suyas aunque un día no tenga la cuenta
COPIAR_CADA = 3  # días
TIPOS = ["cancion", "artista", "album", "lista", "ambiente", "mi_mezcla", "mis_me_gusta"]
SIN_CUENTA = "De eso no hay nada en su PC. Sus listas y me gusta están en su reproductor, y lo que más oye, en mas_escuchado: no hace falta ninguna cuenta."


# ---------- La cuenta ----------

@lru_cache(maxsize=2)
def _abierto(idioma: str = "en"):
    """Sin cuenta. En español la búsqueda de canciones y listas llega vacía, así que se busca en inglés: los nombres son los mismos."""
    from ytmusicapi import YTMusic

    return YTMusic(language=idioma, location=PAIS)


@lru_cache(maxsize=1)
def _en_su_pagina():
    from ytmusicapi import YTMusic

    class EnSuPagina(YTMusic):
        """Hace los pedidos desde la página que Lena tiene abierta con su cuenta, así que la sesión no se vence ni sale de ahí."""

        def _check_auth(self) -> None:
            pass

        def _send_request(self, endpoint: str, body: dict, additionalParams: str = "") -> dict:
            return TOCADISCOS.pedir(endpoint + "?" * bool(additionalParams) + additionalParams.lstrip("&"), body)

    return EnSuPagina(language="en", location=PAIS)


def _con_cuenta():
    if not conectada():
        raise Rechazada(SIN_CUENTA)
    return MUSICA.biblioteca() if MUSICA.con_cuenta() else _en_su_pagina()


def conectada() -> bool:
    return MUSICA.con_cuenta() or TOCADISCOS.con_cuenta()


def _pedir(funcion, *a, **k):
    """Con los errores de la librería dichos en palabras. Nunca los registra enteros: podrían traer parte de la sesión."""
    import requests
    from ytmusicapi.exceptions import YTMusicError, YTMusicServerError

    try:
        return funcion(*a, **k)
    except requests.RequestException as e:
        logging.warning("YouTube Music: %s", type(e).__name__)
        raise Rechazada("El catálogo de canciones no contestó: puede ser el internet.")
    except YTMusicServerError as e:
        logging.warning("YouTube Music respondió con un error en %s", getattr(funcion, "__name__", "?"))
        raise Rechazada("El catálogo de canciones no lo permitió.")
    except (YTMusicError, KeyError, IndexError, TypeError, ValueError) as e:
        logging.warning("YouTube Music cambió algo: %s en %s", type(e).__name__, getattr(funcion, "__name__", "?"))
        raise Rechazada("El catálogo de canciones contestó algo que no entiendo. Puede que haya cambiado por dentro.")


def aprender_de_la_cuenta() -> None:
    """Sus me gusta y lo último que oyó, para conocer sus gustos desde el primer día."""
    y = _con_cuenta()
    gusta = _pedir(y.get_liked_songs, 300)["tracks"]
    oidas = _pedir(y.get_history)
    veces = Counter(a["name"] for c in [*gusta, *oidas] for a in c.get("artists") or [] if a.get("name"))
    gustos.anotar_cuenta({"fecha": str(date.today()), "artistas": dict(veces.most_common(60)), "canciones": [_nombre(c) for c in gusta[:30]]})


def _hace(fecha: str) -> float:
    """Días."""
    return (date.today() - date.fromisoformat(fecha)).days if fecha else float("inf")


def al_dia() -> None:
    """Sus gustos una vez por semana y sus listas cada tres días, si entró a su cuenta."""
    (DATOS / "musica.clave").unlink(missing_ok=True)  # los encabezados que antes había que pegar: vencían, y ya no hacen falta
    toca = [f for f, vence in ((aprender_de_la_cuenta, not (DATOS / "oidas.json").exists() and _hace(gustos.de_la_cuenta().get("fecha", "")) >= 7), (copiar_listas, _hace(_copia()["fecha"]) >= COPIAR_CADA)) if vence]
    if conectada() and toca:
        cerrado, puesta = TOCADISCOS.canal is None, TOCADISCOS.ultima
        for f in toca:
            try:
                f()
            except Rechazada as e:
                logging.warning("Al traer lo de su cuenta de YouTube Music (%s): %s", f.__name__, e)
        logging.info("Traje lo de su cuenta de YouTube Music: %d artistas, %d listas", len(gustos.de_la_cuenta().get("artistas", {})), len(_copia()["listas"]))
        if cerrado and TOCADISCOS.ultima == puesta:  # se abrió solo para esto, y ocupa memoria
            TOCADISCOS.descansar(0)


# ---------- La copia de sus listas ----------

_candado = threading.Lock()
_duran: dict[str, int] = {}  # cuántos segundos duran las que se han buscado


def _copia() -> dict:
    """{"fecha", "listas": [{"nombre", "id", "temas", "pasados"}]}. Sin `id`, la lista es solo de Lena. `pasados`: los que ya están en su reproductor."""
    return leer_json(LISTAS, {"fecha": "", "listas": []})


def con_pistas() -> list[tuple[str, list[dict]]]:
    """Sus listas y sus me gusta, con las canciones como las entiende Nuclear."""
    return [(x["nombre"], [pista(id_, titulo, quienes, dura) for id_, titulo, quienes, dura, *_ in x["temas"]]) for x in _copia()["listas"] if x["temas"]]


def _resumida(p: dict) -> list:
    return [p["source"]["id"], p["title"], [a["name"] for a in p["artists"]], round(p.get("durationMs", 0) / 1000), p["artwork"]["items"][0]["url"]]


def segundos(c: dict) -> int:
    dura = c.get("duration_seconds") or 0
    if not dura and re.fullmatch(r"(\d+:)?\d+:\d+", largo := str(c.get("length") or c.get("duration") or "")):
        for n in largo.split(":"):
            dura = dura * 60 + int(n)
    return dura


def completar(temas: list[dict]) -> list[dict]:
    """Con cuánto dura cada una, si ya se sabe: así, cuando YouTube no la da, se reconoce la misma grabación en otro lado. No pregunta nada afuera."""
    if all(t.get("durationMs") for t in temas):
        return temas
    import canciones  # él carga este módulo
    duran = canciones.duraciones() | {t[0]: t[3] for x in _copia()["listas"] for t in x["temas"] if t[3]} | _duran
    return [t if t.get("durationMs") or not (s := duran.get(t["source"]["id"])) else t | {"durationMs": s * 1000} for t in temas]


def como_pista(c: dict) -> dict:
    """De como la cuenta YouTube Music a como la entiende Nuclear."""
    fotos = c.get("thumbnails") or c.get("thumbnail") or []
    foto = next((f["url"] for f in reversed(fotos) if f.get("url") and f.get("width") == f.get("height")), "") if isinstance(fotos, list) else ""
    return pista(c["videoId"], c["title"], [a["name"] for a in c.get("artists") or [] if a.get("name")], segundos(c), foto)


def _pistas(temas: list[dict]) -> list[dict]:
    return [como_pista(c) for c in temas if c.get("videoId") and c.get("title") and c.get("isAvailable") is not False]


def copiar_listas() -> None:
    y = _con_cuenta()
    traidas = [("Me gusta", ME_GUSTA, _pistas(_pedir(y.get_liked_songs, 500)["tracks"]))]
    for x in _mis_listas()[:50]:
        if x.get("playlistId") in (None, ME_GUSTA, "SE"):  # «SE» son episodios
            continue
        try:
            traidas.append((x["title"][:80], x["playlistId"], _pistas(_pedir(y.get_playlist, x["playlistId"], 500)["tracks"])))
        except Rechazada:
            continue  # una que no se deja no daña las demás
        time.sleep(0.3)
    with _candado:
        d = _copia()
        antes = {x["id"]: x for x in d["listas"] if x["id"]}
        nuevas = []
        for n, i, t in traidas:
            era = antes.get(i, {})
            suyas, quitadas, hay = era.get("puestas", []), set(era.get("quitadas", [])), {p["source"]["id"] for p in t}
            nuevas.append({"nombre": n, "id": i, "temas": [x for x in map(_resumida, t) if x[0] not in quitadas] + [x for x in era.get("temas", []) if x[0] in suyas and x[0] not in hay],
                           "pasados": era.get("pasados", []), "puestas": suyas, "quitadas": sorted(quitadas)})  # lo que cambió con Lena no está en la cuenta
        escribir_json(LISTAS, {"fecha": str(date.today()), "listas": nuevas + [x for x in d["listas"] if not x["id"] and not {t[0] for t in x["temas"]} <= {t[0] for n in nuevas if n["nombre"] == x["nombre"] for t in n["temas"]}]})
    pasar_listas()


def pasar_listas() -> None:
    """Deja en su reproductor lo que haya cambiado en ellas, si está abierto."""
    if not MUSICA.guarda_listas():
        return
    try:
        for x in _copia()["listas"]:
            ids = [t[0] for t in x["temas"]]
            if ids and ids != x["pasados"]:
                MUSICA.copiar_lista(x["nombre"], [pista(*t) for t in x["temas"]], x["pasados"])
                with _candado:
                    d = _copia()
                    for otra in d["listas"]:
                        if (otra["id"], otra["nombre"]) == (x["id"], x["nombre"]):
                            otra["pasados"] = ids
                    escribir_json(LISTAS, d)
    except Rechazada as e:
        logging.warning("Al pasar sus listas a %s: %s", MUSICA.nombre, e)


def olvidar_listas() -> None:
    """Al salir de su cuenta. Las que son solo de Lena se quedan."""
    with _candado:
        escribir_json(LISTAS, {"fecha": "", "listas": [x for x in _copia()["listas"] if not x["id"]]})


def copiada(nombre: str, id_: str = "") -> dict | None:
    con_temas = [x for x in _copia()["listas"] if x["temas"]]
    if id_:
        return next((x for x in con_temas if x["id"] == id_), None)
    parecido = lambda x: SequenceMatcher(None, normalizar(nombre), normalizar(x["nombre"])).ratio()
    return max((x for x in con_temas if parecido(x) >= 0.75), key=parecido, default=None)


def cambiar_copia(id_: str, nombre: str, pistas: list[dict], quitar: bool = False, antes: bool = False) -> None:
    """Lo que Lena agregó o quitó, para no esperar a la próxima copia. `antes`: van de primeras, como en los me gusta."""
    with _candado:
        d, ids = _copia(), {p["source"]["id"] for p in pistas}
        x = next((x for x in d["listas"] if (x["id"] == id_ if id_ else not x["id"] and x["nombre"] == nombre)), None)
        if not x:
            if quitar:
                return
            d["listas"].append(x := {"nombre": nombre, "id": id_, "temas": [], "pasados": []})
        quedan, nuevas = [t for t in x["temas"] if t[0] not in ids], [] if quitar else list(map(_resumida, pistas))
        x["temas"] = nuevas + quedan if antes else quedan + nuevas
        if id_:
            puestas, quitadas = set(x.get("puestas", [])), set(x.get("quitadas", []))
            x["puestas"], x["quitadas"] = (sorted(puestas - ids), sorted(quitadas | ids)) if quitar else (sorted(puestas | ids), sorted(quitadas - ids))
        escribir_json(LISTAS, d)
    threading.Thread(target=pasar_listas, daemon=True).start()


# ---------- Buscar ----------

def _nombre(c: dict) -> str:
    quienes = ", ".join(a["name"] for a in c.get("artists") or [] if a.get("name"))
    return f"{str(c.get('title', ''))[:80]}, de {quienes[:80]}" if quienes else str(c.get("title", ""))[:80]


def _mejor(que: str, hallados: list[dict], campo: str = "title") -> dict | None:
    """El que más se parece a lo pedido; si ninguno, el primero, que es el que YouTube Music cree mejor."""
    pedido = normalizar(que)
    parecido = [SequenceMatcher(None, pedido, normalizar(str(h.get(campo) or ""))).ratio() for h in hallados]
    return hallados[parecido.index(max(parecido))] if hallados and max(parecido) >= 0.8 else next(iter(hallados), None)


def _buscar(que: str, tipo: str, cuantos: int = 10) -> list[dict]:
    halladas = _pedir(_abierto().search, que, filter=tipo, limit=cuantos)[:cuantos]
    _duran.update({c["videoId"]: s for c in halladas if c.get("videoId") and (s := segundos(c))})
    return halladas


_SIN_PESO = {"de", "del", "la", "el", "los", "las", "un", "una", "y", "en", "con", "the", "of", "a", "and", "feat", "ft"}


def palabras(texto: str) -> list[str]:
    todas = re.findall(r"\w+", normalizar(texto))
    return [p for p in todas if p not in _SIN_PESO] or todas


def coincide(que: str, c: dict) -> float:
    """Qué parte de lo pedido está en el título y los artistas de una canción. Con un nombre mal oído se encuentra algo, pero otra cosa."""
    pedidas, halladas = palabras(que), re.findall(r"\w+", normalizar(_nombre(c)))
    if sum(map(len, pedidas)) < 3:
        return 0.0
    return sum(max((r for q in halladas if (r := SequenceMatcher(None, p, q).ratio()) >= 0.8), default=0.0) for p in pedidas) / len(pedidas)


_OTRA_VERSION = re.compile(r"\b(?:acoustic|acustic[ao]|live|en vivo|remix|karaoke|cover|instrumental|sped up|slowed|nightcore|tribute|made popular|made famous|originally|in the style of|8d|lofi)\b")


def _parecido(que: str, c: dict) -> float:
    pedidas, titulo = palabras(que), palabras(re.sub(r"\s*[(\[].*?[)\]]", "", str(c.get("title") or "")))
    ajena = set(_OTRA_VERSION.findall(normalizar(_nombre(c)))) - set(_OTRA_VERSION.findall(normalizar(que)))
    return coincide(que, c) + 0.2 * sum(p in pedidas for p in titulo) / max(1, len(titulo)) - (0.3 if ajena else 0)


def _la_que_pidio(que: str, tipo: str) -> dict | None:
    """Con «disco de fulano» la búsqueda, que va en inglés, a veces trae cualquier cosa: ahí se repite sin el «de»."""
    nota = lambda c: _parecido(que, c)
    mejor = max(_buscar(que, tipo), key=nota, default=None)
    if (not mejor or coincide(que, mejor) < 0.75) and (corta := " ".join(palabras(que))) != normalizar(que):
        mejor = max([*filter(None, [mejor]), *_buscar(corta, tipo)], key=nota, default=None)
    return mejor


def cancion(que: str) -> dict:
    """La que más se parece a lo pedido. Entre las que se parecen igual, la que no trae de más («PRIDE», no «Pride and Joy») ni es otra versión que
    no pidió, y la primera."""
    if not (hallada := _la_que_pidio(que, "songs")):
        raise Rechazada("Esa canción no está en el catálogo.")
    return hallada


def _artista(nombre: str) -> dict:
    hallado = _mejor(nombre, _buscar(nombre, "artists", 5), "artist")
    if not hallado:
        raise Rechazada("Ese artista no está en el catálogo.")
    return _pedir(_abierto().get_artist, hallado["browseId"])


def nombre_de_artista(que: str) -> str:
    return str((_mejor(que, _buscar(que, "artists", 5), "artist") or {}).get("artist") or "")


def canciones_de(nombre: str) -> tuple[str, list[dict]]:
    """(el artista, sus canciones más oídas: unas cien)."""
    a = _artista(nombre)
    suyas = a.get("songs", {})
    temas = _pedir(_abierto().get_playlist, suyas["browseId"], 100)["tracks"] if suyas.get("browseId") else suyas.get("results", [])
    return a["name"], [t for t in {t["videoId"]: t for t in temas if t.get("videoId") and t.get("title")}.values()]


def _mis_listas() -> list[dict]:
    return _pedir(_con_cuenta().get_library_playlists, 100)


def _mi_lista(nombre: str) -> dict | None:
    return next((x for x in _mis_listas() if SequenceMatcher(None, normalizar(nombre), normalizar(x["title"])).ratio() >= 0.75), None)


def _ambiente(que: str) -> str | None:
    """Los de la portada: Calma, Concentración, Ejercicio, Vallenato…"""
    pedido, grupos = normalizar(que), _pedir(_abierto("es").get_mood_categories)
    for c in (c for grupo in grupos.values() for c in grupo):
        nombre = normalizar(c["title"])
        if nombre == pedido or SequenceMatcher(None, nombre, pedido).ratio() >= 0.85:
            listas = [x["playlistId"] for x in _pedir(_abierto("es").get_mood_playlists, c["params"])[:8] if x.get("playlistId")]
            return random.choice(listas) if listas else None
    return None


def parecidas(p: dict) -> list[dict]:
    """Lo que YouTube Music pondría después de esa canción. Si la agregó él en el reproductor, primero hay que encontrarla."""
    de = p.get("source", {})
    id_ = de["id"] if de.get("provider") == "youtube" else cancion(f"{p['title']} {p['artists'][0]['name']}")["videoId"]
    return [x for x in _pistas(_pedir(_abierto().get_watch_playlist, videoId=id_, radio=True, limit=40)["tracks"]) if x["source"]["id"] != id_]


def _de_la_copia(x: dict, que: str) -> tuple[str, str, str, list[dict]]:
    temas = [pista(*t) for t in random.sample(x["temas"], len(x["temas"]))]
    return f"https://music.youtube.com/watch?v={temas[0]['source']['id']}" + (f"&list={x['id']}" if x["id"] else ""), temas[0]["title"], que, temas


def _armada_alla(que: str) -> tuple[str, list[dict]] | None:
    """(nombre, canciones revueltas) de una lista que hizo él mismo en el reproductor."""
    if not MUSICA.sirve():
        return None
    MUSICA.abrir()  # ahí va a sonar de todos modos
    listas, parecido = _en_el_reproductor(), lambda n: SequenceMatcher(None, normalizar(que), normalizar(n)).ratio()
    if not (cual := max((n for n in listas if parecido(n) >= 0.75), key=parecido, default="")):
        return None
    temas = [i["track"] for i in (MUSICA.pedir("Playlists.getPlaylist", 30, id=listas[cual]) or {}).get("items", [])]
    return (cual, random.sample(temas, len(temas))) if temas else None


def lo_que_pide(busqueda: str, tipo: str) -> tuple[str, str, str, list[dict]]:
    """(dirección, título de la primera canción, qué es, las canciones en el orden en que van a sonar)."""
    if tipo == "mis_me_gusta" and (x := copiada("", ME_GUSTA)):
        return _de_la_copia(x, "las canciones que le gustan")
    if tipo == "lista" and (x := copiada(busqueda)):
        return _de_la_copia(x, f"la lista «{x['nombre']}»")
    if tipo == "lista" and (x := _armada_alla(busqueda)):
        return "", x[1][0]["title"], f"la lista «{x[0]}»", x[1]
    if tipo == "mi_mezcla":
        import oidas  # él carga este módulo
        if oidas.hay() and (temas := oidas.mezcla()):
            return f"https://music.youtube.com/watch?v={temas[0]['source']['id']}", temas[0]["title"], "una mezcla de lo que más oye", temas
    y, revuelta = _abierto(), False
    if tipo == "artista":
        a = _artista(busqueda)
        lista, que, revuelta = a.get("shuffleId") or a.get("radioId"), f"canciones de {a['name']}", True
    elif tipo == "album":
        a = _la_que_pidio(busqueda, "albums")
        lista, que = a and a.get("playlistId"), a and f"el álbum {_nombre(a)}"
    elif tipo in ("mi_mezcla", "mis_me_gusta"):
        y, revuelta = _con_cuenta(), tipo == "mis_me_gusta"
        lista, que = (MEZCLA, "su mezcla") if tipo == "mi_mezcla" else (ME_GUSTA, "las canciones que le gustan")
    else:
        lista = _ambiente(busqueda) if tipo == "ambiente" else None
        que, revuelta = f"música de {busqueda}", True
        if not lista:
            mia = _mi_lista(busqueda) if tipo == "lista" and conectada() else None
            x = mia or _mejor(busqueda, [*_buscar(busqueda, "featured_playlists", 5), *_buscar(busqueda, "community_playlists", 5)])
            lista, que = x and (x.get("playlistId") or x["browseId"].removeprefix("VL")), x and f"la lista «{x['title'][:80]}»"
            y, revuelta = (_con_cuenta() if mia else y), bool(mia)
    if not lista:
        raise Rechazada("Eso no está en el catálogo.")
    temas = [t for t in _pedir(y.get_watch_playlist, playlistId=lista, limit=100)["tracks"] if t.get("videoId")]
    if not temas:
        raise Rechazada("Esa lista está vacía o no se puede reproducir.")
    if revuelta:
        random.shuffle(temas)
    return f"https://music.youtube.com/watch?v={temas[0]['videoId']}&list={lista}", temas[0]["title"], que, _pistas(temas)


# ---------- Descubrir ----------

def _lanzamientos(a: dict, desde: int) -> list[str]:
    return [f"{x['title']} ({x['year']}, {'álbum' if clase == 'albums' else 'sencillo o EP'})" for clase in ("albums", "singles")
            for x in a.get(clase, {}).get("results", []) if str(x.get("year") or "").isdigit() and int(x["year"]) >= desde]


def salidos(nombre: str, id_: str = "") -> tuple[str, list[dict]]:
    """Los discos y sencillos que muestra la página de un artista. Con su `id_`, una consulta menos."""
    a = _pedir(_abierto().get_artist, id_) if id_ else _artista(nombre)
    return id_ or a["channelId"], [{"titulo": str(x["title"])[:80], "año": int(x["year"]), "es": "un álbum" if clase == "albums" else "un sencillo"}
                                   for clase in ("albums", "singles") for x in a.get(clase, {}).get("results", []) if str(x.get("year") or "").isdigit()]


def explorar(que: str, sobre: str) -> str:
    y = _abierto()
    if que == "artista":
        a = _artista(sobre)
        r = {"artista": a["name"], "populares": [c["title"] for c in a.get("songs", {}).get("results", [])[:5]],
             "lanzamientos": _lanzamientos(a, 0)[:10], "parecidos": [x["title"].strip() for x in a.get("related", {}).get("results", [])[:8]]}
    elif que == "parecidas":
        base = cancion(sobre)
        temas = _pedir(y.get_watch_playlist, videoId=base["videoId"], radio=True, limit=20)["tracks"]
        r = {"a": _nombre(base), "parecidas": [_nombre(c) for c in temas if c.get("videoId") != base["videoId"]][:15]}
    elif que == "exitos":
        listas = _pedir(y.get_charts, PAIS)["videos"]
        temas = _pedir(y.get_watch_playlist, playlistId=listas[0]["playlistId"], limit=20)["tracks"] if listas else []
        r = {"suena_en_colombia": [_nombre(c) for c in temas[:15]]}
    else:  # novedades
        quienes = [sobre] if sobre else gustos.favoritos(8)[0]
        if not quienes:
            raise Rechazada("Todavía no sé qué artistas le gustan. Que te diga uno.")
        r = {"desde": date.today().year, "novedades": {}}
        for q in quienes:
            try:
                a = _artista(q)
            except Rechazada:
                continue
            if nuevos := _lanzamientos(a, date.today().year)[:5]:
                r["novedades"][a["name"]] = nuevos
    return json.dumps(r, ensure_ascii=False)


# ---------- Su biblioteca ----------

def _en_el_reproductor() -> dict[str, str]:
    """Las que tiene en el reproductor, también las que armó allá sin Lena: nombre e identificador."""
    try:
        return {x["name"]: x["id"] for x in MUSICA.pedir("Playlists.getIndex") or []} if MUSICA.abierto() else {}
    except Rechazada:
        return {}


def biblioteca(que: str) -> str:
    """Sale de lo que está en su PC; de la cuenta, solo si no hay nada y entró a ella."""
    if que == "listas":
        cuantas = {x["nombre"]: len(x["temas"]) for x in _copia()["listas"] if x["temas"]}
        r = [f"{n} ({c} canciones)" for n, c in cuantas.items()] + [n for n in _en_el_reproductor() if n not in cuantas]
        return json.dumps(r, ensure_ascii=False) if r else "Todavía no tiene listas. Se las puedes crear con guardar_musica."
    if que == "me_gusta" and (x := copiada("", ME_GUSTA)):
        return json.dumps([f"{t[1]} - {', '.join(t[2])}" for t in x["temas"][:60]], ensure_ascii=False)
    if not conectada():
        return "De eso no hay nada en su PC. Lo que ha oído está en mas_escuchado, y lo aprendido de sus gustos en gustos."
    y = _con_cuenta()
    return json.dumps([_nombre(c) for c in (_pedir(y.get_history) if que == "historial" else _pedir(y.get_liked_songs, 50)["tracks"])[:40]], ensure_ascii=False)


def nueva_lista(nombre: str, pistas: list[dict]) -> str:
    """En su reproductor y en su PC. No necesita ninguna cuenta."""
    nombre = " ".join(nombre.split())[:80]
    if any(normalizar(nombre) == normalizar(n) for n in [*(x["nombre"] for x in _copia()["listas"] if x["temas"]), *_en_el_reproductor()]):
        raise Rechazada(f"Ya tiene una lista que se llama «{nombre}». Agrégalas a esa, o usa otro nombre.")
    cambiar_copia("", nombre, pistas)
    return f"Creaste la lista «{nombre}» en su reproductor, y ya la puede poner por su nombre."


def guardar(accion: str, canciones: list[str], lista: str, exacta: dict | None = None) -> str:
    """Todo queda en su PC y en su reproductor. Con `exacta`, esa grabación, que es la que suena, y no otra que se llame igual."""
    temas = [{"videoId": exacta["source"]["id"], **exacta}] if exacta else [cancion(c) for c in dict.fromkeys(canciones)][:50]
    if not temas:
        raise Rechazada("Falta decir qué canción.")
    cuales, pistas = "; ".join(_nombre(t) for t in temas), [exacta] if exacta else _pistas(temas)
    if accion in ("agregar_a_lista", "quitar_de_lista", "crear_lista"):
        if not lista.strip():
            raise Rechazada("Falta el nombre de la lista.")
        if accion == "crear_lista":
            return f"{nueva_lista(lista, pistas)} Tiene: {cuales}."
        quitar = accion == "quitar_de_lista"
        if x := copiada(lista):
            cambiar_copia(x["id"], x["nombre"], pistas, quitar=quitar)
            return f"{'Quitaste de' if quitar else 'Agregaste a'} «{x['nombre']}»: {cuales}."
        suya = next((n for n in _en_el_reproductor() if SequenceMatcher(None, normalizar(lista), normalizar(n)).ratio() >= 0.75), None)
        if not suya or quitar:
            raise Rechazada(f"No encontré esa lista. Tiene: {biblioteca('listas')[:600]}")
        MUSICA.copiar_lista(suya, pistas)
        return f"Agregaste a «{suya}»: {cuales}."
    cambiar_copia(ME_GUSTA, "Me gusta", pistas, quitar=accion != "me_gusta", antes=True)
    return f"Hecho, {accion.replace('_', ' ')}: {cuales}."


MUSICA.parecidas, MUSICA.completar, MUSICA.al_abrir = parecidas, completar, pasar_listas
