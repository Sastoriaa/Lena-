"""«Guarda esto como tesis», y otro día «abre lo de la tesis»: los mismos archivos, carpetas y páginas, cada ventana en su sitio.

Guarda dónde está cada cosa, no lo que dice. No entran las ventanas privadas del navegador ni los juegos.
"""

import re
import subprocess
import time
from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

import puestos
import sistema
import ventanas
import vuelta
from comun import DATOS, LINUX, Rechazada, escribir_json, leer_json, normalizar, traer_al_frente

ARCHIVO = DATOS / "mesas.json"
MAXIMO, VENTANAS = 30, 15
ESPERA = 7  # segundos a que aparezca cada ventana
_VACIAS = re.compile(r"^(?:(?:lo|el|la|los|las|mi|mis|de|del|trabajo|proyecto|que|estaba|haciendo|tenia|en|con)\s+)+")
_LLAMA = {"winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint"}
_QUE = {"archivo": ("archivo", "archivos"), "carpeta": ("carpeta", "carpetas"), "paginas": ("página", "páginas"), "programa": ("programa", "programas")}


def leer() -> dict[str, dict]:
    return leer_json(ARCHIVO, {"mesas": {}})["mesas"]


def _limpio(nombre: str) -> str:
    n = " ".join(re.sub(r"[^\w\s]", " ", nombre.lower()).split())[:50]
    return _VACIAS.sub("", n + " ").strip() or n


def cual(nombre: str) -> str | None:
    buscado, todas = normalizar(_limpio(nombre)), leer()
    if not buscado:
        return max(todas, key=lambda n: todas[n]["cuando"], default=None)
    mejor = max(todas, key=lambda n: SequenceMatcher(None, buscado, normalizar(n)).ratio(), default=None)
    return mejor if mejor and SequenceMatcher(None, buscado, normalizar(mejor)).ratio() >= 0.75 else None


def _cuenta(cosas: list[dict]) -> str:
    n = Counter()
    for c in cosas:
        n[c["tipo"]] += len(c["abre"])
    partes = [f"{n[t]} {_QUE[t][n[t] > 1]}" for t in _QUE if n[t]]
    return ", ".join(partes[:-1]) + " y " + partes[-1] if len(partes) > 1 else "".join(partes)


def guardar(nombre: str) -> str:
    nombre = _limpio(nombre)
    if not nombre:
        raise Rechazada("¿Con qué nombre lo guardo?")
    hay, dudas = puestos.mirar()
    vistas: set[str] = set()  # Zen puede tener las mismas pestañas en varias ventanas
    for c in hay:
        if c["tipo"] == "paginas":
            c["abre"] = [d for d in c["abre"] if d not in vistas]
            vistas |= set(c["abre"])
    hay = [c for c in hay if c["abre"]]
    if not hay:
        raise Rechazada("No hay nada abierto que pueda guardar.")
    todas = leer()
    nombre = next((n for n in todas if normalizar(n) == normalizar(nombre)), nombre)
    if nombre not in todas and len(todas) >= MAXIMO:
        raise Rechazada("Ya hay demasiados guardados. Pídele que olvide alguno.")
    antes = todas.get(nombre)
    todas[nombre] = {"cuando": datetime.now().isoformat(timespec="seconds"), "cosas": [{k: c[k] for k in ("tipo", "abre", "sitio", "programa")} for c in hay[:VENTANAS]]}
    escribir_json(ARCHIVO, {"mesas": todas})

    def volver() -> str:
        escribir_json(ARCHIVO, {"mesas": {n: m for n, m in leer().items() if n != nombre} | ({nombre: antes} if antes else {})})
        return f"«{nombre}» quedó como estaba antes."
    vuelta.anotar(f"guardar «{nombre}»", volver)
    otros = [p.removesuffix(".exe") for p in dict.fromkeys(dudas) if p not in puestos.NAVEGADORES]
    falta = f" Lo que tienes en {' y '.join(_LLAMA.get(p, p) for p in otros)} no entró, porque todavía no está guardado como archivo." if otros else ""
    falta += " Del navegador, hay páginas que no pude ver." if len(otros) < len(set(dudas)) else ""
    return f"{'Actualicé' if antes else 'Guardé'} «{nombre}»: {_cuenta(todas[nombre]['cosas'])}.{falta} Para volver se dice «abre lo de {nombre}»."


def _lanzar(cosa: dict, faltan: list[str]) -> None:
    if cosa["tipo"] == "paginas":
        if not sistema.ZEN:
            for d in faltan:
                sistema.abrir(d)
            return
        subprocess.Popen([*sistema.ZEN, "--new-window", faltan[0]], start_new_session=LINUX)
    elif cosa["tipo"] == "programa":
        puestos.abrir_programa(cosa["abre"][0])
    else:
        sistema.abrir(Path(cosa["abre"][0]))


def _nueva(habia: set[int], cosa: dict) -> int:
    """La que aparezca: primero, una del mismo programa."""
    limite = time.monotonic() + ESPERA
    while time.monotonic() < limite:
        nuevas = [(v, p) for v, _, p in ventanas.listar() if v not in habia]
        if suya := next((v for v, p in nuevas if p == cosa["programa"]), 0):
            time.sleep(0.4)  # que termine de acomodarse sola antes de moverla
            return suya
        if nuevas and time.monotonic() > limite - ESPERA / 2:
            return nuevas[0][0]
        time.sleep(0.15)
    return 0


def abrir(nombre: str) -> str:
    elegida = cual(nombre)
    if not elegida:
        guardadas = ", ".join(leer())
        raise Rechazada(f"No hay nada guardado con ese nombre. Hay: {guardadas}." if guardadas else "Todavía no hay nada guardado. Se guarda con «guarda lo que tengo abierto como tesis».")
    cosas, no_estan = leer()[elegida]["cosas"], []
    abiertas, _ = puestos.mirar()
    usadas: set[int] = set()

    def ya_esta(cosa: dict) -> dict | None:
        return next((a for a in abiertas if a["v"] not in usadas and a["tipo"] == cosa["tipo"]
                     and (set(a["abre"]) & set(cosa["abre"]) if cosa["tipo"] == "paginas" else a["abre"] == cosa["abre"])), None)
    delante = 0
    for cosa in reversed(cosas):  # de atrás hacia delante: así queda encima la que estaba encima
        if cosa["tipo"] in ("archivo", "carpeta") and not Path(cosa["abre"][0]).exists():
            no_estan.append(Path(cosa["abre"][0]).name)
            continue
        esta = ya_esta(cosa)
        faltan = [d for d in cosa["abre"] if not esta or d not in esta["abre"]]
        ventana = esta["v"] if esta else 0
        if not esta:
            habia = {v for v, _, _ in ventanas.listar()}
            try:
                _lanzar(cosa, faltan)
            except (OSError, Rechazada):
                no_estan.append(Path(cosa["abre"][0]).name)
                continue
            ventana, faltan = _nueva(habia, cosa), faltan[1:]
        if ventana:
            usadas.add(ventana)
            puestos.poner(ventana, cosa["sitio"])
            if not ventanas.minimizada(ventana):
                traer_al_frente(ventana)
                delante = ventana
        if cosa["tipo"] == "paginas" and faltan and sistema.ZEN:  # las demás, como pestañas de esa ventana
            habia = {v for v, _, _ in ventanas.listar()}
            subprocess.Popen([*sistema.ZEN, *(x for d in faltan for x in ("--new-tab", d))], start_new_session=LINUX)
            time.sleep(1.5)
            for v, _, p in ventanas.listar():  # según sus ajustes, Zen las abre en ventanas sueltas: que queden en el mismo sitio
                if v not in habia and p == cosa["programa"]:
                    usadas.add(v)
                    puestos.poner(v, cosa["sitio"])
    if delante and ventanas.abierta(delante):
        traer_al_frente(delante)
    return f"Abrí lo de {elegida}." + (f" Ya no existe: {', '.join(no_estan)}." if no_estan else "")


def mesa(accion: str, nombre: str) -> str:
    if accion == "guardar":
        return guardar(nombre)
    if accion == "abrir":
        return abrir(nombre)
    todas = leer()
    if accion == "ver":
        return "\n".join(f"{n}: {_cuenta(m['cosas'])}, guardado el {m['cuando'][:10]}" for n, m in sorted(todas.items(), key=lambda x: x[1]["cuando"], reverse=True)) \
            or "Todavía no hay nada guardado."
    elegida = cual(nombre) if nombre.strip() else None
    if not elegida:
        raise Rechazada(f"¿Cuál? Hay: {', '.join(todas)}." if todas else "Todavía no hay nada guardado.")
    antes = todas.pop(elegida)
    escribir_json(ARCHIVO, {"mesas": todas})

    def volver() -> str:
        escribir_json(ARCHIVO, {"mesas": leer() | {elegida: antes}})
        return f"«{elegida}» sigue guardado."
    vuelta.anotar(f"olvidar «{elegida}»", volver)
    return f"Olvidé «{elegida}». Los archivos siguen donde estaban."
