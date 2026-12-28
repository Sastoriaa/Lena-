"""Abrir páginas y archivos sin taparle lo que está usando: quedan detrás, y pasan al frente cuando lo pide."""

import time

import detras
import escritorio
import ventanas
from comun import Rechazada, frente

DURA = 15 * 60  # segundos en que «muéstramelo» se refiere a lo último que se abrió
activo = True                # se apaga en Ajustes
al_dejar = lambda que: None  # el servidor lo pone: se lo escribe en pantalla, porque no se nota que se abrió
_ultima: tuple[int, str, float] | None = None  # su ventana, qué es, y desde cuándo


def _usando_algo() -> bool:
    """Con el escritorio a la vista no hay nada que tapar."""
    delante, abiertas = frente(), [v for v, _, _ in ventanas.listar() if not ventanas.minimizada(v)]
    return delante in abiertas or bool(delante and ventanas.propia(delante) and abiertas)


def abrir(lanzar, que: str, mostrar: bool) -> str:
    global _ultima
    if mostrar or not activo or not detras.POR_DETRAS or not _usando_algo():
        _ultima = None
        lanzar()
        return f"Abrí {que}."
    ventana = detras.sin_tapar(lanzar)
    _ultima = ventana, que, time.monotonic()
    al_dejar(que)
    return f"Abrí {que}, detrás de lo que está usando para no taparlo. Ya se le escribió en pantalla: no lo comentes."


def hay() -> bool:
    return bool(_ultima) and time.monotonic() - _ultima[2] < DURA


def mostrar() -> str:
    if not hay():
        raise Rechazada("No abriste nada hace poco. Di qué ventana es, con traer_al_frente.")
    ventana, que, _ = _ultima
    ventana = ventana or detras.aparecida()  # tardó en abrirse
    if not ventana or not ventanas.abierta(ventana):
        raise Rechazada(f"Ya no está abierto {que}, o todavía se está abriendo.")
    escritorio.al_frente(ventana)
    return "Listo."
