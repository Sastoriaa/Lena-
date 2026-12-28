"""Lo que se pone para acompañarlo: gafas cuando estudia, un libro cuando lee y vendas en las manos cuando le toca entrenar."""

import re
import time
from datetime import date, datetime

from comun import normalizar

# `que` lo dibuja web/accesorios.js; `lleva` es para que ella sepa lo que tiene encima.
COSAS = {"gafas": "unas gafas", "libro": "un libro abierto que flota frente a ti", "vendas": "vendas de entrenar en las manos"}
_BLOQUES = (("vendas", r"\bentren\w*|artes marciales|\bkara?te\b|taekwondo|\bjudo\b|jiu.?jitsu|\bbjj\b|box(?:eo|ing)?\b|muay|kick|\bmma\b|\bdojo\b|sparring|capoeira|kung.?fu|aikido|hapkido"),
            ("libro", r"\b(?:leer|lectura|leyendo)\b|club de lectura"),
            ("gafas", r"\bestudi\w*|\brepas\w*|parcial|\bquiz\b|examen|\bclase\b|seminario"))
ANTES = {"vendas": 20, "libro": 0, "gafas": 0}  # minutos: a entrenar se alista un rato antes
SOLO = 60          # lo que dura algo del horario que no dice cuándo acaba
RECIENTE = 25 * 60  # segundos que sigue con las gafas o el libro después de hablar de eso
A_MANO = 3 * 3600   # si se lo pidió él, dura más
ESTUDIO = {"caso_clinico", "profesor"}
_visto: dict[str, float] = {}
_pedido: tuple[str, float] = ("", 0.0)  # lo que pidió que se pusiera, o «nada», y hasta cuándo


def usar(cual: str) -> None:
    """Acaban de hablar de sus apuntes o de su libro."""
    _visto[cual] = time.monotonic()


def pedir(cual: str) -> None:
    global _pedido
    _pedido = (cual, time.monotonic() + A_MANO)


def _del_horario(bloques: list[dict], ahora: datetime) -> str:
    m = ahora.hour * 60 + ahora.minute
    for b in bloques:
        if not b["desde"]:
            continue
        desde, hasta = (int(x[:2]) * 60 + int(x[3:]) if x else None for x in (b["desde"], b["hasta"]))
        hasta = desde + SOLO if hasta is None else hasta + 1440 * (hasta <= desde)
        for cual, patron in _BLOQUES:
            if desde - ANTES[cual] <= m < hasta and re.search(patron, normalizar(b["que"])):
                return cual
    return ""


def toca(bloques: list[dict], ahora: datetime, modo: str = "", juego: str = "") -> str:
    """Qué le toca llevar ahora, o vacío. Manda lo que él pidió; después, lo que está haciendo, y al final, su horario."""
    cual, hasta = _pedido
    t = time.monotonic()
    if cual and t < hasta:
        return "" if cual == "nada" else cual
    if juego in ESTUDIO or "estudi" in normalizar(modo):
        return "gafas"
    recientes = [(v, k) for k, v in _visto.items() if t - v < RECIENTE]
    return max(recientes)[1] if recientes else _del_horario(bloques, ahora)
