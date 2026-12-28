"""Lo que tiene nombre dentro de una ventana, se use Windows o Linux."""

from typing import NamedTuple

BOTON, CAMPO, CELDA, TITULO = 50000, 50004, 50029, 50020
# Botón, casilla, lista desplegable, campo, enlace, elemento de lista o de menú, opción, pestaña, de árbol y botón doble.
PULSABLES = {50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50019, 50024, 50031}


class Cosa(NamedTuple):
    nombre: str
    tipo: int  # los números son los que usa Windows; en Linux se traducen a estos
    x: int
    y: int
