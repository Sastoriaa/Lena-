"""Lo que se está descargando: lo lleva en brazos mientras baja, y avisa cuando queda.

Solo mira qué archivos hay en la carpeta de descargas y si crecen. No los abre, ni se conecta al navegador.
"""

import contextlib
import os
from pathlib import Path

A_MEDIAS = {".part", ".crdownload", ".opdownload", ".download"}  # Zen y Firefox, Chrome y Edge, Opera, Safari
TARDA = 6     # segundos: lo que baja antes no da tiempo ni de alzarlo
QUIETA = 60   # sin crecer: está en pausa, o quedó abandonada


class Bajadas:
    def __init__(self, carpeta: Path):
        self.carpeta = carpeta
        self.enteros: set[Path] | None = None
        self.van: dict[Path, list[float]] = {}  # cada una: cuánto lleva, desde cuándo se vio y cuándo creció

    def mirar(self, ahora: float) -> tuple[bool, list[Path]]:
        """Si hay algo bajando, y lo que acaba de terminar."""
        enteros, a_medias = set(), []
        with contextlib.suppress(OSError):
            with os.scandir(self.carpeta) as hay:
                for e in hay:
                    if Path(e.name).suffix.lower() in A_MEDIAS:
                        a_medias.append(Path(e.path))
                    elif e.is_file() and e.stat().st_size:  # Zen reserva el nombre con un archivo vacío
                        enteros.add(Path(e.path))
        se_fueron = [van for p, van in self.van.items() if p not in a_medias and van[2] and ahora - van[1] >= TARDA]
        nuevos = sorted(enteros - self.enteros) if se_fueron and self.enteros is not None else []
        for p in a_medias:
            tamano = 0
            with contextlib.suppress(OSError):
                tamano = os.stat(p).st_size  # la carpeta no pone al día el tamaño mientras se escribe
            van = self.van.setdefault(p, [tamano, ahora, 0.0])
            if tamano != van[0]:
                van[0], van[2] = tamano, ahora
        self.van = {p: van for p, van in self.van.items() if p in a_medias}
        self.enteros = enteros
        return any(van[2] and ahora - van[2] < QUIETA and ahora - van[1] >= TARDA for van in self.van.values()), nuevos
