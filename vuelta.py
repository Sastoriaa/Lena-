"""«Deshaz eso»: lo que hizo hace poco con archivos, volumen, ventanas y recordatorios, y cómo dejarlo como estaba.

Cada acción anota aquí cómo se devuelve. Lo que no tiene vuelta, como un mensaje enviado, también queda anotado: así «deshaz
eso» nunca deshace otra cosa más vieja sin avisar.
"""

import contextlib
import shutil
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable, NamedTuple

import sistema
from comun import Rechazada

VIGENCIA = 2 * 3600  # segundos: lo de hace más rato ya no es «eso»


class Paso(NamedTuple):
    que: str                          # lo que hizo, para nombrarlo: «mover foto.png»
    volver: Callable[[], str] | None  # lo deja como estaba y dice cómo quedó, o nada si se nota; None si no tiene vuelta
    cuando: float


_pasos: deque[Paso] = deque(maxlen=20)
_grupo = threading.local()


def anotar(que: str, volver: Callable[[], str] | None) -> None:
    grupo = getattr(_grupo, "pasos", None)
    (_pasos if grupo is None else grupo).append(Paso(que, volver, time.monotonic()))


def ultimo() -> Paso | None:
    return _pasos[-1] if _pasos else None


@contextlib.contextmanager
def juntos(que: str, al_volver: Callable[[], str] | None = None):
    """Lo que se haga adentro se deshace de una sola vez. Con `al_volver`, así y no paso por paso."""
    if getattr(_grupo, "pasos", None) is not None:  # ya hay uno por fuera
        yield
        return
    _grupo.pasos = pasos = []
    try:
        yield
    finally:
        _grupo.pasos = None
        if al_volver or pasos:
            anotar(que, al_volver or _todos(pasos))


def reunir(desde: Paso | None, que: str) -> None:
    """Lo que se hizo después de `desde` pasa a deshacerse de una sola vez."""
    pasos: list[Paso] = []
    while _pasos and _pasos[-1] is not desde:
        pasos.insert(0, _pasos.pop())
    if pasos:
        anotar(que, _todos(pasos))


def _todos(pasos: list[Paso]) -> Callable[[], str] | None:
    """Devuelve lo que tenga vuelta, de lo último a lo primero."""
    con_vuelta = [p for p in pasos if p.volver]

    def volver() -> str:
        dichos, fallos = [], []
        for p in reversed(con_vuelta):
            try:
                dichos.append(p.volver())
            except (Rechazada, OSError) as e:
                fallos.append(str(e))
        if fallos and not any(dichos):
            raise Rechazada(" ".join(dict.fromkeys(fallos)))
        dichos = [d for d in dichos if d]
        hecho = dichos[0] if len(dichos) == 1 else f"Devolví {len(dichos)} cosas a como estaban." if dichos else ""
        return " ".join(filter(None, [hecho, *dict.fromkeys(fallos)]))
    return volver if con_vuelta else None


def deshacer() -> str:
    """Lo último que hizo. Repetirlo sigue hacia atrás."""
    if not _pasos or time.monotonic() - _pasos[-1].cuando > VIGENCIA:
        raise Rechazada("No hay nada reciente que deshacer.")
    paso = _pasos.pop()
    if not paso.volver:
        raise Rechazada(f"Lo último fue {paso.que}, y eso no tiene vuelta atrás.")
    _grupo.pasos = []  # lo que haga para volver no cuenta como algo nuevo
    try:
        return paso.volver() or ""
    finally:
        _grupo.pasos = None


# ---------- Archivos ----------

def huella(p: Path) -> tuple[int, int] | None:
    return ((s := p.stat()).st_mtime_ns, s.st_size) if p.is_file() else None


def creado(*rutas: Path) -> Callable[[], str]:
    """Lo que hizo aparecer se va a la papelera, si nadie lo ha cambiado después."""
    huellas = {p: huella(p) for p in rutas}

    def volver() -> str:
        for p, h in huellas.items():
            if not p.exists():
                raise Rechazada(f"{p.name} ya no está ahí.")
            if huella(p) != h:
                raise Rechazada(f"{p.name} cambió después, así que lo dejo donde está.")
        for p in huellas:
            sistema.a_la_papelera(p)
        return f"{next(iter(huellas)).name} quedó en la papelera." if len(huellas) == 1 else f"Los {len(huellas)} quedaron en la papelera."
    return volver


def carpeta_creada(p: Path) -> Callable[[], str]:
    def volver() -> str:
        try:
            p.rmdir()  # solo si sigue vacía
        except FileNotFoundError:
            raise Rechazada(f"La carpeta {p.name} ya no está.") from None
        except OSError:
            raise Rechazada(f"La carpeta {p.name} ya tiene cosas adentro, así que la dejo.") from None
        return f"Quité la carpeta {p.name}."
    return volver


def movido(antes: Path, ahora: Path) -> Callable[[], str]:
    def volver() -> str:
        if not ahora.exists():
            raise Rechazada(f"{ahora.name} ya no está donde lo dejé.")
        if antes.exists():
            raise Rechazada(f"Ya hay otro {antes.name} en su sitio de antes, y no lo voy a reemplazar.")
        antes.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(ahora, antes)
        return f"{antes.name} volvió a {antes.parent.name}." if antes.parent != ahora.parent else f"Se llama otra vez {antes.name}."
    return volver


def borrado(p: Path) -> Callable[[], str]:
    def volver() -> str:
        if p.exists():
            raise Rechazada(f"Ya hay otro {p.name} en su sitio, y no lo voy a reemplazar.")
        if not sistema.de_la_papelera(p):
            raise Rechazada(f"No encontré {p.name} en la papelera.")
        return f"Saqué {p.name} de la papelera."
    return volver
