"""Cómo pronuncia su dueño, para entenderlo a él y no a un locutor.

Lee unos textos en español y en inglés, y se compara lo que decía el texto con lo que oyó el oído. De ahí salen dos cosas:
las palabras que le suenan a otra («Fate» era Feid) y los sonidos que él cambia o no marca, como la «d» de «Pride». Con lo
segundo se reconocen también nombres que nunca le ha leído. Guarda palabras y cuentas, nunca el audio.
"""

import json
import logging
import re
import threading
from functools import lru_cache

from comun import DATOS, escribir_json, leer_json, normalizar

ARCHIVO = DATOS / "pronuncia.json"
VACIO = {"palabras": {}, "ingles": {}, "sonidos": {}, "leidas": {}, "nombres": {}}
LEE, CERCA = 0.55, 0.17   # cuánto puede distar lo oído de lo escrito para aprenderlo, y de un nombre conocido para suponerlo
SUENA_A_ESO = 0.68        # de 0 a 1, cuánto debe parecerse lo oído a la frase para aprender algo de ella
MIOS = 40                 # nombres suyos que se le piden, como mucho
_MOLDES = ("Lena, pon {} y después {}.", "Quiero escuchar {} y también {}.", "Ponme algo como {} o como {}.")
SEGURO = 0.13             # con menos, si es un nombre que ya le leyó o le corrigió, se da por hecho
_candado = threading.Lock()

# Entre llaves, lo que va en inglés. Los de español tienen los sonidos que más cambian en la costa: finales, «s», «r» y «l»
# antes de otra letra, y la «d» entre vocales.
TEXTOS = {
    "Órdenes": (
        "Lena, súbele un poquito al volumen y después pausa la canción.",
        "¿Cuáles son los signos de alarma del dengue grave?",
        "Hoy salí tarde de la universidad y quedé muy cansado.",
        "Recuérdame comprar los guantes el martes a las dos.",
        "Mi mamá dice que el calor de hoy está más fuerte que el de ayer.",
        "Abre la carpeta de descargas y busca el documento verde.",
        "El doctor pidió los resultados del laboratorio antes de las tres.",
        "Escríbele a Carlos que nos vemos en la tarde, después de entrenar.",
        "Todos los dedos de la mano derecha están helados.",
        "Lena, quita eso y pon otra cosa más suave para estudiar.",
    ),
    "Canciones y apps": (
        "Lena, pon {PRIDE} de {Kendrick Lamar}.",
        "Lena, pon {Blinding Lights} de {The Weeknd}.",
        "Lena, pon {Creep} de {Radiohead}.",
        "Ponme {Not Like Us} y después {Bohemian Rhapsody}.",
        "Abre {Discord}, {Spotify} y {YouTube Music}.",
        "Pon {Smells Like Teen Spirit} de {Nirvana}.",
        "Pon algo de {Bad Bunny}, de {Feid} o de {Frank Ocean}.",
        "{I want to hear something good tonight.}",
        "{The third child had a cold and a mild fever.}",
        "{She changed the light and closed the old window.}",
    ),
    "Pokémon": (
        "Yo creo que aquí es {Protect} con {Rillaboom} y {Fake Out} con {Incineroar}.",
        "Si pone {Trick Room}, yo le tiro {Tailwind} con {Whimsicott}.",
        "{Garchomp} usa {Earthquake} y {Sneasler} usa {Close Combat}.",
        "Me da miedo el {Follow Me} y el {Wide Guard}.",
    ),
    # Las palabras que más se usan al hablar. En frases y no sueltas: en una lista, el oído las pega y se inventa nombres.
    "Español diario": (
        "Hola, yo sé que tú no quieres ir, pero vamos a estar bien.",
        "¿Por qué no me dijiste nada, si ya lo sabías todo?",
        "Hoy tengo mucho trabajo, así que voy más tarde.",
        "Mi papá y mi mamá siempre han estado aquí conmigo.",
        "No es verdad, nadie sabe dónde está la casa nueva.",
        "Gracias, amigo, eres el mejor hombre del mundo.",
        "Creo que ahora puedo hacerlo solo, sin usted.",
        "¿Cuándo fue la última vez que viste a esa mujer?",
        "Sus hermanos son buenos, pero nunca tienen tiempo para él.",
        "Eso fue hace muchos años, y estoy seguro de que ya pasó.",
        "Bueno, espera un momento, que te quiero decir algo.",
        "Ella tiene razón, nosotros tenemos que hablar con alguien.",
        "Si tienes hambre, hay que hacer algo de comer.",
        "Esta noche va a ser muy larga, y mañana también.",
        "Mi hermano ha dicho que no le gusta hablar sobre esto.",
        "A veces siento que la vida es una cosa tan extraña.",
        "¿Quién era ese señor que estaba ahí contigo?",
        "Por favor, hazlo como sabes, porque yo no soy de aquí.",
        "Entonces su familia se va en dos horas, antes de la cena.",
        "¿Me puedes ayudar un poco, o solo vas a ver?",
    ),
    "Inglés diario": (
        "{I don't know what you want from me.}",
        "{Come on, let me see if they are here right now.}",
        "{We could be together all night, just like that.}",
        "{She said that her mother will never love him again.}",
        "{Oh yeah, please take me back home with you.}",
        "{There is nothing better than a very good friend.}",
        "{Why do you think he's going to get out?}",
        "{Okay, look at them, they got what they need.}",
        "{You really make my heart feel so much better.}",
        "{Everybody knows this world is not the same.}",
        "{Hey man, tell me about your day.}",
        "{Where did they go when the show was over?}",
        "{It's three in the morning and I still can't sleep.}",
        "{Well, give it one more try before you leave.}",
        "{Thank you, that's way too much for an old man.}",
        "{Some people work hard every day of the year.}",
        "{If I were you, I would say yes to our friends.}",
        "{Maybe it's wrong, but who has time to stop us then?}",
        "{Turn the music up, or sit down and close the door.}",
        "{The little girl was waiting by the big blue house.}",
    ),
}


def _oracion(texto: str) -> bool:
    """Si lo que va entre llaves es una frase entera en inglés, y no el nombre de algo."""
    return texto.endswith((".", "?", "!"))


_COMIENZOS = {re.match(r"\W*(\w+)", re.sub(r"^Lena, ", "", f))[1] for g in TEXTOS.values() for f in g if not f.startswith("{")} | {"Súbele", "Quiero", "Hoy"}
_DE_JUEGO = {n for f in TEXTOS["Pokémon"] for n in re.findall(r"\{([^}]+)\}", f)}
_PEGADAS = ("pon", "ponme", "abre")
_NOMBRES = sorted({n for grupo in ("Canciones y apps", "Pokémon") for f in TEXTOS[grupo] for n in re.findall(r"\{([^}]+)\}", f) if not _oracion(n)}, key=len, reverse=True)


# ---------- De letras a sonidos ----------

_JUNTOS = (("tʃ", "C"), ("dʒ", "Y"), ("ɚ", "er"), ("ɝ", "er"), ("ɜ", "e"), ("ʃ", "C"), ("ʒ", "Y"), ("ʝ", "Y"), ("ʎ", "Y"), ("θ", "t"), ("ð", "d"), ("β", "b"),
           ("v", "b"), ("ɣ", "g"), ("ɡ", "g"), ("x", "h"), ("z", "s"), ("ɾ", "r"), ("ɹ", "r"), ("ʁ", "r"), ("ɫ", "l"), ("ŋ", "n"), ("ɲ", "N"), ("ɱ", "m"),
           ("ʔ", ""), ("æ", "a"), ("ɑ", "a"), ("ɐ", "a"), ("ʌ", "a"), ("ə", "e"), ("ᵻ", "i"), ("ɛ", "e"), ("ɪ", "i"), ("ɔ", "o"), ("ɒ", "o"), ("ʊ", "u"),
           ("w", "u"), ("j", "i"), ("y", "i"))
_VOCALES = "aeiou"
_PARES = {frozenset(p): c for p, c in {"bp": .35, "dt": .25, "gk": .35, "bg": .6, "bd": .6, "sC": .4, "YC": .4, "Yi": .3, "rl": .35, "nm": .35, "nN": .3, "hg": .5, "hs": .4,
                                       "hk": .6, "fp": .5, "fb": .5, "fs": .6, "ts": .5, "ds": .5, "tC": .5, "dY": .5, "dr": .5, "tk": .6, "tp": .6, "dg": .7, "bu": .5, "gu": .5,
                                       "ei": .35, "ou": .35, "ea": .4, "oa": .45, "ia": .6, "ua": .6, "eo": .55, "iu": .7, "eu": .7, "io": .8}.items()}
_abierto = False


@lru_cache(4000)
def _palabra(palabra: str, idioma: str) -> str:
    global _abierto
    try:
        from piper_tts import espeakbridge
        from piper_tts.phonemize_espeak import ESPEAK_DATA_DIR, ESPEAK_LOCK
        with ESPEAK_LOCK:  # la voz de respaldo usa la misma librería, y solo sabe un idioma a la vez
            if not _abierto:
                espeakbridge.initialize(str(ESPEAK_DATA_DIR))
                _abierto = True
            espeakbridge.set_voice("en-us" if idioma == "en" else "es-419")
            t = "".join(p[0] for p in espeakbridge.get_phonemes(palabra.lower()))
    except Exception:  # sin ella, por las letras: peor, pero no se queda sorda
        logging.exception("Pronunciación: sin sonidos")
        t = normalizar(palabra)
    t = re.sub(r"\([^)]*\)", "", t)
    for a, b in _JUNTOS:
        t = t.replace(a, b)
    return re.sub(r"(.)\1", r"\1", re.sub(r"[^a-zCYN]", "", t))


def sonidos(texto: str, idioma: str) -> str:
    """Los sonidos de un texto, uno por letra: «Pride» en inglés es «praid»."""
    return "".join(_palabra(p, idioma) for p in re.findall(r"[^\W_]+(?:'\w+)?", texto))


def lecturas(texto: str) -> list[str]:
    """Cómo sonaría leído en español y en inglés: el oído escribe de las dos formas."""
    return list(dict.fromkeys(filter(None, (sonidos(texto, "es"), sonidos(texto, "en")))))


# ---------- Cuánto se parecen, dicho por él ----------


def _final(s: str, i: int) -> bool:
    """Si ese sonido cierra sílaba, que es donde más se pierden."""
    return s[i] not in _VOCALES and (i + 1 == len(s) or s[i + 1] not in _VOCALES + "rl")


class Oreja:
    """Las distancias entre sonidos, ajustadas a lo que él cambia."""

    def __init__(self, cuentas: dict | None = None):
        self.cuentas = cuentas or {}
        self._cambios, self._partes = {}, {}  # ya calculados: buscar un nombre compara miles de veces lo mismo

    def _suele(self, a: str, final: bool, b: str) -> float:
        """De 0 a 1: cuántas de las veces que tocaba `a` sonó `b`. Con pocas lecturas pesa poco."""
        c = self.cuentas.get(a + ("$" if final else ""), {})
        return c.get(b or "-", 0) / (sum(c.values()) + 4)

    def cambiar(self, a: str, final: bool, b: str) -> float:
        if a == b:
            return 0.0
        base = _PARES.get(frozenset((a, b)), 0.8 if (a in _VOCALES) == (b in _VOCALES) else 1.0)
        return base * (1 - 0.8 * self._suele(a, final, b))

    def quitar(self, a: str, final: bool, seguido: bool) -> float:
        base = 0.4 if final else 0.45 if a in "dhg" else 0.55 if a in _VOCALES and seguido else 0.9
        return base * (1 - 0.8 * self._suele(a, final, ""))

    @staticmethod
    def poner(b: str) -> float:
        return 0.45 if b in "eih" else 0.7 if b in _VOCALES else 0.85

    def comparar(self, dijo: str, oyo: str, tope: float = 1e9) -> float:
        """Lo que cuesta ir de lo que tenía que sonar a lo que se oyó."""
        if (partes := self._partes.get(dijo)) is None:
            partes = self._partes[dijo] = [(a, _final(dijo, i), self.quitar(a, _final(dijo, i), i > 0 and dijo[i - 1] in _VOCALES)) for i, a in enumerate(dijo)]
        ponen, antes = [self.poner(b) for b in oyo], [0.0]
        for pone in ponen:
            antes.append(antes[-1] + pone)
        cambios = self._cambios
        for a, final, quita in partes:
            ultimo = antes[0] + quita
            fila, menor = [ultimo], ultimo
            for j, b in enumerate(oyo):
                if (cuesta := cambios.get((a, final, b))) is None:
                    cuesta = cambios[a, final, b] = self.cambiar(a, final, b)
                va = antes[j] + cuesta
                if (otro := antes[j + 1] + quita) < va:
                    va = otro
                if (otro := ultimo + ponen[j]) < va:
                    va = otro
                fila.append(va)
                ultimo = va
                if va < menor:
                    menor = va
            if menor > tope:
                return 1e9
            antes = fila
        return antes[-1]

    def pasos(self, dijo: str, oyo: str) -> list[tuple[str, bool, str]]:
        """Qué sonó en lugar de cada sonido, por el camino más barato."""
        n, m = len(dijo), len(oyo)
        t = [[0.0] * (m + 1) for _ in range(n + 1)]
        for j in range(m):
            t[0][j + 1] = t[0][j] + self.poner(oyo[j])
        costo = [(self.quitar(a, _final(dijo, i), i > 0 and dijo[i - 1] in _VOCALES), _final(dijo, i)) for i, a in enumerate(dijo)]
        for i, a in enumerate(dijo):
            t[i + 1][0] = t[i][0] + costo[i][0]
            for j, b in enumerate(oyo):
                t[i + 1][j + 1] = min(t[i][j] + self.cambiar(a, costo[i][1], b), t[i][j + 1] + costo[i][0], t[i + 1][j] + self.poner(b))
        salida, i, j = [], n, m
        while i:
            a, final = dijo[i - 1], costo[i - 1][1]
            if j and abs(t[i][j] - t[i - 1][j - 1] - self.cambiar(a, final, oyo[j - 1])) < 1e-9:
                salida.append((a, final, oyo[j - 1]))
                i, j = i - 1, j - 1
            elif abs(t[i][j] - t[i - 1][j] - costo[i - 1][0]) < 1e-9:
                salida.append((a, final, ""))
                i -= 1
            else:
                j -= 1
        return salida[::-1]


# ---------- Lo que sabe de él ----------

_sabe: dict | None = None
_oreja: Oreja | None = None
cambios = 0


def _leer() -> dict:
    global _sabe
    if _sabe is None:
        _sabe = {**VACIO, **leer_json(ARCHIVO, VACIO)}
    return _sabe


def _guardar(d: dict) -> None:
    global _sabe, _oreja, cambios
    _sabe, _oreja = d, None
    cambios += 1
    escribir_json(ARCHIVO, d)


def _suya() -> Oreja:
    global _oreja
    if _oreja is None:
        _oreja = Oreja(_leer()["sonidos"])
    return _oreja


def limpia(frase: str) -> str:
    return re.sub(r"[{}]", "", frase)


def marcar(frase: str) -> str:
    """Pone entre llaves los nombres en inglés que conoce, si la frase viene sin ellas."""
    if "{" in frase:
        return frase
    for n in _NOMBRES:
        frase = re.sub(rf"(?<![{{\w]){re.escape(n)}(?![\w}}])", lambda m: "{" + m[0] + "}", frase)
    return frase


def _trozos(frase: str) -> list[tuple[str, str]]:
    """(texto, idioma) de cada pieza: una palabra en español, o un nombre entero. De los suyos no se sabe el idioma."""
    salida = []
    for ingles, resto in re.findall(r"\{([^}]+)\}|([^{}]+)", marcar(frase)):
        if _oracion(ingles):  # palabra por palabra
            salida += [(p, "en") for p in re.findall(r"[\w']+", ingles)]
        elif ingles:
            salida.append((ingles, "en" if ingles in _NOMBRES else "?"))
        else:
            salida += [(p, "es") for p in re.findall(r"\w+", resto)]
    return salida


def _emparejar(trozos: list, oidas: list[str], oreja: Oreja) -> tuple[float, list[tuple[str, str, str, str, float]]]:
    """Cuánto se parecen, de 0 a 1, y qué se oyó en cada pieza: (pieza, cómo suena bien dicha, lo oído, sus sonidos, distancia por sonido).

    El oído a veces pega la orden al nombre: «pon Pride» le llega como «Pompey». Esas dos piezas se comparan juntas.
    """
    n, m = len(trozos), len(oidas)
    formas = [lecturas(t) or [""] if i == "?" else [sonidos(t, i)] for t, i in trozos]
    dicho = [f[0] for f in formas]
    leidas = {(j, k): (" ".join(oidas[j:k]), lecturas(" ".join(oidas[j:k]))) for j in range(m) for k in range(j + 1, min(m, j + 6) + 1)}
    mejor = [[(1e9, None)] * (m + 1) for _ in range(n + 1)]
    mejor[0][0] = (0.0, None)

    def probar(i: int, j: int, hasta: int, que: str, suena: str, palabras: int, va: float) -> None:
        for k in range(j + 1, min(m, j + palabras) + 1):
            for s in leidas[j, k][1]:
                if (c := va + (d := oreja.comparar(suena, s))) < mejor[hasta][k][0]:
                    mejor[hasta][k] = (c, (i, j, (que, suena, leidas[j, k][0], s, d / max(1, len(suena)))))
    for i in range(n + 1):
        for j in range(m + 1):
            va = mejor[i][j][0]
            if va >= 1e9:
                continue
            if j < m and (c := va + 0.8 * len((leidas[j, j + 1][1] or ["x"])[0])) < mejor[i][j + 1][0]:
                mejor[i][j + 1] = (c, (i, j, None))
            if i == n:
                continue
            if (c := va + 0.8 * len(dicho[i])) < mejor[i + 1][j][0]:
                mejor[i + 1][j] = (c, (i, j, None))
            que, idioma = trozos[i]
            for forma in formas[i]:
                probar(i, j, i + 1, que, forma, len(que.split()) + 2, va)
            if normalizar(que) in _PEGADAS and i + 1 < n and trozos[i + 1][1] != "es":
                nombre = trozos[i + 1][0]
                for forma in formas[i + 1]:
                    probar(i, j, i + 2, f"{que.lower()} {nombre}", dicho[i] + forma, len(nombre.split()), va + 0.1)
    igual, pares, i, j = max(0.0, 1 - mejor[n][m][0] / max(1, len("".join(dicho)))), [], n, m
    while (paso := mejor[i][j][1]):
        i, j, par = paso
        if par:
            pares.append(par)
    return igual, pares[::-1]


def parecido(frase: str, oyo: str) -> float:
    """De 0 a 1, cuánto suena lo que se oyó a la frase, aunque no acierte ninguna palabra."""
    return _emparejar(_trozos(frase), re.findall(r"[\w']+", oyo), _suya())[0]


def aprender_de(frase: str, versiones: list[str], conocidos: list[str] = ()) -> list[tuple[str, str]]:
    """Compara lo que leyó con lo que se oyó. Devuelve lo que sonó a otra cosa: (nombre o palabra, lo oído).

    Lo oído que ya es otro nombre `conocido` no se aprende: «Taylor Swift» tiene que seguir siendo ella.
    """
    versiones = [v for v in dict.fromkeys(versiones) if v.strip()]
    if not versiones:
        return []
    trozos, distintos = _trozos(frase), []
    ingles, ajenos = {t for t, i in trozos if i != "es"}, {normalizar(c) for c in conocidos}
    sueltas = re.findall(r"[\w']+", " ".join(x for x in re.findall(r"\{([^}]+)\}", frase) if _oracion(x)))
    with _candado:
        d = _leer()
        palabras, en_ingles, cuentas = ({k: dict(v) for k, v in d[c].items()} for c in ("palabras", "ingles", "sonidos"))
        oreja, leidos = Oreja(cuentas), dict(d["nombres"])
        for n, version in enumerate(versiones):
            igual, pares = _emparejar(trozos, re.findall(r"[\w']+", version), oreja)
            if igual >= SUENA_A_ESO:
                leidos |= dict.fromkeys(ingles.difference(sueltas), 1)
            for que, bien, oido, suena, lejos in pares if igual >= SUENA_A_ESO else ():
                if lejos > LEE:  # eso ya no es cómo lo dice, es que no se le entendió
                    continue
                nombre = que in ingles or que.split(" ", 1)[-1] in ingles
                # Las palabras de una oración en inglés van aparte: no son nombres de nada, pero con ellas se arman títulos.
                if que in sueltas:
                    if lejos < 0.4 and len(bien) > 2 and " " not in oido and normalizar(oido) not in (normalizar(que), *_COMUNES):
                        suyas = en_ingles.setdefault(que.lower(), {})
                        suyas[oido.lower()] = suyas.get(oido.lower(), 0) + 1
                        distintos.append((que.lower(), oido))
                elif normalizar(oido) not in (normalizar(que), *ajenos) and len(suena) >= max(3, 0.6 * len(bien)) \
                        and not set(normalizar(oido).split()) <= _SUELTAS and (nombre or n == 0 and " " not in oido and len(bien) > 3 and lejos < 0.4):
                    suyas = palabras.setdefault(que, {})
                    suyas[oido.lower()] = suyas.get(oido.lower(), 0) + 1
                    distintos.append((que, oido))
                if n == 0:  # los sonidos, una sola vez por lectura
                    for a, final, b in oreja.pasos(bien, suena):
                        c = cuentas.setdefault(a + ("$" if final else ""), {})
                        c[b or "-"] = c.get(b or "-", 0) + 1
        _guardar({**d, "palabras": palabras, "ingles": en_ingles, "sonidos": cuentas, "nombres": leidos, "leidas": {**d["leidas"], limpia(frase): versiones[0]}})
    return list(dict.fromkeys(distintos))


def corregir(palabra: str, oiste: str) -> None:
    """Él dijo que eso no era: «no, es Feid»."""
    if len(oiste.strip()) < 2 or len(oiste.split()) > 5 or normalizar(palabra) == normalizar(oiste):
        return
    cerca = min((Oreja().comparar(a, b) / max(1, len(a)) for a in lecturas(palabra) for b in lecturas(oiste)), default=9)
    if cerca > LEE:  # cambió de idea: no es que lo pronuncie así
        return
    with _candado:
        d = _leer()
        palabras = {k: dict(v) for k, v in d["palabras"].items()}
        suyas = palabras.setdefault(palabra.strip(), {})
        suyas[oiste.strip().lower()] = suyas.get(oiste.strip().lower(), 0) + 2
        _guardar({**d, "palabras": palabras})


def empezar_con(lectura) -> None:
    """La primera vez aprovecha las frases que leyó para que ella conociera su voz."""
    if ARCHIVO.exists():
        return
    try:
        leidas = json.loads(lectura.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for x in leidas if isinstance(leidas, list) else ():
        if isinstance(x, dict) and x.get("frase") and x.get("oyo"):
            aprender_de(x["frase"], [x["oyo"]])


def olvidar() -> None:
    with _candado:
        _guardar({k: {} for k in VACIO})


def _limpios(usa: list[str]) -> list[str]:
    """Los nombres que usa él y no están en los otros textos, sin «(Remix)» ni signos que no se leen."""
    salida = {}
    for n in usa:
        n = re.sub(r"\s*[(\[].*|\s+(?:feat|ft)\b.*|[.!?¡¿]+$", "", n).strip()
        if 2 < len(n) <= 32 and re.fullmatch(r"[\w' &,.\-]+", n) and re.search(r"[^\W\d_]{2}", n):
            salida.setdefault(normalizar(n), n)
    ya = {normalizar(n) for n in _NOMBRES}
    return [n for k, n in salida.items() if k not in ya][:MIOS]


def textos(usa: list[str] = ()) -> dict[str, tuple[str, ...]]:
    """Todo lo que se le puede leer. «Lo tuyo» se arma con los nombres que él `usa`: son los que más le importa que entienda."""
    leidos = {normalizar(n) for n in _leer()["nombres"]}
    suyos = _limpios(usa)
    pendientes = [n for n in suyos if normalizar(n) not in leidos] or suyos
    parejas = [pendientes[i:i + 2] for i in range(0, len(pendientes), 2)]
    frases = tuple(_MOLDES[i % len(_MOLDES)].format(*(f"{{{n}}}" for n in p)) if len(p) == 2 else f"Lena, pon {{{p[0]}}}." for i, p in enumerate(parejas))
    return {**({"Lo tuyo": frases} if frases else {}), **TEXTOS}


def avance(usa: list[str] = ()) -> list[tuple[str, int, int]]:
    """(grupo, cuánto le ha leído, cuánto tiene): de «Lo tuyo», los nombres; de lo demás, las frases."""
    leidos, suyos = {normalizar(n) for n in _leer()["nombres"]}, _limpios(usa)
    mio = [("Lo tuyo", sum(normalizar(n) in leidos for n in suyos), len(suyos))] if suyos else []
    return mio + [(g, len(fs) - len(faltan(g)), len(fs)) for g, fs in TEXTOS.items()]


def faltan(grupo: str = "") -> list[tuple[str, str]]:
    """(grupo, frase) de lo que no ha leído todavía."""
    ya = _leer()["leidas"]
    return [(g, f) for g, frases in TEXTOS.items() for f in frases if limpia(f) not in ya and grupo in ("", g)]


def nombres(jugando: bool = False) -> list[str]:
    """Los nombres que le ha leído o corregido, para que el oído los espere. Los de Pokémon, solo en una partida."""
    d = _leer()
    leidos = [t for f in d["leidas"] for t, i in _trozos(f) if i == "en" and t in _NOMBRES]
    todos = dict.fromkeys([*leidos, *d["nombres"], *(p for p in d["palabras"] if _es_nombre(p) and p.split()[0].lower() not in _PEGADAS)])
    return [n for n in todos if jugando or n not in _DE_JUEGO]


def _es_nombre(palabra: str) -> bool:
    """«Feid» y «pon Feid» sí; «Súbele», que solo va con mayúscula por empezar la frase, no."""
    return any(p[:1].isupper() and p not in _COMIENZOS for p in palabra.split())


# ---------- Y ahora, a entenderlo ----------

# Después de esto viene un nombre. Lo que está fuera se le propone a Claude, pero no se cambia.
_ORDEN = re.compile(r"\b(?:pon(?:me|le|lo)?|repro\w+|toca|escuchar|algo de|cancion(?:es)? de|musica de|album|artista|abre(?:me)?|cierra|quita|busca(?:me)?|llamad[ao])\s+")
_A_ALGUIEN = re.compile(r"\b(?:escrib\w+|manda\w*|envia\w*|dile|mensaje|avisa\w*|recuerda\w*|anota\w*)\b")
_SUELTAS = set("a al algo aqui asi con cosa cuando de del despues donde el ella en ese eso esta este esto hay hoy la las le lo los mas me mi mis mucho muy nada no o otra otro para pero poco por "
               "que quien se si sin su te tengo tu tus un una uno unas unos y ya yo usa creo cancion canciones musica volumen poquito favor gracias ayer manana tarde noche dia dias ahora rato vez "
               "dije dijo dice tiene puede quiero estudiar dormir entrenar leer escribir comer carpeta archivo archivos documento pagina ventana descargas mama papa hermano hermana abuela abuelo "
               "tio tia primo prima novia novio amigo amiga profe profesor doctor doctora video videos pelicula serie lista listas radio album disco salsa vallenato champeta reggaeton rock pop "
               "jazz rap trap bachata merengue baladas calculadora calendario correo correos navegador camara configuracion notas nota juego juegos luz pantalla sonido voz reloj alarma clase clases "
               "semana mes hora horas minutos ochenta noventa setenta dos mil tranquilo tranquila suave alegre triste nuevo nueva mejor mejores favorita favoritas ultimo ultima siguiente anterior "
               "todo toda todos todas como cual esa esos esas aquel mismo misma sobre entre hasta desde".split())
# Las que se dicen a toda hora en español: aunque se parezcan a un nombre, son lo que son.
_COMUNES = _SUELTAS | {normalizar(p) for g in ("Órdenes", "Español diario") for f in TEXTOS[g] for p in re.findall(r"\w+", f)}
_INGLESAS = sorted({p.lower() for g in ("Canciones y apps", "Inglés diario") for x in re.findall(r"\{([^}]+)\}", " ".join(TEXTOS[g])) if _oracion(x) for p in re.findall(r"[\w']+", x) if len(p) > 2})
_PEGA = "pon"


@lru_cache(4000)
def _lecturas(nombre: str) -> tuple[str, ...]:
    return tuple(lecturas(nombre))


def _candidatos(nombres_: list[str], suyas: dict[str, str]) -> list[tuple[str, str]]:
    """(nombre, cómo suena): bien dicho, y como ya se lo oyó a él."""
    return [(n, s) for n in nombres_ for s in _lecturas(n)] + [(n, s) for o, n in suyas.items() for s in _lecturas(o)]


def suena_a(oido: str, candidatos: list[tuple[str, str]], oreja: Oreja | None = None) -> tuple[str, float]:
    """El nombre conocido que más se le parece dicho por él, y cuánto dista."""
    oreja, mejor, lejos = oreja or _suya(), "", CERCA
    for s in lecturas(oido):
        if len(s) < 3:
            continue
        tiene = set(s)
        for n, d in candidatos:
            if not 0.6 <= len(s) / len(d) <= 1.6 or len(tiene & set(d)) < 0.5 * len(set(d)):
                continue
            if (c := oreja.comparar(d, s, lejos * len(d)) / len(d)) < lejos:
                mejor, lejos = n, c
    return mejor, lejos


def _titulo_en_ingles(version: str, desde: int, d: dict, ya: set[str]) -> str:
    """«Pon nai cheinches» puede ser «pon night changes»: palabra por palabra, por si es un título que no conoce."""
    suyas = {normalizar(o): p for p, os in d["ingles"].items() for o in os}
    candidatos, salida, vistas = _candidatos(_INGLESAS, suyas), version[:desde], 0

    def cambia(m: re.Match) -> str:
        nonlocal vistas
        vistas += 1
        plana = normalizar(m[0])
        if vistas > 6 or plana in _COMUNES or plana in ya or plana in _INGLESAS:
            return m[0]
        que, lejos = (suyas[plana], 0) if plana in suyas else suena_a(m[0], candidatos)
        return que if que and lejos <= SEGURO else m[0]
    return salida + re.sub(r"[\w']+", cambia, version[desde:])


def arreglar(versiones: list[str], conocidos: list[str], jugando: bool = False, entiende=lambda _: False, yo: str = "Lena") -> list[str]:
    """Las versiones de lo oído, con los nombres que él quiso decir. La primera es la que se obedece.

    `entiende` dice si una frase es una orden conocida: «suele el volumen» no lo es, y «súbele el volumen» sí.
    """
    if not versiones:
        return versiones
    d = _leer()
    # «Rihanna» fue Rillaboom leyendo lo de Pokémon: eso solo vale en una partida, y lo demás solo fuera de ella.
    palabras_ = {p: os for p, os in d["palabras"].items() if not _es_nombre(p) or (p in _DE_JUEGO) == jugando}
    suyas = {normalizar(o): p for p, os in palabras_.items() for o in sorted(os, key=os.get)}
    ya = {normalizar(n) for n in (*conocidos, *palabras_)}
    oreja, primera, dudas, titulos = _suya(), [], [], []
    # Los que nunca le ha leído solo se proponen: «Humble» puede ser Humble, y no el Samuel que sí conoce.
    probados = {normalizar(n) for n in nombres(jugando)}
    candidatos = _candidatos(conocidos, {o: p for o, p in suyas.items() if _es_nombre(p)})
    for version in versiones[:2]:
        palabras = list(re.finditer(r"[\w']+", version))
        planas = [normalizar(p[0]) for p in palabras]
        plana = normalizar(version)
        orden = _ORDEN.search(plana) if len(plana) == len(version) and not _A_ALGUIEN.search(plana) else None
        empieza = next((i + 1 for i in (2, 1, 0) if i < len(planas) and planas[i] == normalizar(yo)), 0)
        desde = 0 if jugando else orden.end() if orden else len(version)
        lejano = next((k for k, p in enumerate(palabras) if p.start() >= desde), 0) + 6  # el nombre va pegado a la orden, no al final de un párrafo
        sin_orden = not jugando and not orden and not _A_ALGUIEN.search(plana) and len(planas) - empieza <= 6 and not entiende(version)
        firme, propuesta, corre_f, corre_p, i = version, version, 0, 0, 0
        while i < len(palabras):
            for n in range(min(4, len(palabras) - i), 0, -1):
                junto = " ".join(planas[i:i + n])
                if junto in ya:
                    i += n
                    break
                a, z = palabras[i].start(), palabras[i + n - 1].end()
                que, segura = suyas.get(junto, ""), a >= desde and bool(orden or jugando)
                if que and " " in que and normalizar(que.split()[0]) in _PEGADAS:  # «Pompey» era «pon Pride»: ya trae la orden
                    segura = i == empieza
                elif que and not _es_nombre(que):  # una palabra corriente que oyó mal una vez: puede que ahora sí sea esa
                    segura = False
                elif not que and a >= desde and i < lejano and not (planas[i] in _COMUNES or planas[i + n - 1] in _COMUNES):
                    que, lejos = suena_a(version[a:z], candidatos, oreja)
                    segura = lejos <= SEGURO and normalizar(que) in probados
                elif not que and sin_orden and i == empieza and not re.fullmatch(r"p[ou][nm](?:te|me|le|lo|la|se|er|go|ga)?", planas[i]) and re.match(r"p[ou][nm]", planas[i]):
                    que, lejos = suena_a(version[a:z], [(f"pon {x}" if not x.startswith("pon ") else x, _PEGA + s if not x.startswith("pon ") else s) for x, s in candidatos], oreja)
                    segura = lejos <= SEGURO and normalizar(que.removeprefix("pon ")) in probados
                if not que:
                    continue
                if segura:
                    firme, corre_f = firme[:a + corre_f] + que + firme[z + corre_f:], corre_f + len(que) - (z - a)
                propuesta, corre_p = propuesta[:a + corre_p] + que + propuesta[z + corre_p:], corre_p + len(que) - (z - a)
                i += n
                break
            else:
                i += 1
        primera.append(firme)
        dudas.append(propuesta)
        if orden and not jugando and not re.match(r"abre|cierra|quita|busca", orden[0]):
            titulos.append(_titulo_en_ingles(version, desde, d, ya))
    if not entiende(primera[0]) and (sirve := next(filter(entiende, dudas), "")):
        primera[0] = sirve
    # Primero la corregida; después lo que solo se supone, y lo que se oyó tal cual, por si acaso.
    return [v for v in dict.fromkeys((primera[0], *dudas, *titulos, *versiones)) if v.strip()][:6] or versiones


_COMO = {"d": "la d", "t": "la t", "s": "la s", "r": "la r", "l": "la l", "n": "la n", "k": "la k", "b": "la b", "g": "la g", "p": "la p", "m": "la m"}


def habitos() -> list[str]:
    """Los finales que suele no marcar o cambiar, con al menos cuatro lecturas."""
    salida = []
    for clave, c in _leer()["sonidos"].items():
        total = sum(c.values())
        if clave.endswith("$") and clave[0] in _COMO and total >= 4 and 1 - c.get(clave[0], 0) / total >= 0.25:
            salida.append((1 - c.get(clave[0], 0) / total, _COMO[clave[0]]))
    return [x for _, x in sorted(salida, reverse=True)][:4]


def resumen(cuantas: int = 12) -> str:
    """Una línea para Claude: así puede adivinar también un nombre que nunca le ha oído."""
    pares = sorted(((n, o, p) for p, os in _leer()["palabras"].items() for o, n in os.items() if _es_nombre(p)), reverse=True)[:cuantas]
    if not pares and not habitos():
        return ""
    return ("Cómo pronuncia: " + ("al final de sílaba suele suavizar " + ", ".join(habitos()) + ". " if habitos() else "")
            + ("A tu oído le ha llegado " + ", ".join(f"«{o}» cuando dijo {p}" for _, o, p in pares) + ". " if pares else "")
            + "Si te llega un nombre que no existe o no cuadra, piensa cuál real sonaría así dicho por él. No le comentes su pronunciación.")
