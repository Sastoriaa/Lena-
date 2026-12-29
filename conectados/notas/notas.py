"""Las notas de Obsidian, que son archivos de texto en una carpeta: notas.py buscar <texto> | leer <nota> | escribir <nota> <texto> | agregar <nota> <texto> | abrir [nota]"""

import json
import os
import re
import subprocess
import sys
import unicodedata
import urllib.parse
from pathlib import Path

PROGRAMA = Path(os.environ.get("LOCALAPPDATA", ""), "Programs/Obsidian/Obsidian.exe")


def la_boveda() -> Path | None:
    """La carpeta que esa persona abrió por última vez en Obsidian, si ya tiene una."""
    try:
        d = json.loads(Path(os.environ["APPDATA"], "obsidian/obsidian.json").read_text(encoding="utf-8"))
        suyas = sorted(d["vaults"].values(), key=lambda v: v.get("ts", 0), reverse=True)
        return next(Path(v["path"]) for v in suyas if Path(v["path"]).is_dir())
    except (OSError, ValueError, KeyError, StopIteration):
        return None


def boveda() -> Path:
    if b := la_boveda():
        return b
    subprocess.Popen([PROGRAMA], close_fds=True)
    sys.exit("Todavía no ha escogido la carpeta de sus notas. Le abrí Obsidian: tiene que crear una bóveda, y con eso ya queda.")


def llano(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(c))


def notas(b: Path) -> list[Path]:
    return [p for p in b.rglob("*.md") if not any(x.startswith(".") for x in p.relative_to(b).parts)]


def hallar(b: Path, nombre: str) -> Path | None:
    busca = llano(nombre.removesuffix(".md")).replace("\\", "/")
    todas = {p: llano(p.relative_to(b).with_suffix("").as_posix()) for p in notas(b)}
    return next((p for p, n in todas.items() if busca in (n, n.rsplit("/", 1)[-1])), None) or next((p for p, n in todas.items() if busca in n), None)


def nueva(b: Path, nombre: str) -> Path:
    partes = [re.sub(r'[<>:"|?*\x00-\x1f#^\[\]]', "", x).strip(" .") for x in re.split(r"[\\/]", nombre.removesuffix(".md"))]
    p = b.joinpath(*(x for x in partes if x))
    if p == b:
        sys.exit("Falta el nombre de la nota.")
    return p.with_name(p.name + ".md")


def main() -> None:
    orden, *resto = sys.argv[1:]
    b = boveda()
    if orden == "buscar":
        palabras, salen = llano(resto[0]).split(), []
        for p in notas(b):
            texto = p.read_text(encoding="utf-8", errors="replace")
            junto = llano(p.stem + "\n" + texto)
            if all(x in junto for x in palabras):
                linea = next((x.strip() for x in texto.splitlines() if palabras[0] in llano(x)), "")
                salen.append(f"{p.relative_to(b).with_suffix('').as_posix()}: {linea[:160]}")
        print("\n".join(salen[:25]) or "No hay notas con eso.")
    elif orden == "leer":
        p = hallar(b, resto[0]) or sys.exit("No hay una nota con ese nombre.")
        print(p.read_text(encoding="utf-8", errors="replace")[:40_000])
    elif orden == "escribir":
        p = nueva(b, resto[0])
        if p.exists():
            sys.exit("Ya hay una nota con ese nombre: usa agregar, u otro nombre.")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(resto[1].strip() + "\n", encoding="utf-8", newline="\n")
        print(f"Nota creada: {p.relative_to(b).as_posix()}")
    elif orden == "agregar":
        p = hallar(b, resto[0]) or sys.exit("No hay una nota con ese nombre.")
        antes = p.read_bytes()
        with p.open("a", encoding="utf-8", newline="\n") as f:
            f.write(("" if antes.endswith(b"\n") or not antes else "\n") + "\n" + resto[1].strip() + "\n")
        print(f"Agregado al final de {p.relative_to(b).as_posix()}.")
    elif orden == "abrir":
        p = hallar(b, resto[0]) if resto else None
        if resto and not p:
            sys.exit("No hay una nota con ese nombre.")
        subprocess.Popen([PROGRAMA, "obsidian://open?path=" + urllib.parse.quote(str(p or b), safe="")], close_fds=True)
        print("Se está abriendo.")


if __name__ == "__main__":
    main()
