"""Cuánto lleva seguido frente al PC, para decirle que se levante un momento."""

import random
from datetime import datetime, timedelta

from avisos import Aviso

LEVANTARSE = 5 * 60  # segundos sin tocar nada que ya cuentan como un descanso
HUECO = 5 * 60       # si pasó tanto entre dos miradas, el PC estuvo suspendido
_DICE = {
    "es": ("Llevas {t} de corrido. Párate cinco minutos; la pantalla no se va a ir.",
           "Ya van {t} sin parar. Agua, estirarse, mirar algo que esté lejos. En ese orden, si quieres.",
           "Van {t}. Tu espalda no habla, así que hablo yo: levántate un momento.",
           "{t} en el mismo sitio. Cinco minutos de pausa y volvemos."),
    "en": ("You've been at it for {t}. Take five minutes; the screen isn't going anywhere.",
           "That's {t} straight. Water, a stretch, look at something far away. In that order, if you like.",
           "{t} without a break. Your back can't talk, so I will: get up for a moment."),
}


def _cuanto(minutos: int, idioma: str) -> str:
    h, m = divmod(5 * round(minutos / 5), 60)
    if idioma == "en":
        return " and ".join(filter(None, (f"{h} hour{'s' * (h > 1)}" if h else "", "a half" if h and m == 30 else f"{m} minutes" if m else "")))
    horas = "una hora" if h == 1 else f"{ {2: 'dos', 3: 'tres', 4: 'cuatro'}.get(h, h) } horas" if h else ""
    return " y ".join(filter(None, (horas, "media" if h and m == 30 else f"{m} minutos" if m else "")))


class Descanso:
    def __init__(self):
        self.desde: datetime | None = None  # cuándo empezó a usarlo sin parar
        self.vio: datetime | None = None
        self._ultima = ""

    def mirar(self, ahora: datetime, sin_tocar: float, cada: int, idioma: str = "es") -> Aviso | None:
        """El aviso, si ya lleva `cada` minutos. Se repite hasta que `dado`."""
        dormido = self.vio is None or (ahora - self.vio).total_seconds() > HUECO
        self.vio = ahora
        if sin_tocar >= LEVANTARSE:
            self.desde = None
        elif self.desde is None or dormido:
            self.desde = ahora - timedelta(seconds=0 if dormido else sin_tocar)
        if not cada or self.desde is None or (minutos := (ahora - self.desde).total_seconds() / 60) < cada:
            return None
        frase = random.choice([f for f in _DICE[idioma] if f != self._ultima])
        self._ultima = frase
        texto = frase.format(t=_cuanto(round(minutos), idioma))
        return Aviso("descanso", texto[:1].upper() + texto[1:], "le recordó que descansara un momento", tipo="descanso")

    def dado(self, ahora: datetime) -> None:
        self.desde = ahora
