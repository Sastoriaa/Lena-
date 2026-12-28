"""El diario de entrenos: qué hizo, cuánto duró y con cuánto peso. entrenos.py <acción> [datos]. Todo en ~/.lena/entrenos.json."""

import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ARCHIVO = Path.home() / ".lena/entrenos.json"
SERIE = re.compile(r"^(?P<que>.+?)[\s:,]+(?P<series>\d+)\s*(?:x|por|series de)\s*(?P<reps>\d+)(?:\s*(?:con|a|de|x|@)?\s*(?P<peso>\d+(?:[.,]\d+)?)\s*(?P<libras>lb|lbs|libras)?\s*(?:kg|kilos?)?)?\s*$", re.I)
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def simple(t: str) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(c)).split())


def leer() -> list[dict]:
    try:
        return json.loads(ARCHIVO.read_text(encoding="utf-8"))["entrenos"]
    except FileNotFoundError:
        return []


def guardar(todos: list[dict]) -> None:
    ARCHIVO.parent.mkdir(parents=True, exist_ok=True)
    nuevo = ARCHIVO.with_suffix(".nuevo")
    nuevo.write_text(json.dumps({"entrenos": sorted(todos, key=lambda e: e["dia"])}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(nuevo, ARCHIVO)


def el_dia(texto: str) -> date:
    t, hoy = simple(texto), date.today()
    if t in ("", "hoy"):
        return hoy
    if t in ("ayer", "anteayer"):
        return hoy - timedelta(days=1 if t == "ayer" else 2)
    nombres = [simple(d) for d in DIAS]
    if t in nombres:
        return hoy - timedelta(days=(hoy.weekday() - nombres.index(t)) % 7)
    try:
        d = date.fromisoformat(t)
    except ValueError:
        raise SystemExit("El día va como hoy, ayer, lunes… o 2026-12-28.") from None
    if d > hoy:
        raise SystemExit("Ese día todavía no llega.")
    return d


def dice_dia(d: str) -> str:
    x = date.fromisoformat(d)
    hace = (date.today() - x).days
    return {0: "hoy", 1: "ayer"}.get(hace, f"el {DIAS[x.weekday()]}" if hace < 7 else f"el {x.day}/{x.month}")


def kilos(n: float) -> str:
    return f"{n:g} kg".replace(".", ",")


def dice(e: dict) -> str:
    """«3x8 con 60 kg»"""
    return f"{e['series']}x{e['reps']}" + (f" con {kilos(e['peso'])}" if e.get("peso") else "")


def tope(e: dict) -> float:
    """Lo que levantaría una sola vez, según la cuenta de Epley: sirve para comparar 3x8 con 5x5."""
    return e.get("peso", 0) * (1 + e["reps"] / 30)


def iguales(a: str, b: str) -> bool:
    a, b = simple(a), simple(b)
    return a == b or a in b or b in a


def anotar(que: str, minutos: str, ejercicios: str, nota: str, dia: str) -> str:
    todos, d = leer(), el_dia(dia).isoformat()
    hechos = []
    for x in filter(None, (p.strip() for p in re.split(r"[;\n]", ejercicios))):
        if not (m := SERIE.match(x)):
            raise SystemExit(f"No entendí «{x}». Cada ejercicio va como «press de banca 3x8 60», separados por punto y coma.")
        peso = float((m["peso"] or "0").replace(",", "."))
        hechos.append({"que": m["que"].strip(), "series": int(m["series"]), "reps": int(m["reps"]), "peso": round(peso * 0.4536, 1) if m["libras"] else peso})
    antes = {id(h): [e for t in todos for e in t["ejercicios"] if iguales(e["que"], h["que"])] for h in hechos}
    mejores = [f"{h['que']}, {dice(h)}" for h in hechos if h["peso"] and antes[id(h)] and tope(h) > max(map(tope, antes[id(h)])) + 0.01]
    todos.append({"dia": d, "que": que.strip() or "entreno", "minutos": round(float(minutos)), "ejercicios": hechos, "nota": nota.strip()})
    guardar(todos)
    lunes = date.fromisoformat(d) - timedelta(days=date.fromisoformat(d).weekday())
    van = len({t["dia"] for t in todos if lunes.isoformat() <= t["dia"] <= (lunes + timedelta(days=6)).isoformat()})
    return f"Anotado {dice_dia(d)}: {que}." + (f" Marca nueva en {'; '.join(mejores)}." if mejores else "") + (f" Van {van} días esta semana." if van > 1 and lunes <= date.today() <= lunes + timedelta(days=6) else "")


def ver(cuantos: str) -> str:
    desde = (date.today() - timedelta(days=int(float(cuantos)) - 1)).isoformat()
    hay = [e for e in leer() if e["dia"] >= desde]
    if not hay:
        return "No hay entrenos anotados en esos días."
    por, minutos = defaultdict(int), sum(e["minutos"] for e in hay)
    for e in hay:
        por[e["que"]] += 1
    cabeza = f"{len({e['dia'] for e in hay})} días entrenados" + (f", {minutos // 60} h {minutos % 60:02d} min" if minutos else "") + ": " + ", ".join(f"{k} {n}" for k, n in sorted(por.items(), key=lambda x: -x[1])) + "."
    return cabeza + "\n" + "\n".join(f"- {dice_dia(e['dia'])}, {e['que']}" + (f", {e['minutos']} min" if e["minutos"] else "") + (": " + "; ".join(f"{x['que']} {dice(x)}" for x in e["ejercicios"]) if e["ejercicios"] else "")
                                         + (f" ({e['nota']})" if e["nota"] else "") for e in hay[-15:])


def progreso(ejercicio: str) -> str:
    hay = [(e["dia"], x) for e in leer() for x in e["ejercicios"] if iguales(x["que"], ejercicio)]
    if not hay:
        nombres = sorted({x["que"] for e in leer() for x in e["ejercicios"]})
        return f"No hay nada anotado de «{ejercicio}»." + (f" Tiene: {', '.join(nombres)}." if nombres else "")
    d, u = hay[-1]
    lineas = [f"La última vez, {dice_dia(d)}: {dice(u)}."]
    if u["peso"]:
        dm, mejor = max(hay, key=lambda x: tope(x[1]))
        lineas.append(f"Su mejor marca: {dice(mejor)}, {dice_dia(dm)}; a una sola repetición serían unos {kilos(round(tope(mejor)))}.")
    if len(hay) > 1:
        lineas.append("Antes: " + ", ".join(f"{dice_dia(d)} {dice(x)}" for d, x in hay[-7:-1]) + ".")
    return " ".join(lineas)


def borrar_ultimo() -> str:
    archivo = json.loads(ARCHIVO.read_text(encoding="utf-8"))["entrenos"] if ARCHIVO.exists() else []
    if not archivo:
        return "No hay nada anotado."
    e = archivo.pop()
    guardar(archivo)
    return f"Quité {e['que']}, de {dice_dia(e['dia'])}."


if __name__ == "__main__":
    print({"anotar": anotar, "ver": ver, "progreso": progreso, "borrar_ultimo": borrar_ultimo}[sys.argv[1]](*sys.argv[2:]))
