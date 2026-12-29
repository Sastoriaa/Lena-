"""Lo que esa persona ha oído de verdad, según el historial que Google le entrega en Takeout: cuántas veces, y en qué mes.

De ahí salen las listas de «lo que más oigo de cada género» o «de cada época». El archivo se lee una vez y queda un resumen en su PC.
"""

import html
import json
import re
import threading
import zipfile
from collections import Counter
from datetime import date
from pathlib import Path

import catalogo
import gustos
import sistema
from comun import DATOS, Rechazada, escribir_json, leer_json, normalizar
from nuclear import pista

ARCHIVO = DATOS / "oidas.json"
MAXIMO = 1_500_000_000  # bytes, ya descomprimido
_CUAL = re.compile(r"(?:watch-history|historial de reproducciones)\.(?:json|html)$", re.I)
_CELDA = re.compile(rb'title">([^<]*)<br>.{0,200}?body-1">(.*?)</div>', re.S)
_ENLACE = re.compile(r'<a href="[^"]*?(?:v=|youtu\.be/)([\w-]{11})[^"]*">([^<]*)</a>(?:<br><a href="[^"]*">([^<]*)</a>)?')
_MESES = {m: n for n, juntos in enumerate(("ene jan", "feb", "mar", "abr apr", "may", "jun", "jul", "ago aug", "sep", "oct", "nov", "dic dec"), 1) for m in juntos.split()}
_ADORNO = re.compile(r"\s*[\(\[][^)\]]*(?:official|oficial|video|audio|lyrics?|letra|visuali[sz]er|remaster\w*|hd|4k|mv|feat\.?|ft\.?|prod\.?)[^)\]]*[\)\]]|\s+(?:ft|feat)\.? .*$", re.I)
_CANAL = re.compile(r"\s*-\s*(?:Topic|Tema)$|VEVO$")
_candado = threading.Lock()


def _abrir(p: Path, solo_mirar: bool = False) -> tuple[str, bytes]:
    """(nombre, contenido) del historial, venga en el .zip, en su carpeta o suelto."""
    if p.is_dir():
        p = next((x for x in sorted(p.rglob("*")) if _CUAL.search(x.name)), p)
    if p.is_file() and p.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(p) as z:
                if dentro := next((i for i in z.infolist() if _CUAL.search(i.filename)), None):
                    if dentro.file_size > MAXIMO:
                        raise Rechazada("Ese historial es demasiado grande.")
                    return dentro.filename, b"" if solo_mirar else z.read(dentro)
        except zipfile.BadZipFile:
            raise Rechazada("Ese .zip está dañado o no terminó de bajar.") from None
    elif p.is_file() and _CUAL.search(p.name) and p.stat().st_size <= MAXIMO:
        return p.name, b"" if solo_mirar else p.read_bytes()
    raise Rechazada("Ahí no está el historial de reproducciones de Takeout. Tiene que venir marcado «historial», dentro de YouTube y YouTube Music.")


def _en_descargas() -> Path | None:
    """El Takeout más nuevo que haya bajado, descomprimido o no."""
    aqui = sistema.carpetas().get("Descargas")
    try:
        hay = sorted((p for p in Path(aqui).iterdir() if p.name.lower().startswith("takeout") or _CUAL.search(p.name)), key=lambda p: p.stat().st_mtime, reverse=True) if aqui else []
    except OSError:
        return None
    for p in hay[:6]:
        try:
            _abrir(p, solo_mirar=True)
            return p
        except (Rechazada, OSError):
            continue
    return None


def _mes(fecha: str) -> str:
    if m := re.match(r"(20\d\d)-(\d\d)-", fecha):
        return f"{m[1]}-{m[2]}"
    año, mes = re.search(r"\b(20\d\d)\b", fecha), next((n for x in re.findall(r"[a-z]{3,}", normalizar(fecha)) if (n := _MESES.get(x[:3]))), 0)
    return f"{año[1]}-{mes:02d}" if año and mes else ""


def _vistos(nombre: str, crudo: bytes):
    """(es de YouTube Music, id, título, canal, mes) de cada reproducción."""
    if nombre.lower().endswith(".json"):
        for x in json.loads(crudo):
            if m := re.search(r"v=([\w-]{11})", x.get("titleUrl") or ""):
                titulo = re.sub(r"^(?:Has visto|Viste|Watched|Ha visto) ", "", x.get("title", ""))
                yield x.get("header") == "YouTube Music", m[1], titulo, ((x.get("subtitles") or [{}])[0]).get("name", ""), _mes(x.get("time", ""))
        return
    for celda in _CELDA.finditer(crudo):
        cuerpo = celda[2].decode("utf-8", "replace")
        if m := _ENLACE.search(cuerpo):
            yield celda[1] == b"YouTube Music", m[1], html.unescape(m[2]), html.unescape(m[3] or ""), _mes(cuerpo[m.end():].replace("<br>", " "))


def _cancion(titulo: str, canal: str) -> tuple[str, str]:
    """(título, artista). Un video suele llamarse «Artista - Canción (Official Video)»."""
    artista = _CANAL.sub("", canal).strip()
    if not canal.endswith(("- Topic", "- Tema")) and (m := re.match(r"(.{2,60}?)\s+[-–—|]\s+(.{2,})", titulo)):
        if normalizar(_ADORNO.sub("", m[2])).strip() == normalizar(artista):  # «Canción - Artista»
            return m[1].strip()[:120], artista[:80]
        artista, titulo = m[1].strip(), m[2]
    return (_ADORNO.sub("", titulo).strip() or titulo.strip())[:120], artista[:80]


def importar(p: Path) -> str:
    nombre, crudo = _abrir(p)
    temas: dict[str, dict] = {}
    for es_musica, id_, titulo, canal, mes in _vistos(nombre, crudo):
        if not (es_musica or re.search(r" - (?:Topic|Tema)$", canal)) or not mes or titulo.startswith("http"):
            continue
        titulo, artista = _cancion(titulo, canal)
        t = temas.setdefault(f"{normalizar(titulo)}|{normalizar(artista)}", {"titulo": titulo, "artista": artista, "ids": Counter(), "meses": Counter()})
        t["ids"][id_] += 1 + 1000 * canal.endswith(("Topic", "Tema"))  # la grabación del disco antes que el video
        t["meses"][mes] += 1
    if not temas:
        raise Rechazada("Ese historial no trae música: revisa que en Takeout estuviera marcado YouTube Music.")
    meses = sorted({m for t in temas.values() for m in t["meses"]})
    total = sum(t["meses"].total() for t in temas.values())
    with _candado:
        escribir_json(ARCHIVO, {"desde": meses[0], "hasta": meses[-1], "total": total,
                                "temas": [{"id": t["ids"].most_common(1)[0][0], "titulo": t["titulo"], "artista": t["artista"], "meses": t["meses"]} for t in temas.values()]})
    recientes = Counter()
    for n, t in contar(_hace_un_año(), ""):
        recientes[t["artista"]] += n
    gustos.anotar_cuenta({"fecha": str(date.today()), "artistas": dict(recientes.most_common(60)), "canciones": [f"{t['titulo']} - {t['artista']}" for _, t in contar(_hace_un_año(), "")[:30]]})
    return f"Ya sabes qué oye de verdad: {total} reproducciones de {len(temas)} canciones, de {meses[0]} a {meses[-1]}. Sigue con lo que quería hacer con eso."


def _hace_un_año() -> str:
    return f"{date.today().year - 1}-{date.today().month:02d}"


def hay() -> bool:
    return ARCHIVO.exists()


def _leer() -> dict:
    if not (d := leer_json(ARCHIVO, {})) and (p := _en_descargas()):
        importar(p)
        d = leer_json(ARCHIVO, {})
    if not d:
        raise Rechazada("Todavía no tienes su historial. Si ya bajó el de Google Takeout, búscalo en Descargas y usa importar. Si no lo ha pedido: takeout.google.com, solo «YouTube y YouTube Music» > historial.")
    return d


def _limites(desde: str, hasta: str) -> tuple[str, str]:
    """«2025», «2025-03» o «2025-03-10» sirven igual: cuenta por meses."""
    for x in (desde, hasta):
        if x and not re.fullmatch(r"20\d\d(?:-\d\d(?:-\d\d)?)?", x):
            raise Rechazada("Las fechas van como 2025 o 2025-03.")
    return desde[:7], hasta[:7] + ("-99" if len(hasta) == 4 else "")


def contar(desde: str = "", hasta: str = "", artistas: set[str] | None = None) -> list[tuple[int, dict]]:
    """De la más oída a la menos, en ese tiempo."""
    desde, hasta = _limites(desde, hasta)
    salen = [(sum(n for m, n in t["meses"].items() if m >= desde and (not hasta or m <= hasta)), t) for t in _leer()["temas"] if artistas is None or normalizar(t["artista"]) in artistas]
    return sorted((x for x in salen if x[0]), key=lambda x: -x[0])


def mezcla(cuantas: int = 40) -> list[dict]:
    """Para «pon música»: de lo que más ha oído hace poco, sin que salga siempre lo mismo."""
    import random
    hay = contar(_hace_un_año(), "")[:250]
    pesos = sorted(hay, key=lambda x: random.random() ** (1 / x[0] ** 0.5), reverse=True)
    return [_pista(t) for _, t in pesos[:cuantas]]


def _pista(t: dict) -> dict:
    return pista(t["id"], t["titulo"], [t["artista"]] if t["artista"] else [])


def _periodos(cada: str, desde: str, hasta: str) -> list[tuple[str, str, str]]:
    """(nombre, desde, hasta) de cada época con música."""
    desde, hasta = _limites(desde, hasta)
    meses, salen = sorted({m for t in _leer()["temas"] for m in t["meses"] if m >= desde and (not hasta or m <= hasta)}), {}
    for m in meses:
        a, n = m[:4], int(m[5:])
        clave = m if cada == "mes" else a if cada == "año" else f"{a}, meses {3 * ((n - 1) // 3) + 1} a {3 * ((n - 1) // 3) + 3}"
        salen.setdefault(clave, [m, m])[1] = m
    return [(k, a, b) for k, (a, b) in salen.items()]


def armar(lista: str, grupos: list[dict], cada: str, cuantas: int, desde: str, hasta: str) -> str:
    """Una lista con las más oídas de cada grupo de artistas, de cada época, o de todo."""
    if not lista.strip():
        raise Rechazada("Falta el nombre de la lista.")
    cuantas = max(1, min(cuantas if cuantas > 0 else 20, 200))
    if cada:
        partes = [(nombre, contar(a, b)) for nombre, a, b in _periodos(cada, desde, hasta)]
    elif grupos:
        partes = [(g["nombre"], contar(desde, hasta, {normalizar(a) for a in g["artistas"]})) for g in grupos]
    else:
        partes = [("todo", contar(desde, hasta))]
    puestas, pistas, dice = set(), [], []
    for nombre, temas in partes:
        suyas = [t for _, t in temas if t["id"] not in puestas][:cuantas]
        puestas |= {t["id"] for t in suyas}
        pistas += map(_pista, suyas)
        dice.append(f"{nombre}: {len(suyas)}" + (f" (la más oída, «{suyas[0]['titulo']}», {next(n for n, t in temas if t is suyas[0])} veces)" if suyas else ""))
    if not pistas:
        raise Rechazada("Con eso no salió ninguna canción. Mira primero qué artistas oye, con «artistas», y escríbelos igual.")
    quedo = catalogo.nueva_lista(lista, pistas)
    return f"{quedo} {len(pistas)} canciones. " + "; ".join(dice) + ". Dile cuántas quedaron, y si algún grupo salió corto."


def mas_escuchado(accion: str, archivo: Path | None, desde: str, hasta: str, cuantas: int, artista: str, lista: str, grupos: list[dict], cada: str) -> str:
    if accion == "importar":
        if not (archivo := archivo or _en_descargas()):
            raise Rechazada("En Descargas no hay ningún Takeout con el historial. Se pide en takeout.google.com: solo «YouTube y YouTube Music», con el historial.")
        return importar(archivo)
    if accion == "armar_lista":
        return armar(lista, grupos, cada, cuantas, desde, hasta)
    d, cuantas = _leer(), max(1, min(cuantas if cuantas > 0 else 40, 300))
    temas = contar(desde, hasta)
    if artista.strip():
        temas = [(n, t) for n, t in temas if normalizar(artista) in normalizar(t["artista"])]
    if accion == "artistas":
        veces = Counter()
        for n, t in temas:
            veces[t["artista"]] += n
        r = [f"{a} ({n})" for a, n in veces.most_common(cuantas)]
    else:
        r = [f"{t['titulo']} - {t['artista']} ({n})" for n, t in temas[:cuantas]]
    return f"Su historial va de {d['desde']} a {d['hasta']}. Entre paréntesis, cuántas veces:\n" + ("\n".join(r) or "nada en ese tiempo")
