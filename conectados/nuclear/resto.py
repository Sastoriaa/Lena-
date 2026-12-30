"""Lo demás que sabe hacer Nuclear, por su puerta para asistentes. Lo de borrar va aparte, para que Lena pregunte antes."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path.home() / ".lena/programa"))
from comun import Rechazada  # noqa: E402
from nuclear import Nuclear  # noqa: E402

NUCLEAR = Nuclear()

PARTES = {"Queue", "Playback", "Favorites", "Playlists", "History", "Lyrics", "Metadata", "Dashboard", "Navigation"}  # las demás abren programas o páginas
LEE, BORRA = re.compile(r"get|is|has|list|search|find|fetch"), re.compile(r"delete|remove|clear|reset")
SOBRA = {"stream", "streamCandidates", "artwork", "thumbnail"}  # direcciones largas, y la del sonido trae la del PC


def limpio(x):
    if isinstance(x, dict):
        return {k: limpio(v) for k, v in x.items() if k not in SOBRA}
    return [limpio(v) for v in x[:100]] if isinstance(x, list) else x


def main(accion: str, cual: str, datos: str = "{}") -> str:
    parte, _, metodo = cual.partition(".")
    if parte not in PARTES:
        raise Rechazada(f"Esa parte no se usa desde aquí. Están: {', '.join(sorted(PARTES))}.")
    NUCLEAR.abrir()
    if accion == "que":
        return NUCLEAR.preguntar("list_methods", domain=parte)
    if accion == "como":
        return NUCLEAR.preguntar("method_details", method=cual)
    es = "borrar" if BORRA.match(metodo) else "mirar" if LEE.match(metodo) else "cambiar"
    if es != accion:
        raise Rechazada(f"{cual} va con la acción «{es}».")
    r = limpio(NUCLEAR.pedir(cual, 30, **json.loads(datos)))
    return r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)[:15000] if r is not None else "Hecho."


if __name__ == "__main__":
    try:
        print(main(*sys.argv[1:4]))
    except (Rechazada, ValueError) as e:
        sys.exit(str(e))
