"""Señala un botón o una casilla por su tipo y su nombre: el número que hoy es e12, mañana es otro.

`cosas` es lo que hay a la vista, en orden: (número, tipo, nombre). Lo usan los programas que se manejan mirando sus botones,
para poder repetir otro día lo que se hizo hoy.
"""

import re

_NUMERO = re.compile(r"@?(?:[\w-]+:)?(e\d+)")
_ASI = re.compile(r"([\w -]+?) «(.*)»(?: (\d+) de (\d+))?", re.S)


def numero(cual: str) -> str:
    """El e12, si lo señalaron así; si no, nada."""
    return m[1] if (m := _NUMERO.fullmatch(cual.strip())) else ""


def decir(cosas: list[tuple[str, str, str]], ref: str) -> str:
    """«button «Guardar»», o nada si otro día no habría cómo saber cuál era."""
    tipo, nombre = next((t, n) for r, t, n in cosas if r == ref)
    iguales = [r for r, t, n in cosas if (t, n) == (tipo, nombre)]
    if len(iguales) == 1:
        return f"{tipo} «{nombre}»"
    return f"{tipo} «{nombre}» {iguales.index(ref) + 1} de {len(iguales)}" if nombre else ""


def hallar(cosas: list[tuple[str, str, str]], cual: str) -> str:
    """El número que tiene ahora. Si hay más o menos de los que había, no adivina: el segundo de cinco ya no es el mismo."""
    if not (m := _ASI.fullmatch(cual.strip())):
        raise LookupError(f"«{cual}» no es un número, como e12.")
    iguales = [r for r, t, n in cosas if (t, n) == (m[1], m[2])]
    if not iguales:
        raise LookupError(f"No encuentro {cual}.")
    if len(iguales) != int(m[4] or 1):
        raise LookupError(f"Antes había {m[4] or 1} que se llamaban «{m[2]}» y ahora hay {len(iguales)}.")
    return iguales[int(m[3] or 1) - 1]
