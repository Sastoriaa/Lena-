"""Qué canción suena, según playerctl."""

import shutil
from urllib.parse import unquote, urlsplit

from comun import correr

_DATOS = "\t".join("{{%s}}" % d for d in ("status", "title", "artist", "mpris:length", "mpris:artUrl"))


def _cuadrada(caratula: str) -> bool:
    if urlsplit(caratula).scheme != "file":
        return "googleusercontent.com" in caratula  # las de los discos; las de los videos están en ytimg.com
    from PySide6.QtGui import QImageReader

    medida = QImageReader(unquote(urlsplit(caratula).path)).size()
    return medida.width() > 0 and abs(medida.width() - medida.height()) <= 0.03 * medida.width()


class Lector:
    def leer(self) -> dict | None:
        """{"titulo", "artista", "cuadrada", "duracion"}, o None si no suena nada con nombre."""
        if not shutil.which("playerctl"):
            return None
        suenan = [c for linea in correr(["playerctl", "-a", "metadata", "--format", _DATOS], 5)[1].splitlines()
                  if len(c := linea.split("\t")) == 5 and c[0] == "Playing" and c[1]]
        if not suenan:
            return None
        _, titulo, artista, largo, caratula = next((c for c in suenan if c[2]), suenan[0])
        return {"titulo": titulo, "artista": artista, "cuadrada": _cuadrada(caratula), "duracion": int(largo or 0) // 1_000_000}

    def cerrar(self) -> None:
        pass
