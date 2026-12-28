"""Cómo reacciona su cuerpo, sin hablar: a lo que le dicen, a la canción que empieza y a lo que pasa en el PC.

Del PC solo mira de qué programa es la ventana de delante y si hay alguien; nunca los títulos ni lo que muestran.
"""

import re
import time
from dataclasses import dataclass
from datetime import datetime

import caracter
import gustos
from comun import normalizar

JUGO = 15 * 60          # segundos de juego desde los que le pregunta cómo le fue
SALIO = 20              # y sin el juego delante para darlo por terminado
ENTRE_CANCIONES = 12 * 60
ENTRE_MIRADAS = 30 * 60  # entre un vistazo y otro a lo que abre
SE_QUEDA = 20           # segundos con un programa delante para que le dé curiosidad


@dataclass
class Reaccion:
    gesto: str        # uno de GESTOS, en personaje.js
    texto: str = ""   # solo se ve, no se oye


# El primero que coincida. Se mira en lo que dijo, ya sin tildes.
_DICHO = tuple((g, re.compile(p)) for g, p in (
    ("triste", r"\bno (?:pase|aprobe|gane)\b|\bme (?:fue|esta yendo|va) (?:muy |re )?mal\b|\b(?:perdi|raje|reprobe) (?:el|la|un|una|mi)\b|\bestoy (?:muy |re )?"
               r"(?:triste|mal|aburrido|deprimido)\b|\bse (?:murio|me murio)\b|\bme terminaron\b"),
    ("aplauso", r"\b(?:pase|aprobe|gane) (?:el|la|un|una|mi|en|con|todo|todas)\b|\bpase\W*$|\bme fue (?:muy |super |re )?(?:bien|brutal|excelente)\b|"
                r"\bsaque (?:un )?(?:5|cinco|4[.,]\d|cuatro con)\b|\blo logre\b|\bme gradu"),
    # «Te quiero pedir algo» no es una declaración.
    ("corazon", r"\bte (?:amo|adoro)\b|\bte quiero(?= (?:mucho|muchisimo|un monton)|\W*$|\W* lena\b)|\beres (?:la mejor|lo maximo)\b"),
    ("timida", r"\b(?:que|eres|estas|te ves) (?:muy |tan |re )?(?:linda|bonita|hermosa|preciosa|tierna|guapa|divina)\b|\bme (?:gustas|encantas)\b"),
    ("risa", r"\b(?:j[aeiou]+){2,}j?\b|\bque risa\b|\bme (?:hiciste|haces) reir\b"),
    ("sorpresa", r"\bno (?:me |lo |te lo )?vas? a creer\b|\badivina (?:que|quien)\b|\bte tengo (?:una |un )?(?:noticia|sorpresa|chisme)"),
    ("contenta", r"\b(?:gracias|bien hecho|buen trabajo|muy bien lena|excelente|genial|te quedo (?:muy )?bien|me encanto)\b"),
    ("saludo", r"^\W*(?:hola|buen[oa]s (?:dias|tardes|noches)|chao|adios|hasta manana)\b"),
))


def se_rio(texto: str) -> bool:
    return re.fullmatch(r"\W*(?:(?:j[aeiou]+){2,}j?\W*)+", normalizar(texto)) is not None


def a_lo_dicho(texto: str, como: str = "") -> str:
    """Al instante, antes de saber qué contestará."""
    dicho = normalizar(texto)
    gesto = next((g for g, p in _DICHO if p.search(dicho)), "")
    return gesto or ("acercarse" if como == "susurrando" else "contenta" if "energía" in como and "?" not in texto else "")


_FAVORITA = ("Esta me la sé.", "Otra vez esta. No me quejo.", "Uy, esta.", "Sube eso.", "Buena elección.")
_JUEGO = ("¿Ganaste?", "Volviste. ¿Cómo quedó eso?", "¿Una más o ya?", "Yo iba con tu equipo.")
_TARDE = ("{h}. Yo no digo nada.", "{h} y seguimos aquí.", "A esta hora ya hasta yo bostezo.", "{h}. Mañana te vas a acordar de mí.")
_HORAS = {1: "Es la una", 2: "Son las dos", 3: "Son las tres", 4: "Son las cuatro"}


class Reacciones:
    def __init__(self):
        self.proxima = {}                     # hasta cuándo no repite cada una
        self.juego_desde = self.juego_visto = 0.0
        self.vistos: dict[str, str] = {}      # cada programa, el último día que lo vio delante
        self.delante, self.delante_desde = "", 0.0
        self.trasnocho = ""

    def _toca(self, cual: str, ahora: float, espera: float) -> bool:
        if ahora < self.proxima.get(cual, 0.0):
            return False
        self.proxima[cual] = ahora + espera
        return True

    def cancion(self, titulo: str, artista: str, ahora: float | None = None) -> Reaccion | None:
        """Empezó una canción de las que repite, o de quien más oye."""
        quienes, repite, _ = gustos.favoritos(12)
        conocida = f"{titulo}, de {artista}" in repite
        if not conocida and not set(gustos.artistas(artista)) & set(quienes[:6]):
            return None
        if not self._toca("cancion", time.monotonic() if ahora is None else ahora, ENTRE_CANCIONES):
            return None
        return Reaccion("contenta", caracter._sacar(_FAVORITA) if conocida else "")

    def pc(self, programa: str, es_juego: bool, sin_tocar: float, hora: datetime, ahora: float) -> Reaccion | None:
        if es_juego:
            self.juego_desde = self.juego_desde or ahora
            self.juego_visto = ahora
            return None  # está detrás del juego: nadie la vería
        if self.juego_desde and ahora - self.juego_visto > SALIO:
            jugo, self.juego_desde = self.juego_visto - self.juego_desde, 0.0
            if jugo >= JUGO and sin_tocar < 60:
                return Reaccion("saludo", caracter._sacar(_JUEGO))
        if self.juego_desde or sin_tocar > 60:
            return None
        if 1 <= hora.hour <= 4 and self.trasnocho != str(hora.date()):
            self.trasnocho = str(hora.date())
            return Reaccion("bostezo", caracter._sacar(_TARDE).format(h=_HORAS[hora.hour]))
        if programa != self.delante:
            self.delante, self.delante_desde = programa, ahora
        elif programa and ahora - self.delante_desde > SE_QUEDA and self.vistos.get(programa) != str(hora.date()):
            self.vistos[programa] = str(hora.date())
            if self._toca("curiosidad", ahora, ENTRE_MIRADAS):
                return Reaccion("curiosa")
        return None
