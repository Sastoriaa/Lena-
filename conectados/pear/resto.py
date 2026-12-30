"""Todo lo demás de su cuenta de YouTube Music, pedido por la página de Pear. Lo de borrar va aparte, para que Lena pregunte antes."""

import inspect
import json
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path.home() / ".lena/programa"), str(Path.home() / ".lena/programa/windows")]
import comun  # noqa: E402, F401
from comun import Rechazada  # noqa: E402
from pear import PEAR  # noqa: E402

LEE, BORRA = re.compile(r"get_|search"), re.compile(r"delete|remove|unsubscribe")
SOBRA = {"thumbnails", "thumbnail", "feedbackTokens", "trackingParams", "description"}
NO = {"upload_song", "get_account_info", "get_signatureTimestamp", "get_transcript", "as_mobile"}


def limpio(x):
    if isinstance(x, dict):
        return {k: limpio(v) for k, v in x.items() if k not in SOBRA and v not in (None, [], "")}
    return [limpio(v) for v in x[:100]] if isinstance(x, list) else x


def main(accion: str, cual: str = "", datos: str = "{}") -> str:
    PEAR.abrir()
    y = PEAR.biblioteca()
    hay = {n: f for n, f in inspect.getmembers(y, inspect.ismethod) if n[0] != "_" and n not in NO}
    if accion == "que":
        return "\n".join(f"{n}{inspect.signature(f)}" for n, f in hay.items())
    if cual not in hay:
        raise Rechazada(f"Eso no existe. Está: {', '.join(hay)}.")
    if accion == "como":
        return f"{cual}{inspect.signature(hay[cual])}\n{(inspect.getdoc(hay[cual]) or '')[:3000]}"
    es = "borrar" if BORRA.match(cual) else "mirar" if LEE.match(cual) else "cambiar"
    if es != accion:
        raise Rechazada(f"{cual} va con la acción «{es}».")
    r = limpio(PEAR._con_errores(cual, **json.loads(datos)))
    return r if isinstance(r, str) else json.dumps(r, ensure_ascii=False, default=str)[:15000] if r is not None else "Hecho."


if __name__ == "__main__":
    try:
        print(main(*sys.argv[1:4]))
    except (Rechazada, ValueError) as e:
        sys.exit(str(e))
