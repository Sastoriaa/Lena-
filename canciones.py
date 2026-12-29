"""Qué canción pidió, cuando el título no se entiende bien.

«Pon PRIDE de Kendrick Lamar» puede llegar escrito «Pompey de Kendrí Lamá», y con eso YouTube Music no encuentra nada. Pero si ya
se sabe qué canciones tienen sus artistas, basta con mirar a cuál de todas se parece más lo que sonó. Esa lista se guarda aquí.
"""

import logging
import math
import re
import threading
import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import NamedTuple

import catalogo
import gustos
import pronuncia
import quiso
from comun import DATOS, Rechazada, escribir_json, leer_json, normalizar

ARCHIVO = DATOS / "discoteca.json"
ARTISTAS = 60         # de cuántos se guardan sus canciones; se van los que se trajeron hace más
VIGENCIA = 30         # días, y se vuelven a traer
CADA = 2              # segundos entre un artista y otro, para no pedirle todo de golpe a YouTube Music
_candado = threading.Lock()
_recientes: dict[str, "Cancion"] = {}  # las que acaba de escoger, para no buscarlas otra vez al ponerlas
_aparte = ThreadPoolExecutor(2, "canciones")


class Cancion(NamedTuple):
    titulo: str
    artista: str
    id: str


# ---------- Las canciones de sus artistas ----------

def _leer() -> dict:
    """{artista: {"fecha": cuándo se trajeron, "canciones": [[título, id], de la más oída a la menos]}}. Las que se trajeron desde el 2026-12-29 llevan también cuántos segundos duran."""
    return leer_json(ARCHIVO, {"artistas": {}})["artistas"]


def _anotar(nombre: str, temas: list[dict]) -> None:
    with _candado:
        todos, hoy = _leer(), str(date.today())
        todos[nombre] = {"fecha": hoy, "canciones": [[t["title"], t["videoId"], catalogo.segundos(t)] for t in temas] or todos.get(nombre, {}).get("canciones", [])}
        escribir_json(ARCHIVO, {"artistas": dict(sorted(todos.items(), key=lambda x: x[1]["fecha"])[-ARTISTAS:])})


def conocidas() -> list[Cancion]:
    return [Cancion(t, a, i) for a, d in _leer().items() for t, i, *_ in d["canciones"]]


def duraciones() -> dict[str, int]:
    return {i: s[0] for d in _leer().values() for _, i, *s in d["canciones"] if s and s[0]}


def al_dia() -> None:
    """Trae las de los artistas que más oye, las que falten o estén viejas. Poco a poco."""
    vieja = str(date.today() - timedelta(days=VIGENCIA))
    tengo = {normalizar(a): d["fecha"] for a, d in _leer().items()}
    faltan = [a for a in gustos.favoritos(ARTISTAS * 2 // 3)[0] if tengo.get(normalizar(a), "") < vieja]
    traidos = 0
    for a in faltan:
        try:
            _anotar(a, catalogo.canciones_de(a)[1])
            traidos += 1
        except Rechazada:
            _anotar(a, [])  # hasta dentro de un mes no se vuelve a buscar
        time.sleep(CADA)
    if faltan:
        logging.info("Discoteca: traje las canciones de %d artistas", traidos)


# ---------- Escoger por el sonido ----------

SUENA_A_EL = 0.3      # hasta cuánto puede distar un nombre de lo que se oyó para ser el de ese artista: «Radio G», «quien declamar»
# Por pedazo de palabra, cuánto peor puede sonar que lo que se oyó de corrido: si dijo de quién es, y si no. Y cuánto mejor que la segunda.
SEGURA, SEGURA_SOLA, VENTAJA = -2.6, -1.7, 2.0
DUDOSA = -4.0         # hasta aquí todavía vale la pena mencionársela a Claude
OIDO = None           # el Oido, que recuerda cómo sonó lo último que le dijeron

_PEDIR = re.compile(r"(?i)\b(?:pon(?:me|le|er)?|reproduce(?:me)?|toca(?:me)?|escuchar|o[ií]r)\b(?: (?:la canci[oó]n|el tema|la de|una de)\b)?")
# «Pompey de…», «por Normal de…», «apuñeló de…»; pero no «por qué…» ni «ponle más volumen».
_CASI_PON = re.compile(r"^(?:\w{1,3} )?(?!por (?:que|favor|si|eso|cierto)\b|porque\b|pon(?:le|te|lo|la|los|las|gas?)\b)(?:a?p[ou][nmñr]|con|bon)")
_SOBRA = re.compile(r"(?i)[\s,]+(?:por favor|porfa|gracias|en youtube(?: music)?|en el (?:pc|computador))[\s.!?]*$")


def limpio(titulo: str) -> str:
    """Como lo diría alguien: sin «(feat. Drake)», «- Remastered 2011» ni el punto de «HUMBLE.»."""
    return re.sub(r"\s*[(\[].*?[)\]]|\s+[-–]\s+.*$", "", titulo).strip(" .") or titulo


def _formas(titulo: str) -> list[str]:
    """El oído escribe «Pride», no «PRIDE»."""
    t = limpio(titulo)
    return list(dict.fromkeys((t.capitalize(), t, t.title()))) if t.isupper() or t.islower() else [t]


def _clave(titulo: str) -> str:
    return re.sub(r"\W+", " ", normalizar(limpio(titulo))).strip()


def puede_ser(texto: str) -> bool:
    """Si una frase que no es ninguna orden conocida puede ser un «pon…» pegado al título."""
    return _CASI_PON.match(re.sub(r"[^\w ]", "", normalizar(texto)).strip()) is not None and len(texto) <= 80


def _de_quien(dichos: list[str], artistas: list[str]) -> list[str]:
    """Los artistas que suenan a como termina la frase, de más a menos parecidos."""
    oreja, finales = pronuncia._suya(), set()
    for d in dichos:
        palabras = re.findall(r"\w+", _SOBRA.sub("", d))[1:][-4:]
        finales |= {s for n in range(len(palabras)) for s in pronuncia.lecturas(" ".join(palabras[n:])) if len(s) >= 2}
    cerca = []
    for a in artistas:
        como = pronuncia._lecturas(limpio(a))
        if como and finales:
            cerca.append((min(oreja.comparar(c, f) / max(len(c), len(f)) for c in como for f in finales), a))
    return [a for lejos, a in sorted(cerca) if lejos <= SUENA_A_EL][:3]


def _comienzos(texto: str, nombre: str) -> list[str]:
    solas = ["Pon", "Ponme", "Reproduce"]
    con = [f"{n}{v}" for n in (nombre, f"Oye, {nombre}", f"Oye {nombre}") for v in (", pon", " pon", ", ponme", ", reproduce")]
    if m := _PEDIR.search(texto):  # como lo dijo: «Pon la canción…», «Quiero escuchar…»
        dicho = texto[:m.end()].strip()
        con += [f"{nombre}, {dicho[0].lower()}{dicho[1:]}", dicho]
    return list(dict.fromkeys([*con, *solas]))


def _por_sonido(texto: str, entran: list[Cancion], dijo_quien: bool) -> tuple[Cancion | None, list[Cancion]]:
    """De esas canciones, (la que pidió, si se sabe; las que pueden ser)."""
    if not entran:
        return None, []
    artistas, lugar, puesto = list(dict.fromkeys(c.artista for c in entran)), Counter(), {}
    for c in entran:  # vienen de la más oída a la menos
        puesto.setdefault(c, lugar[c.artista])
        lugar[c.artista] += 1
    # Si nombró al artista, la frase tiene que llegar hasta ahí: si no, un título de una sílaba le gana a todos.
    finales = [[f"de {limpio(a)}", limpio(a)] + ([] if dijo_quien else [""]) for a in artistas]
    partes = [(forma, artistas.index(c.artista), c) for c in puesto for forma in _formas(c.titulo)]
    halladas, largo = OIDO.elegir(texto, lambda modelo: modelo.arbol(_comienzos(texto, modelo.nombre), partes, finales))
    mejores: dict[str, tuple[float, Cancion]] = {}
    for nota, c in halladas:
        nota -= 0.5 * math.log1p(puesto[c])  # entre dos que suenan igual, la conocida
        if nota > mejores.get(_clave(c.titulo), (-1e9,))[0]:
            mejores[_clave(c.titulo)] = nota, c
    orden = sorted(mejores.values(), key=lambda x: -x[0])
    if not orden:
        return None, []
    nota, ventaja = orden[0][0] / largo, orden[0][0] - orden[1][0] if len(orden) > 1 else 99.0
    segura = nota >= (SEGURA if dijo_quien else SEGURA_SOLA) and ventaja >= VENTAJA
    logging.info("Canción por el sonido: entre %d, nota %.1f y ventaja %.1f%s", len(puesto), nota, ventaja, "" if segura else ", no es seguro")
    return orden[0][1] if segura else None, [c for nota, c in orden[:3] if nota >= DUDOSA * largo]


# ---------- Cuál es ----------

def exacta(busqueda: str) -> Cancion | None:
    """La que ya conoce y se llama justo así, con su artista. Ahorra buscarla."""
    pedido = sorted(catalogo.palabras(busqueda))
    return next((c for c in conocidas() if sorted(catalogo.palabras(f"{limpio(c.titulo)} {c.artista}")) == pedido), None) if pedido else None


def cual(texto: str, otras: list[str] = (), busqueda: str = "") -> tuple[Cancion | None, list[Cancion]]:
    """Qué canción pidió: (esa, o None si no se sabe; las que pueden ser). `busqueda`: lo que se entendió, si se entendió «pon»."""
    if not (OIDO and OIDO.oyo(texto)):  # lo escribió
        try:
            return (buscar(busqueda)[0] if busqueda else None), []
        except Rechazada:
            return None, []
    escogida, posibles = _de_viva_voz(texto, otras, busqueda)
    if escogida and escogida.id:
        _recientes.clear()
        _recientes[pedido(escogida)] = escogida
    return escogida, posibles


def pedido(c: Cancion) -> str:
    """Cómo pedirla sin que haya duda."""
    return f"{c.titulo} de {c.artista}" if c.artista else c.titulo


def _de_viva_voz(texto: str, otras: list[str], busqueda: str) -> tuple[Cancion | None, list[Cancion]]:
    escrita = _aparte.submit(buscar, busqueda) if busqueda else None
    dichos, todas = [texto, *otras], conocidas()
    quienes = _de_quien(dichos, list(dict.fromkeys(c.artista for c in todas)))
    por_sonido, posibles = _de_ese_artista(texto, [c for c in todas if c.artista in quienes]) if quienes else (None, [])
    hallada, tal_cual = None, False
    if escrita:
        try:
            hallada, tal_cual = escrita.result(1.5 if por_sonido else 12)
        except (Rechazada, TimeoutError):
            pass
    if tal_cual or por_sonido:
        return (hallada, []) if tal_cual else (por_sonido, [])
    if not quienes and not hallada and (suyas := _de_un_desconocido(texto, dichos)):
        por_sonido, posibles = _de_ese_artista(texto, suyas)
        if por_sonido:
            _anotar(por_sonido.artista, [{"title": c.titulo, "videoId": c.id} for c in suyas])
        return por_sonido, posibles
    # No dijo de quién: puede ser una de las que oye, o la que se encontró.
    oye = [Cancion(t, gustos.artistas(a)[0], "") for t, a in gustos.oidas()]
    por_sonido, otras_posibles = _por_sonido(texto, [*oye, *([hallada] if hallada else [])], False)
    posibles = posibles or otras_posibles
    if por_sonido and por_sonido != hallada or not hallada:
        return por_sonido, posibles
    dudas = [c for c in posibles if _clave(c.titulo) != _clave(hallada.titulo)]
    return (None, [hallada, *dudas]) if dudas else (hallada, [])  # si suena también a una de las suyas, que decida Claude


def _de_ese_artista(texto: str, entran: list[Cancion]) -> tuple[Cancion | None, list[Cancion]]:
    """Manda cómo se pronuncia; el sonido solo, que a «Chop Suey» le encontraba «Psycho», sirve si dice lo mismo."""
    pista = _pronunciada(texto, entran)
    if pista and pista.seguro:
        return pista.nombres[0], []
    por_sonido, posibles = _por_sonido(texto, entran, True)
    if por_sonido and pista and por_sonido == pista.nombres[0]:
        return por_sonido, []
    return None, list(dict.fromkeys([*(pista.nombres if pista else ()), *([por_sonido] if por_sonido else ()), *posibles]))[:4]


def _de_un_desconocido(texto: str, dichos: list[str]) -> list[Cancion]:
    """Las canciones del artista que nombró, si no era de los que oye."""
    if m := re.search(r"(?i)\b(?:de|the) (\w.{2,40})$", _SOBRA.sub("", texto).rstrip(" .?!")):
        try:
            if _de_quien(dichos, [catalogo.nombre_de_artista(m[1])]):
                quien, temas = catalogo.canciones_de(m[1])
                return [Cancion(t["title"], quien, t["videoId"]) for t in temas]
        except Rechazada:
            pass
    return []


# ---------- Varias en un mismo pedido ----------

_Y_DESPUES = re.compile(r"(?i)[\s,.;]+(?:(?:y|e)\s+)?(?:despu[eé]s|luego|de [uú]ltimo)(?: de es[ao])?[\s,]+(?:(?:pon(?:me|er)?|reproduce|toca)\s+)?(?:la de\s+)?|[\s,.;]+y\s+(?:pon(?:me)?|reproduce|toca)\s+(?:despu[eé]s |luego )?")


def _partir(texto: str) -> list[tuple[int, int]]:
    """Dónde empieza y termina cada canción de «pon X y después Y»."""
    if not (m := _PEDIR.search(texto) or _PEGADO.match(texto)) or len(texto[:m.start()].split()) > 3:
        return []
    cortes = list(_Y_DESPUES.finditer(texto, m.end()))
    return list(zip([m.end(), *(c.end() for c in cortes)], [*(c.start() for c in cortes), len(texto)])) if cortes else []


def partes(texto: str) -> list[str]:
    """Las canciones que pide, si pide varias. «Pon X y después pausa» no es eso."""
    import atajos
    trozos = [_SOBRA.sub("", texto[a:b]).strip(" ,.!?") for a, b in _partir(texto)]
    return trozos if 2 <= len(trozos) <= 5 and all(len(t) > 2 and not atajos.buscar(t) and not _OTRA_COSA.match(normalizar(t)) for t in trozos) else []


_PEGADO = re.compile(r"(?i)(?:\w+[, ]+)?pon(?=\w{3})")  # «ponpride de Kendrick Lamar»
_OTRA_COSA = re.compile(r"(?:de|del|me|te|le|que|si|cuando)\b|(?:abre|cierr|sube|baj|paus|quit|busc|dime|apag|haz|mand|escrib|avis|recuerd)\w*\b(?! de\b)")


def varias(texto: str, trozos: list[str]) -> Iterator[tuple[Cancion | None, list[str]]]:
    """De cada una de `partes(texto)`: (cuál es, si se sabe; las que pueden ser). De una en una, para que la primera suene ya."""
    versiones, todas = OIDO.versiones(texto) if OIDO else [], conocidas()
    buscando = [_aparte.submit(buscar, t) for t in trozos]
    cortadas = [(v, c) for v in versiones[:4] if len(c := _partir(v)) == len(trozos)]
    for n, (trozo, escrita) in enumerate(zip(trozos, buscando)):
        dichos = {re.sub(r"[^\w' ]", " ", v[c[n][0]:c[n][1]]).strip() for v, c in cortadas}
        hasta, pidio = list(dict.fromkeys(v[:c[n][0]].strip() for v, c in cortadas))[:3], [f"pon {d}" for d in dichos]
        quienes = _de_quien(pidio, list(dict.fromkeys(c.artista for c in todas)))
        pista = _suena_a(texto, hasta, dichos, [c for c in todas if c.artista in quienes])
        try:
            hallada, tal_cual = escrita.result(1.5 if pista and pista.seguro else 12)
        except (Rechazada, TimeoutError):
            hallada, tal_cual = None, False
        if not tal_cual and not pista and dichos:  # traer las de un artista nuevo toma unos segundos
            pista = _suena_a(texto, hasta, dichos, _de_un_desconocido(trozo, pidio))
        cual = hallada if tal_cual else pista.nombres[0] if pista and pista.seguro else hallada if hallada and not pista else None
        posibles = [] if cual else list(dict.fromkeys(pedido(c) for c in (*(pista.nombres if pista else ()), *([hallada] if hallada else []))))
        if cual and cual.id:
            _recientes[pedido(cual)] = cual
        yield cual, posibles


def _pronunciada(texto: str, entran: list[Cancion]) -> quiso.Pista | None:
    """Cuál de esas se pronuncia como lo que dijo, esté como esté escrito: «ponchap sui» es «pon Chop Suey», y «pone berlón», «pon Everlong»."""
    hasta, dichos = [], set()
    for v in OIDO.versiones(texto)[:4]:
        v = _SOBRA.sub("", v)
        if m := _PEDIR.search(v) or _PEGADO.match(v):
            hasta.append(v[:m.end()].strip())
            dichos.add(v[m.end():])
        else:  # el «pon» se perdió: «cuando iguana no» era «pon Do I Wanna Know»
            resto = re.sub(rf"(?i)^\W*(?:oye\W+)?{re.escape(OIDO.nombre)}\W+", "", v)
            hasta.append(f"{OIDO.nombre}, pon")
            dichos |= {resto, resto[3:], resto.partition(" ")[2]}
    return _suena_a(texto, list(dict.fromkeys(hasta))[:3], {re.sub(r"[^\w' ]", " ", d).strip() for d in dichos}, entran)


_DE_QUIEN = re.compile(r"(?i)\s+(?:de|del|the|by)\s+(?=\w)")


def _suena_a(texto: str, hasta: list[str], dichos: set[str], entran: list[Cancion]) -> quiso.Pista | None:
    """Entre las de los artistas que nombró: se compara solo el título, que con el artista detrás todos se parecen."""
    suyas: dict[str, list[Cancion]] = {}
    for c in entran:  # vienen de la más oída a la menos: de dos que se llaman igual, esa
        titulo = re.sub(r"[^\w' ]+", " ", _formas(c.titulo)[0]).strip()
        for forma in (titulo, f"{titulo} {limpio(c.artista)}"):  # «Pride Kendrick Lamar», sin el «de»
            if titulo:
                suyas.setdefault(forma, [c])
    dichos = {d for x in dichos for d in (x, *(x[:m.start()] for m in _DE_QUIEN.finditer(x))) if d}
    return quiso.por_sonido("canción", texto, hasta, dichos, quiso.Lista(suyas)) if suyas else None


def buscar(busqueda: str, la_que_sea: bool = False) -> tuple[Cancion | None, bool]:
    """(la que encuentra YouTube Music, si se parece a lo pedido o si vale `la_que_sea`; si es justo lo pedido)."""
    if c := _recientes.get(busqueda) or exacta(busqueda):
        return c, True
    c = catalogo.cancion(busqueda)
    esta = Cancion(c["title"], ", ".join(a["name"] for a in c.get("artists") or [] if a.get("name")), c["videoId"])
    nota = catalogo.coincide(busqueda, c)
    conocido = {normalizar(a) for a in _leer()}
    suyo = any(normalizar(a) in conocido for a in gustos.artistas(esta.artista))
    dijo_quien = len(catalogo.palabras(busqueda)) > len(catalogo.palabras(limpio(esta.titulo)))
    return esta if nota >= 0.75 or la_que_sea else None, nota >= 0.99 and (suyo or dijo_quien)
