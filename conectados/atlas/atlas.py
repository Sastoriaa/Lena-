"""El atlas del cuerpo, por órdenes: busca una estructura y la muestra en el visor (`web/atlas.html`), que lee `orden.json`.

    atlas.py buscar <texto>
    atlas.py ver <estructura> [--alrededor organos,vasos | todo | nada] [--vista frente]
    atlas.py cambiar [--quitar <estructura o grupo>] [--poner <grupo>] [--vista atras]
"""

import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

DATOS = Path.home() / ".lena/programas/Atlas"
PAGINA = "http://127.0.0.1:8765/atlas.html"
GRUPOS = {"huesos": "huesos", "ligamentos": "articulaciones", "articulaciones": "articulaciones", "musculos": "musculos", "arterias": "vasos", "venas": "vasos", "vasos": "vasos",
          "nervios": "nervios", "linfatico": "linfatico", "ganglios": "linfatico", "organos": "visceras", "visceras": "visceras"}
NORMAL = ["huesos", "vasos", "nervios", "linfatico", "visceras"]
VISTAS = ("frente", "atras", "derecha", "izquierda", "arriba", "abajo")
_VACIAS = {"de", "del", "la", "el", "los", "las", "y", "musculo", "hueso", "a"}


def simple(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def palabras(t: str) -> list[str]:
    todas = re.findall(r"[a-z0-9]+", simple(t))
    return [p for p in todas if p not in _VACIAS] or todas


def cargar() -> list[dict]:
    try:
        return json.loads((DATOS / "indice.json").read_text(encoding="utf-8"))
    except OSError:
        sys.exit("El atlas no está en este PC.")


def parecidas(indice: list[dict], texto: str) -> list[tuple[float, str]]:
    """(qué tanto se parece, nombre en inglés): 1 es ese mismo."""
    pide, lado = palabras(re.sub(r"\b(izquierd|derech)[oa]\b", "", simple(texto))), None
    hay = {}
    for f in indice:
        for n in (f["es"], f["en"], f["la"]):
            tiene = palabras(n)
            acierta = sum(any(p == t or len(p) > 4 and t.startswith(p[:-1]) for t in tiene) for p in pide)
            if tiene and acierta == len(pide):
                hay[f["en"]] = max(hay.get(f["en"], 0), len(pide) / max(len(tiene), len(pide)))
    return sorted(((v, k) for k, v in hay.items()), key=lambda x: (-x[0], len(x[1])))


def cuales(indice: list[dict], texto: str) -> list[dict]:
    hay = parecidas(indice, texto)
    if not hay:
        sys.exit(f"No encontré «{texto}» en el atlas. Prueba con otro nombre, o en inglés, con buscar.")
    iguales = [k for v, k in hay if v == hay[0][0]]
    de = {f["de"] for f in indice if f["en"] in iguales}
    juntas = len(iguales) <= 4 and len(de) == 1  # las dos cabezas del bíceps, la hepática común y la propia
    if hay[0][0] < 1 and len(iguales) > 1 and not juntas:
        sys.exit(f"«{texto}» puede ser: {'; '.join(decir(indice, k) for _, k in hay[:8])}. Dilo más exacto.")
    lado = "izq" if re.search(r"izquierd[oa]", simple(texto)) else "der" if re.search(r"derech[oa]", simple(texto)) else ""
    son = [f for f in indice if f["en"] in (iguales if juntas else iguales[:1])]
    return [f for f in son if f["lado"] == lado] or son if lado else son


def decir(indice: list[dict], en: str) -> str:
    f = next(f for f in indice if f["en"] == en)
    return f["es"] or f["en"]


def ordenar(o: dict) -> None:
    nuevo = DATOS / "orden.nuevo"
    nuevo.write_text(json.dumps({**o, "cuando": time.time()}, ensure_ascii=False), encoding="utf-8")
    nuevo.replace(DATOS / "orden.json")


def ultima() -> dict:
    try:
        return json.loads((DATOS / "orden.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sys.exit("Todavía no hay nada en el atlas: usa ver primero.")


def abierto() -> bool:
    """Si la pestaña del atlas está a la vista en alguna ventana: entonces cambia sola y no se abre otra."""
    hallada = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def mirar(ventana, _):
        titulo = ctypes.create_unicode_buffer(300)
        ctypes.windll.user32.GetWindowTextW(ctypes.c_void_p(ventana), titulo, 300)
        if "Atlas de Lena" in titulo.value and ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(ventana)):
            hallada.append(ventana)
        return True
    ctypes.windll.user32.EnumWindows(mirar, None)
    return bool(hallada)


def abrir(pagina: str = PAGINA) -> None:
    zen = Path(os.environ.get("ProgramFiles", ""), "Zen Browser", "zen.exe")
    subprocess.Popen([zen, pagina]) if zen.is_file() else os.startfile(pagina)


def grupos(texto: str) -> list[str]:
    t = simple(texto)
    if t in ("todo", "todos"):
        return sorted(set(GRUPOS.values()))
    if t in ("nada", "ninguno"):
        return []
    son = [GRUPOS.get(x) for x in re.findall(r"[a-z]+", t) if x != "y"]
    if None in son:
        sys.exit(f"Los grupos son: {', '.join(GRUPOS)}; o todo, o nada.")
    return sorted(set(son))


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="orden", required=True)
    sub.add_parser("buscar").add_argument("texto")
    v = sub.add_parser("ver")
    v.add_argument("estructura")
    v.add_argument("--alrededor", default="")
    v.add_argument("--vista", choices=VISTAS, default="frente")
    v.add_argument("--sin-abrir", action="store_true")
    c = sub.add_parser("cambiar")
    c.add_argument("--quitar")
    c.add_argument("--poner")
    c.add_argument("--vista", choices=VISTAS)
    a, indice = p.parse_args(), cargar()
    if a.orden == "buscar":
        hay = parecidas(indice, a.texto)
        print("\n".join(f"{decir(indice, k)} ({k}), {next(f['de'] for f in indice if f['en'] == k)}" for _, k in hay[:20]) or "No está en el atlas.")
    elif a.orden == "ver":
        son = cuales(indice, a.estructura)
        alrededor = grupos(a.alrededor) if a.alrededor else NORMAL + ["musculos"] * (son[0]["de"] == "musculos")
        ordenar({"ver": [f["id"] for f in son], "quitar": [], "alrededor": alrededor, "vista": a.vista})
        if not a.sin_abrir and not abierto():
            abrir()
        print(f"Está viendo: {', '.join(dict.fromkeys(decir(indice, f['en']) for f in son))}, en naranja. Alrededor: {', '.join(alrededor) or 'nada'}.")
    else:
        o = ultima()
        if a.quitar and simple(a.quitar) in GRUPOS:
            o["alrededor"] = [x for x in o["alrededor"] if x != GRUPOS[simple(a.quitar)]]
        elif a.quitar:
            o["quitar"] += [f["id"] for f in cuales(indice, a.quitar)]
        if a.poner:
            o["alrededor"] = sorted({*o["alrededor"], *grupos(a.poner)})
        o["vista"] = a.vista or ""
        ordenar(o)
        print("Hecho.")


if __name__ == "__main__":
    main()
