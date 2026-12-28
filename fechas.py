"""Las fechas en que se arregla distinto: qué se pone, qué le cae alrededor y cómo felicita, una sola vez."""

import re
from datetime import date, datetime

import memoria
from comun import MESES, normalizar

# Qué lleva puesto y qué cae: los dibuja web/fiesta.js. `lleva` es para que ella sepa lo que tiene encima.
_ADORNOS = {
    "navidad": {"gorro": "navidad", "cae": "nieve", "lleva": "un gorro de Navidad, y te cae nieve alrededor"},
    "novena": {"gorro": "navidad", "cae": "", "lleva": "un gorro de Navidad"},
    "ano_nuevo": {"gorro": "ano_nuevo", "cae": "confeti", "lleva": "un gorrito de Año Nuevo"},
    "halloween": {"gorro": "bruja", "cae": "", "lleva": "un sombrero de bruja"},
    "amistad": {"gorro": "", "cae": "corazones", "lleva": "corazones que suben a tu alrededor"},
    "cumple": {"gorro": "cumple", "cae": "confeti", "lleva": "un gorrito de fiesta por su cumpleaños"},
}
NADA = {"gorro": "", "cae": "", "lleva": ""}
# (español, inglés, ánimo)
_FELICITA = {
    "nochebuena": ("Feliz Nochebuena. Me arreglé para la ocasión. Es un gorro, pero me arreglé.",
                   "Merry Christmas Eve. I dressed up. It's one hat, but I dressed up.", "tierna"),
    "navidad": ("¡Feliz Navidad! Hoy no me pidas nada muy serio, que tengo un pompón en la cabeza.",
                "Merry Christmas! Nothing too serious today, please. I'm wearing a pom-pom.", "alegre"),
    "ano_nuevo": ("¡Feliz Año Nuevo! Primer día y ya hay una pantalla encendida. Buen comienzo.",
                  "Happy New Year! Day one and there's already a screen on. Strong start.", "celebra"),
    "halloween": ("Feliz Halloween. El sombrero es disfraz. Lo demás es así siempre.",
                  "Happy Halloween. The hat is a costume. The rest is just me.", "picara"),
    "amistad": ("Feliz día de Amor y Amistad. Me alegra que me haya tocado este escritorio.",
                "Happy Love and Friendship Day. I'm glad I ended up on this desktop.", "tierna"),
    "cumple": ("¡Feliz cumpleaños! Hoy mandas tú. Bueno, como siempre, pero con confeti.",
               "Happy birthday! You're in charge today. Same as always, but with confetti.", "celebra"),
}


def cumple() -> tuple[int, int] | None:
    """(día, mes) en que cumple años quien la usa, si está entre lo que sabe. No el de otras personas."""
    for dato in memoria.leer():
        if m := re.match(rf"(?:su cumple(?:anos)? es|cumple(?: anos)?|nacio)\b[\w ,]{{0,25}}?\b(\d{{1,2}}) de ({'|'.join(MESES)})\b",
                         normalizar(dato)):
            return int(m[1]), MESES.index(m[2]) + 1
    return None


def cual(dia: date) -> str:
    if (dia.day, dia.month) == cumple():
        return "cumple"
    if dia.month == 12 and 16 <= dia.day <= 25:
        return "navidad" if dia.day >= 24 else "novena"
    if (dia.month, dia.day) in ((12, 31), (1, 1)):
        return "ano_nuevo"
    if (dia.month, dia.day) == (10, 31):
        return "halloween"
    if dia.month == 9 and dia.weekday() == 5 and 15 <= dia.day <= 21:  # en Colombia, el tercer sábado de septiembre
        return "amistad"
    return ""


def adornos(dia: date) -> dict:
    return _ADORNOS.get(cual(dia), NADA)


def felicitacion(ahora: datetime, idioma: str) -> tuple[str, str, str] | None:
    """(clave para no repetirla, lo que dice, ánimo), si a esta hora toca felicitar por algo."""
    que = cual(ahora.date())
    if que == "navidad" and ahora.day == 24:
        que = "nochebuena" if ahora.hour >= 18 else ""
    if ahora.month == 12 and ahora.day == 31 and que == "ano_nuevo":
        que = ""  # todavía no
    if que not in _FELICITA:
        return None
    es, en, animo = _FELICITA[que]
    return f"fecha:{que}:{ahora.year}", en if idioma == "en" else es, animo
