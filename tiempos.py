"""Cuánto tarda en contestar, por partes: así se recorta donde de verdad se va el tiempo. Solo guarda números.

`python tiempos.py` muestra el resumen.
"""

import logging
import threading
import time
from datetime import date
from statistics import median

from comun import DATOS, escribir_json, leer_json

ARCHIVO = DATOS / "tiempos.json"
MAXIMO = 400
LARGO = 90  # más que esto no es demora: se quedó esperando un permiso
# En orden: que calló, que se entendió lo que dijo, la primera palabra de la respuesta, y su audio listo.
PARTES = {"oir": ("callo", "oyo"), "pensar": ("oyo", "piensa"), "voz": ("piensa", "audio")}
_ahora: dict[str, float] = {}
_datos: dict = {}
_candado = threading.Lock()


def empezar(callo: float | None = None) -> None:
    """Llegó un pedido. `callo`: cuándo terminó de hablar; sin eso, lo escribió."""
    global _ahora, _datos
    ahora = time.monotonic()
    _ahora, _datos = {"callo": callo or ahora, "oyo": ahora}, {"escrito": callo is None}


def marca(cual: str, **datos) -> None:
    """La primera vez que pasa algo en este pedido."""
    if _ahora and cual not in _ahora and (cual != "audio" or "piensa" in _ahora):  # «déjame ver» suena antes y no es la respuesta
        _ahora[cual] = time.monotonic()
        _datos.update(datos)
        if cual == "audio":
            terminar()


def dato(**datos) -> None:
    if _ahora:
        _datos.update(datos)


def acabo() -> None:
    """Terminó de contestar. Si dijo algo, falta que suene."""
    if _ahora and "piensa" not in _ahora:
        marca("hecho")
        terminar()


def descartar() -> None:
    global _ahora
    _ahora = {}


def terminar() -> None:
    """Ya empezó a sonar, o lo hizo sin decir nada."""
    global _ahora
    m, _ahora = _ahora, {}
    fin = m.get("audio") or m.get("hecho")
    if not fin or fin - m["callo"] > LARGO:
        return
    d = {"dia": str(date.today()), "total": round(fin - m["callo"], 2), "callada": "audio" not in m,
         **{k: round(m[b] - m[a], 2) for k, (a, b) in PARTES.items() if a in m and b in m}, **_datos}
    logging.info("Tardé %.1f s%s", d["total"], "".join(f", {k} {d[k]:.1f}" for k in PARTES if k in d))
    with _candado:
        try:
            escribir_json(ARCHIVO, {"veces": [*leer_json(ARCHIVO, {"veces": []})["veces"], d][-MAXIMO:]})
        except OSError:
            logging.exception("Tiempos")


def resumen(veces: int = 60) -> dict:
    """La mitad de las veces tarda esto o menos, en segundos. Vacío si todavía no hay con qué saberlo."""
    hay = [v for v in leer_json(ARCHIVO, {"veces": []})["veces"] if not v.get("escrito") and not v["callada"]][-veces:]
    if len(hay) < 5:
        return {}
    return {"veces": len(hay), "total": round(median(v["total"] for v in hay), 1),
            **{k: round(median(x), 1) for k in PARTES if (x := [v[k] for v in hay if k in v])}}


if __name__ == "__main__":
    print(resumen() or "Todavía hay muy pocas veces para saberlo.")
