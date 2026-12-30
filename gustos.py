"""Qué música le gusta a quien usa el PC, aprendido de lo que suena: qué repite, qué pide y qué salta.

Solo cuenta canciones: tienen artista y la carátula cuadrada, y un video o una nota de voz no. Queda en un archivo del PC.
"""

import json
import logging
import re
import threading
import time
from collections import Counter
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from comun import DATOS, normalizar

ARCHIVO = DATOS / "musica.json"
CONOCIDOS = Path(__file__).with_name("vocabulario.txt")
MAXIMO = 3000          # canciones; las que más tiempo llevan sin sonar se olvidan
OIDA, SALTADA = 45, 25  # segundos sonando desde los que cuenta como oída, y hasta los que cuenta como saltada
RECIENTE = 60          # días en que una canción cuenta completa; después, la mitad
CADA, DESCANSO = 5, 300  # segundos entre una mirada y otra, y callado hasta soltar el lector
_candado = threading.Lock()


# ---------- Lo que se guarda ----------

def _leer() -> dict:
    """{"canciones": {clave: [título, artista, oídas, saltos, pedidas, última fecha]}, "cuenta": {...}}"""
    try:
        d = json.loads(ARCHIVO.read_text(encoding="utf-8"))
        return {"canciones": dict(d["canciones"]), "cuenta": dict(d.get("cuenta", {}))}
    except (OSError, ValueError, TypeError, KeyError):
        return {"canciones": {}, "cuenta": {}}


def _escribir(d: dict) -> None:
    if len(d["canciones"]) > MAXIMO:
        d["canciones"] = dict(sorted(d["canciones"].items(), key=lambda x: x[1][5])[-MAXIMO:])
    nuevo = ARCHIVO.with_suffix(".nuevo")
    nuevo.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    nuevo.replace(ARCHIVO)


def _titulo(texto: str) -> str:
    """Sin lo que cambia de una versión a otra: «Creep (Remastered)» y «Creep» son la misma."""
    return re.sub(r"\s*[(\[].*?[)\]]", "", texto).strip()[:80] or texto[:80]


def anotar(titulo: str, artista: str, que: str) -> None:
    """`que`: oida, saltada o pedida."""
    titulo, artista = _titulo(titulo), artista.strip()[:80]
    if not titulo or not artista:
        return
    with _candado:
        d = _leer()
        c = d["canciones"].setdefault(f"{normalizar(titulo)}|{normalizar(artistas(artista)[0])}", [titulo, artista, 0, 0, 0, ""])
        c[{"oida": 2, "saltada": 3, "pedida": 4}[que]] += 1
        c[5] = str(date.today())
        _escribir(d)


def anotar_cuenta(cuenta: dict) -> None:
    """Lo que dice su cuenta de YouTube Music, si la conectó: {"artistas": {nombre: veces}, "canciones": [«Creep, de Radiohead»]}."""
    with _candado:
        d = _leer()
        d["cuenta"] = cuenta
        _escribir(d)


def de_la_cuenta() -> dict:
    return _leer()["cuenta"]


def olvidar() -> None:
    with _candado:
        ARCHIVO.unlink(missing_ok=True)


# ---------- Lo que se saca en limpio ----------

@lru_cache(maxsize=1)
def _con_separador() -> list[str]:
    """Los que llevan una coma o una «y» en su propio nombre: «Tyler, The Creator», «Wisin y Yandel»."""
    lineas = CONOCIDOS.read_text(encoding="utf-8-sig").splitlines()
    return [p for linea in lineas if re.search(r",| [y&] ", p := linea.strip()) and not p.startswith("#")]


def artistas(texto: str) -> list[str]:
    """«Kendrick Lamar, SZA y Zion y Lennox» son tres."""
    hallados = []
    for p in _con_separador():
        patron = re.escape(p).replace(r"\ y\ ", r"\ [y&]\ ")
        if re.search(rf"(?i)(?<!\w){patron}(?!\w)", texto):
            hallados.append(p)
            texto = re.sub(rf"(?i)(?<!\w){patron}(?!\w)", "", texto)
    resto = [a.strip() for a in re.split(r",| [y&x] | feat\.? | ft\.? ", f" {texto} ")]
    return [*(a for a in resto if a), *hallados] or [texto.strip()]


def _peso(c: list) -> float:
    try:
        vieja = date.today() - date.fromisoformat(c[5]) > timedelta(days=RECIENTE)
    except ValueError:
        vieja = True
    return (c[2] + 2 * c[4] - 1.5 * c[3]) * (0.5 if vieja else 1)


def favoritos(cuantos: int = 10) -> tuple[list[str], list[str], list[str]]:
    """(artistas, canciones que repite, artistas que suele saltar), de más a menos."""
    d = _leer()
    por_artista, saltos, oidas = Counter(), Counter(), Counter()
    for c in d["canciones"].values():
        for a in artistas(c[1]):
            por_artista[a] += _peso(c)
            saltos[a] += c[3]
            oidas[a] += c[2] + c[4]
    for a, n in d["cuenta"].get("artistas", {}).items():  # lo de su cuenta orienta, pero manda lo que oye ahora
        por_artista[a] += min(n, 20) / 2
    canciones = sorted((c for c in d["canciones"].values() if c[2] + c[4] >= 3 and _peso(c) > 0), key=_peso, reverse=True)
    gustan = [a for a, n in por_artista.most_common() if n >= 2]
    return (gustan[:cuantos], [f"{c[0]}, de {c[1]}" for c in canciones[:cuantos]],
            [a for a, n in saltos.most_common() if n >= 3 and n > oidas[a]][:5])


def resumen() -> str:
    """En una línea, para que lo tenga presente. Vacío mientras no sepa casi nada."""
    quienes, canciones, salta = favoritos(8)
    if len(quienes) < 3:
        return ""
    partes = [f"Lo que más oye: {', '.join(quienes)}."]
    if canciones:
        partes.append(f"Repite mucho {'; '.join(canciones[:4])}.")
    if salta:
        partes.append(f"Suele saltar a {', '.join(salta)}.")
    return " ".join(partes)


def detalle() -> str:
    """Todo lo que sabe, para cuando le pregunten o le pidan una recomendación."""
    d = _leer()
    quienes, canciones, salta = favoritos(20)
    ultimas = sorted((c for c in d["canciones"].values() if c[2] or c[4]), key=lambda c: c[5], reverse=True)[:15]
    return json.dumps({
        "artistas_que_mas_oye": quienes, "canciones_que_repite": canciones, "artistas_que_suele_saltar": salta,
        "ultimas": [f"{c[0]}, de {c[1]}" for c in ultimas], "favoritas_de_su_cuenta": d["cuenta"].get("canciones", [])[:20],
        "canciones_anotadas": len(d["canciones"])}, ensure_ascii=False)


def oidas(cuantas: int = 600) -> list[tuple[str, str]]:
    """(título, artista) de lo que oye, de lo que más a lo que menos."""
    d = _leer()
    suyas = sorted((c for c in d["canciones"].values() if c[2] or c[4]), key=_peso, reverse=True)
    de_su_cuenta = [tuple(x.rsplit(", de ", 1)) for x in d["cuenta"].get("canciones", []) if ", de " in x]
    return [*((c[0], c[1]) for c in suyas), *de_su_cuenta][:cuantas]


def nombres() -> list[str]:
    """Para que el oído los espere."""
    quienes, canciones, _ = favoritos(60)
    return [*quienes, *(c.rsplit(", de ", 1)[0] for c in canciones)]


# ---------- Mientras suena ----------

class Seguimiento:
    """De miradas sueltas a lo que suena, saca qué canción se oyó y cuál se saltó."""

    def __init__(self, al_anotar=anotar, al_empezar=lambda titulo, artista: None):
        self.al_anotar, self.al_empezar = al_anotar, al_empezar
        self.actual: tuple[str, str] | None = None
        self.sono = self.vista = 0.0  # segundos que lleva sonando, y cuándo se miró por última vez
        self.contada = False
        self.perdona = 0.0            # hasta cuándo un cambio no es un salto: se acaba de pedir otra cosa

    def pidio(self, titulo: str, artista: str, ahora: float) -> None:
        self.perdona = ahora + 30
        if titulo:
            self.al_anotar(titulo, artista, "pedida")

    def mirar(self, suena: dict | None, ahora: float) -> None:
        cancion = (suena["titulo"], suena["artista"]) if suena and suena.get("cuadrada") and suena.get("artista") else None
        if cancion is None:
            return  # una pausa, un video o una nota de voz
        if cancion != self.actual:
            if self.actual and not self.contada and self.sono < SALTADA and ahora - self.vista < 4 * CADA and ahora > self.perdona:
                self.al_anotar(*self.actual, "saltada")
            self.actual, self.sono, self.contada = cancion, 0.0, False
            self.al_empezar(*cancion)
        else:
            self.sono += min(ahora - self.vista, 2 * CADA)
        self.vista = ahora
        largo = suena.get("duracion") or 0
        if not self.contada and self.sono >= (min(OIDA, largo / 2) if largo else OIDA):
            self.contada = True
            self.al_anotar(*self.actual, "oida")


class Oyente:
    """Un hilo que mira qué suena, solo cuando suena algo."""

    def __init__(self):
        self.activo = threading.Event()
        self.seguimiento = Seguimiento()

    def iniciar(self) -> None:
        threading.Thread(target=self._trabajar, daemon=True).start()

    def pidio(self, titulo: str = "", artista: str = "") -> None:
        """Lo que le pidió a ella pesa más que lo que le puso la radio. Sin título, pidió un álbum o una lista."""
        if self.activo.is_set():
            self.seguimiento.pidio(titulo, artista, time.monotonic())

    def hay_musica(self) -> bool:
        return time.monotonic() - self.seguimiento.vista < 6 * CADA

    def _trabajar(self) -> None:
        from reproductor import MUSICA
        from parlantes import Salida
        from sonando import Lector

        salida, lector, sono = None, Lector(), 0.0
        while True:
            self.activo.wait()
            try:
                if salida is None or salida.cambio():
                    if salida:
                        salida.cerrar()
                    salida = None
                    salida = Salida()
                ahora = time.monotonic()
                if salida.nivel() > 0.001:
                    sono = ahora
                    self.seguimiento.mirar(MUSICA.leer() or lector.leer(), ahora)
                elif ahora - sono > DESCANSO:
                    lector.cerrar()
                time.sleep(CADA)
            except OSError:  # sin parlantes ni audífonos
                salida = None
                time.sleep(30)
            except Exception:
                logging.exception("Gustos")
                salida = None
                time.sleep(60)


OYENTE = Oyente()
