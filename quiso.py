"""Qué quiso decir: los nombres de verdad que caben en cada sitio de la frase.

«Escríbele a Mafe con suegra» no dice nada, pero después de «escríbele a» va una persona, y él tiene guardada a Mafe Consuegra. Según lo que
pide se sabe qué va ahí (gente, una app, un archivo; las canciones, en `canciones`), y se mira cuál de los suyos suena más a lo que dijo. Si uno gana por
mucho, es ese; si no, Claude recibe los que pueden ser. Las listas y el sonido se quedan en el PC.
"""

import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import NamedTuple

import conexiones
import mensajes
import pronuncia
from comun import CASA, leer_json, normalizar

OIDO = None            # el Oido, que recuerda cómo sonó lo último que le dijeron
# De cada nombre se miran dos cosas: cuánto peor suena la frase con él que como se oyó (el oído desconfía de lo que se escribe raro, como
# «Jhonatan»), y cuánto dista su pronunciación de lo que el oído escribió ahí (que no sabe de faltas de ortografía). Juntas casi no se equivocan.
PESA = 30.0            # cuánto pesa la segunda frente a la primera
CLARO, SE_PARECE, LEJOS = 0.11, 0.17, 0.25
SUENA, SUENA_MAL = -9.0, -27.0
VENTAJA = 5.0          # cuánto le tiene que sacar el primero al segundo
CUESTA_MAS = 20.0      # cuánto peor puede sonar «Mafe Consuegra» que solo «Mafe», para creer que dijo el nombre completo
ARCHIVOS = 3000        # nombres de archivos que tiene presentes, de los más recientes
CADA = 900             # segundos entre una mirada y otra a sus carpetas


class Pista(NamedTuple):
    que: str             # contacto, grupo, app, archivo
    nombres: list[str]   # de más a menos probable
    seguro: bool


# ---------- Qué va en cada sitio ----------

_VERBO = (r"(?:escr[ií]b|m[aá]nd|env[ií]|re[eé]nv[ií]|p[aá]s|av[ií]s|preg[uú]nt|cont[eé]st|resp[oó]nd|cu[eé]nt|record|recu[eé]rd)\w*|d[ií](?:le|gale|les)|"
          r"(?:un )?(?:mensaje|whatsapp|wasap|audio)")
_ARTICULO = r"(?: (?:la|el|mi|los|las|mis|grupo|grupo de))*"
_SITIOS = (
    ("contacto", re.compile(rf"(?i)\b(?:{_VERBO})\b(?:(?!\b(?:que|y|por)\b)[^.:?!]){{0,40}}?\b(?:al?|para){_ARTICULO}(?= )")),
    ("archivo", re.compile(r"(?i)(?<!\beste )(?<!\bese )\b(?:archivo|documento|pdf|word|excel|presentaci[oó]n|diapositivas|carpeta)(?: (?:que se llama|llamad[oa]|con el nombre))?(?: (?:del?|sobre))?"
                           r"(?= )(?! (?:al?|para|que|y|en|por|con|est[aáeé]\w*|ayer|hoy)\b)")),
    ("app", re.compile(r"(?i)\b(?:[aá]bre(?:me|s)?|cierra|minimiza|maximiza)(?: (?:la|el))?(?: (?:app|aplicaci[oó]n|programa)(?: de)?)?(?= )")),
)
# «Abrestín» es «abre Steam», y «abres la hice», «abre Slicer»: el verbo se pega al nombre, así que se prueba también limpio.
_PEGADO = re.compile(r"(?i)^((?:.{0,12}?\b)?(?:[aá]bre|cierra))\w*\b")
_VERBO_SOLO = re.compile(rf"(?i)^(.{{0,12}}?\b(?:escr[ií]bele|d[ií]le|m[aá]ndale|cont[eé]stale))\b")


# ---------- Los nombres ----------

_TITULOS = {"dr": "doctor", "dra": "doctora", "prof": "profesor", "profe": "profe", "lic": "licenciado", "sr": "señor", "sra": "señora", "tia": "tía", "tio": "tío"}
_COLGADAS = {"de", "del", "la", "las", "los", "el", "y", "e", "o", "en", "con", "para", "por", "a", "al", "the", "of"}
_turno = threading.Lock()
_ultimas: list[tuple[float, "Pista"]] = []  # la gente que nombró en lo último que mandó
_DESCRIBE = re.compile(r"\s*,?\s*(?:el|la) (?:del?|que)\b")  # «Maicol, el del gym»


class Lista:
    """Unos nombres, cómo se dice cada uno y cómo suena dicho."""

    def __init__(self, formas: dict[str, list[str]]):
        self.formas = {f: es for f, es in formas.items() if normalizar(f.split()[-1]) not in _COLGADAS}
        self.suenan = [(f, s, frozenset(s)) for f in self.formas for s in pronuncia._lecturas(f)]
        self.exactas: dict[str, list[str]] = {}
        for f, es in self.formas.items():
            self.exactas.setdefault(normalizar(f), []).extend(n for n in es if n not in self.exactas.get(normalizar(f), ()))

    def cerca(self, dichos: set[str], cuantos: int = 8) -> dict[str, float]:
        """{forma: cuánto dista de lo que se oyó, de 0 a 1}, las más parecidas."""
        oreja, notas = pronuncia._suya(), {}
        for s in {s for d in dichos for s in pronuncia.lecturas(d) if len(s) > 1}:
            tiene = frozenset(s)
            for forma, suena, sonidos in self.suenan:
                mayor = max(len(s), len(suena))
                if min(len(s), len(suena)) < 0.65 * mayor or len(tiene & sonidos) < 0.55 * len(sonidos):
                    continue
                if (d := oreja.comparar(suena, s, 0.4 * mayor) / mayor) < notas.get(forma, 0.4):
                    notas[forma] = d
        return dict(sorted(notas.items(), key=lambda x: x[1])[:cuantos])


_listas: dict[str, tuple[object, Lista]] = {}
_vistos = -1e9


def _limpio(nombre: str) -> str:
    """Sin emojis ni adornos, y con mayúsculas normales: así lo escribe el oído."""
    solo = " ".join(re.findall(r"[^\W_]+(?:['’][^\W_]+)?", nombre))
    return solo.title() if solo.isupper() or solo.islower() else solo


def como_se_dice(nombre: str) -> set[str]:
    """«Dra. Paola Ríos Pérez» se dice «doctora Paola Ríos», «Paola Ríos» o «Paola»."""
    palabras = _limpio(nombre).split()
    if not palabras:
        return set()
    if titulo := _TITULOS.get(normalizar(palabras[0])):
        palabras[0] = titulo
    formas = [palabras[:n] for n in range(1, min(len(palabras), 4) + 1)]
    if titulo and len(palabras) > 1:
        formas = [f for f in formas if len(f) > 1] + [palabras[1:n] for n in range(2, min(len(palabras), 4) + 1)]
    return {" ".join(f) for f in formas if len("".join(f)) > 2}


def _guardada(cual: str, firma, formas) -> Lista:
    """Preparar cómo suena cada nombre toma un segundo: solo cuando la lista cambia."""
    if cual not in _listas or _listas[cual][0] != firma:
        _listas[cual] = firma, Lista(formas())
    return _listas[cual][1]


def agrupar(pares) -> dict[str, list[str]]:
    """De (cómo se dice, qué es), {cómo se dice: todo lo que se llama así}."""
    formas: dict[str, list[str]] = {}
    for forma, es in pares:
        if es not in formas.setdefault(forma, []):
            formas[forma].append(es)
    return formas


def _gente(grupo: bool) -> Lista:
    lista, agenda = leer_json(mensajes.LISTA, {"contactos": [], "grupos": []}), mensajes._agenda()
    if grupo:
        return _guardada("grupo", tuple(lista["grupos"]), lambda: agrupar((" ".join(p[:n]), g) for g in lista["grupos"] if (p := _limpio(g).split()) for n in {2, 3, len(p)}))
    todos = (*agenda, *lista["contactos"])  # los apodos que él le enseñó también son nombres
    return _guardada("contacto", tuple(todos), lambda: agrupar((f, n) for n in todos for f in como_se_dice(n)))


def _apps() -> Lista:
    import herramientas
    apps = tuple(herramientas._apps or ())
    return _guardada("app", apps, lambda: agrupar((limpia, a) for a in apps if not re.search(r"(?i)uninstall|desinstal|help|ayuda|readme|website", a)
                                                   and (limpia := re.sub(r"\s+(?:v?\d[\d.]*\b|\().*$", "", a).strip()) and len(limpia.split()) <= 4))


def mirar_archivos() -> None:
    """Los nombres de sus archivos y carpetas, sin abrirlos. Los que nadie diría en voz alta, como IMG_2031, no van."""
    global _vistos
    hallados, pila = [], [(CASA / c, 0) for c in ("Desktop", "Documents", "Downloads", "OneDrive")]
    while pila and len(hallados) < 60_000:
        donde, hondo = pila.pop()
        try:
            elementos = list(os.scandir(donde))
        except OSError:
            continue
        for e in elementos:
            try:
                carpeta = e.is_dir(follow_symlinks=False)
                if e.name.startswith((".", "~", "$")) or e.name in ("node_modules", "__pycache__", "venv") or carpeta and e.is_junction():
                    continue
                if carpeta and hondo < 5 and not (Path(e.path) / ".git").exists():
                    pila.append((e.path, hondo + 1))
                if carpeta or re.search(r"(?i)\.(?:pdf|docx?|xlsx?|pptx?|txt|md|epub|csv|html?|zip|mp3|mp4|mkv|psd|blend|vrm)$", e.name):
                    hallados.append((e.stat(follow_symlinks=False).st_mtime, e.name, carpeta))
            except OSError:
                continue
    pares: list[tuple[str, str]] = []
    for _, nombre, carpeta in sorted(hallados, reverse=True):
        palabras = re.sub(r"[_\-–.()\[\]]+", " ", nombre if carpeta else nombre.rsplit(".", 1)[0]).split()
        if sum(len(p) > 2 and re.search(r"[aeiouáéíóú]", p.lower()) is not None and p.isalpha() for p in palabras) < 1 or any(len(p) > 18 for p in palabras):
            continue
        for n in {len(palabras), 2, 3, 4}:
            if n <= len(palabras) <= 12 and len(dicho := " ".join(palabras[:n])) > 3:
                pares.append((dicho, nombre))
        if len(pares) > ARCHIVOS:
            break
    _listas["archivo"], _vistos = (None, Lista(agrupar(pares))), time.monotonic()


def _los_archivos() -> Lista:
    if time.monotonic() - _vistos > CADA and _turno.acquire(blocking=False):  # mientras, sirven los de antes
        def mirar() -> None:
            try:
                mirar_archivos()
            except Exception:
                logging.exception("Al mirar los nombres de sus archivos")
            finally:
                _turno.release()
        threading.Thread(target=mirar, daemon=True).start()
    return _listas["archivo"][1] if "archivo" in _listas else Lista({})


# ---------- Escoger ----------

def _comienzos(que: str, donde: re.Pattern, versiones: list[str]) -> list[str]:
    hallados = [v[:m.end()].strip() for v in versiones[:3] if (m := donde.search(v))]
    if que == "app":
        hallados += [p[1].strip() for v in versiones[:2] if (p := _PEGADO.match(v)) and len(v.split()) <= 6]
    if que == "contacto" and not hallados:  # «escribe la Yulieth» era «escríbele a Yulieth»
        hallados = [f"{p[1].strip()} a" for v in versiones[:2] if (p := _VERBO_SOLO.match(v))]
    if que == "contacto":  # «al profe Edgardo», y «la» que puede ser del nombre
        hallados += [re.sub(r"(?i)\b(al?|para)(?: (?:la|el|mi|los|las|mis))+$", r"\1", c) for c in hallados]
    return list(dict.fromkeys(hallados))[:4]


def _dichos(que: str, donde: re.Pattern, versiones: list[str]) -> set[str]:
    """Lo que el oído escribió donde va el nombre: con una palabra, con dos…"""
    dichos = set()
    for v in versiones[:4]:
        hasta = [m.end() for m in [donde.search(v)] if m]
        if que == "app" and (p := _PEGADO.match(v)):
            hasta.append(p.end(1))
        if que == "contacto" and not hasta and (p := _VERBO_SOLO.match(v)):
            hasta.append(p.end())
        for h in hasta:
            palabras = re.findall(r"[^\W_]+(?:['’][^\W_]+)?", v[h:])
            dichos |= {" ".join(palabras[:n]) for n in (*range(1, 6), len(palabras)) if n <= len(palabras) <= 40 and n <= 9}
    return dichos


def por_sonido(que: str, orden: str, hasta: list[str], dichos: set[str], lista: Lista) -> Pista | None:
    """De esa lista, el nombre que dijo después de `hasta`, donde el oído escribió uno de `dichos`."""
    if not hasta or not lista.formas:
        return None
    comienzo, distan = time.monotonic(), lista.cerca(dichos)
    suenan = {f: (n, sigue) for n, f, sigue in OIDO.en_su_sitio(orden, hasta, [(e, f) for f in lista.formas for e in {f, f[0].lower() + f[1:]}])}
    if faltan := [f for f in distan if f not in suenan]:  # el oído ni los consideró, pero se pronuncian igual
        suenan |= {f: (n, sigue) for n, f, sigue in OIDO.en_su_sitio(orden, hasta[:2], [(f, f) for f in faltan], lejos=40.0)}
    pista, por_que = _decidir(que, lista, suenan, distan)
    logging.info("%s por el sonido: entre %d, %s, en %.2f s", que.capitalize(), len(lista.formas), por_que, time.monotonic() - comienzo)
    return pista


def _tal_cual(que: str, dicho: str, lista: Lista) -> Pista | None:
    """Lo escrito ya es un nombre suyo, y solo uno: no hay nada que averiguar."""
    palabras = re.findall(r"[^\W_]+(?:['’][^\W_]+)?", dicho)
    for n in range(min(len(palabras), 6), 0, -1):
        if son := lista.exactas.get(normalizar(" ".join(palabras[:n]))):
            sigue = re.sub(r"^\W*" + r"\W+".join(map(re.escape, palabras[:n])), "", dicho)
            solo = len(son) == 1 and not _sigue_el_nombre(que, sigue) and not _DESCRIBE.match(sigue)
            return Pista(que, son, True) if solo else None
    return None


def _nota(f: str, suenan: dict, distan: dict) -> float:
    return suenan[f][0] - PESA * distan.get(f, 0.4)


def _decidir(que: str, lista: Lista, suenan: dict[str, tuple[float, str]], distan: dict[str, float]) -> tuple[Pista | None, str]:
    if que == "canción":  # «Run» también cabe en «Everlong», pero después tendría que seguir «de Foo Fighters»
        suenan = {f: x for f, x in suenan.items() if not _sigue_el_nombre(que, x[1])}
    orden = sorted(suenan, key=lambda f: -_nota(f, suenan, distan))
    if not orden:
        return None, "ninguno"
    esta = orden[0]
    suena, dista = suenan[esta][0], distan.get(esta, 0.4)
    # «Mafe» y «Mafe Consuegra» suenan igual de bien si siguió diciendo «con suegra»: el más largo dice más.
    for f in sorted(orden, key=lambda f: -len(f)):
        if normalizar(f).startswith(normalizar(orden[0]) + " ") and suena - suenan[f][0] + 2 * PESA * distan.get(f, 0.4) <= CUESTA_MAS:
            esta = f
            break
    son, sigue = lista.formas[esta], suenan[esta][1]
    describe = que == "contacto" and _DESCRIBE.match(sigue) is not None
    if len(son) > 1 or describe:
        if cual := _los_que_dijo(son, esta, sigue):
            son, describe = cual, False
        elif not describe and not _sigue_el_nombre(que, sigue):
            son = [n for n in son if normalizar(_limpio(n)) == normalizar(esta)] or son
    otros = [f for f in orden if not set(lista.formas[f]) & set(lista.formas[esta])]
    ventaja = _nota(orden[0], suenan, distan) - _nota(otros[0], suenan, distan) if otros else 99.0
    por_que = f"suena {suena:.1f}, dista {dista:.2f}, ventaja {ventaja:.1f}, {len(son)} con ese nombre"
    if dista > LEJOS or suena < SUENA_MAL:
        if que == "canción" and suena >= SUENA_MAL / 2 and ventaja >= VENTAJA:  # «Pompey» no se pronuncia como «PRIDE», pero así suena
            return Pista(que, son[:1], False), por_que + ": solo por el sonido"
        return None, por_que + ": ninguno"
    if len(son) > 5:  # que la herramienta le pregunte cuál
        return Pista(que, [esta], False) if que == "contacto" else None, por_que + ": son muchos"
    bien = dista <= CLARO or dista <= SE_PARECE and (suena >= SUENA or que == "app")
    seguro = bien and ventaja >= VENTAJA and len(son) == 1 and not describe and not _sigue_el_nombre(que, sigue)
    if len(son) > 1 and que == "contacto":  # a quien le escribió hace poco, primero
        son = sorted(son, key=lambda n: -mensajes.recientes.get(n, -1e9))
    cerca = [] if seguro else [n for f in otros if _nota(orden[0], suenan, distan) - _nota(f, suenan, distan) < VENTAJA and distan.get(f, 1) <= LEJOS for n in lista.formas[f][:2]]
    return Pista(que, list(dict.fromkeys([*son, *cerca]))[:4], seguro), por_que + ("" if seguro else ": no es seguro")


def _los_que_dijo(nombres: list[str], dicho: str, sigue: str) -> list[str]:
    """De varios que se llaman así, los que tienen algo de lo que dijo después: «el del gym» es Maicol Gym."""
    ya, m = set(normalizar(dicho).split()), _DESCRIBE.match(sigue)
    tramo = re.split(r"[.,:;?!]|\b(?:que|y|e|por|para|diciendo|con)\b", sigue[m.end():] if m else sigue)[0]  # lo demás ya es el mensaje
    palabras = [p for p in re.findall(r"\w+", tramo)[:5] if normalizar(p) not in _COLGADAS]
    luego = {s for p in palabras if len(p) > 1 for s in pronuncia.lecturas(p)}
    oreja = pronuncia._suya()

    def lo_dijo(nombre: str) -> bool:
        suyas = [p for p in _limpio(nombre).split() if normalizar(p) not in ya | _COLGADAS]
        return any(p in palabras or len(p) > 1 and any(oreja.comparar(s, o) / max(len(s), len(o)) <= CLARO for s in pronuncia._lecturas(p) for o in luego) for p in suyas)
    return [n for n in nombres if lo_dijo(n)]


def _sigue_el_nombre(que: str, sigue: str) -> bool:
    """Dijo «Kevin Escorcia» y solo hay un Kevin Gym: puede que no sea ese."""
    if que == "canción":
        return re.match(r"(?i)\s*(?:$|[.,;!?]|(?:de|del|the|by|y|por|en|gracias)\b)", sigue) is None
    if que == "contacto":
        return re.match(r"\s*(?!WhatsApp|Lena)[A-ZÁÉÍÓÚÑ]\w", sigue) is not None
    return re.match(r"\s*(?!y\b|e\b|que\b|por\b|para\b|en\b|a\b|al\b|gracias\b|porfa)\w", sigue) is not None


def abre_algo(orden: str) -> bool:
    """«Abres la hice» o «Abrestín»: tal cual no se entiende, pero está pidiendo abrir una app."""
    return len(orden.split()) <= 4 and re.match(r"(?i)\W*[aá]bre\w*", orden) is not None


def buscar(orden: str) -> list[Pista]:
    """Los nombres suyos que hay en lo último que dijo."""
    if not (OIDO and (versiones := OIDO.versiones(orden))):
        return []
    pistas: list[Pista] = []
    hay = False
    for que, donde in _SITIOS:
        if que == "app" and (hay or len(orden.split()) > 7) or not (hasta := _comienzos(que, donde, versiones)):  # «ábreme el archivo…» no es una app
            continue
        hay = True
        grupo = que == "contacto" and re.search(r"(?i)\bgrupo\b", orden) is not None
        lista = _gente(grupo) if que == "contacto" else _apps() if que == "app" else _los_archivos()
        m = donde.search(versiones[0])
        if p := m and _tal_cual(que, versiones[0][m.end():], lista) or por_sonido(que, orden, hasta, _dichos(que, donde, versiones), lista):
            pistas.append(p._replace(que="grupo") if grupo else p)
    _ultimas[:] = [(time.monotonic(), p) for p in pistas if p.que in ("contacto", "grupo")] or _ultimas
    return pistas


def es_ese(contacto: str, dicho: list[str]) -> bool:
    """Si esa persona es la que nombró, aunque el oído lo haya escrito de otra forma. De las dudosas, la que él confirmó."""
    for cuando, p in _ultimas:
        if time.monotonic() - cuando < 300 and normalizar(contacto) in map(normalizar, p.nombres):
            return p.seguro or bool(dicho) and conexiones.SI.match(normalizar(dicho[-1])) is not None
    return False


def para_claude(pistas: list[Pista]) -> str:
    if not pistas:
        return ""
    return "[Por cómo sonó: " + "; ".join(
        f"{p.que} " + ("" if p.seguro else "puede ser ") + " o ".join(f"«{n}»" for n in p.nombres) for p in pistas) + "]"


def preparar() -> None:
    """Cómo suena cada nombre toma un par de segundos: al abrirse, para que no le toque a su primer pedido."""
    for hacer in (lambda: _gente(False), lambda: _gente(True), _apps, _los_archivos):
        try:
            hacer()
        except Exception:
            logging.exception("Al preparar los nombres que puede decir")
