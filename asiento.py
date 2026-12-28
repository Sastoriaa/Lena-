"""Dónde se puede sentar: el borde de arriba de una ventana, si se ve y cabe."""

from typing import NamedTuple

ALCANCE = 40  # a cuántos píxeles del borde ya se engancha
ORILLA = 40   # y cuánto borde tiene que quedar a cada lado


class Marco(NamedTuple):
    ventana: int
    izquierda: float
    arriba: float
    derecha: float
    abajo: float


def _se_ve(marcos: list[Marco], i: int, x: float) -> bool:
    """Que ninguna de las de delante tape ese punto de su borde de arriba."""
    m = marcos[i]
    return not any(o.izquierda <= x <= o.derecha and o.arriba < m.arriba <= o.abajo for o in marcos[:i])


def elegir(marcos: list[Marco], x: float, y: float, techo: float) -> Marco | None:
    """La ventana en cuyo borde de arriba caería sentada, si ese borde se ve y cabe sin salirse de la pantalla."""
    for i, m in enumerate(marcos):
        if abs(y - m.arriba) <= ALCANCE and m.izquierda + ORILLA <= x <= m.derecha - ORILLA and m.arriba >= techo and \
                _se_ve(marcos, i, x):
            return m
    return None


def tapado(marcos: list[Marco], ventana: int, x: float) -> bool:
    """Si otra ventana tapa el borde de arriba de esa en el punto donde está sentada."""
    i = next((i for i, m in enumerate(marcos) if m.ventana == ventana), None)
    return i is not None and not _se_ve(marcos, i, x)
