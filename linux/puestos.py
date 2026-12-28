"""Qué tiene abierto cada ventana y dónde está, para poder dejarla otra vez igual. En Hyprland."""

import contextlib
import shlex
from pathlib import Path

import psutil

import bordes
import botones
import hyprland
import sistema
from comun import Rechazada

NAVEGADORES = {"zen", "zen-browser", "zen-bin", "firefox"}


def donde(ventana: int) -> list[int]:
    """Si flota, su espacio, y su sitio."""
    c = hyprland.cliente(ventana)
    return [int(c["floating"]), c["workspace"]["name"], *c["at"], *c["size"]] if c else [0, "", 0, 0, 0, 0]


def poner(ventana: int, sitio: list[int]) -> None:
    flota, espacio, x, y, ancho, alto = sitio
    cual = hyprland.cual(ventana)
    ordenes = [f"hl.dsp.window.move({{ workspace = {hyprland.texto(espacio)}, follow = false, {cual} }})"] if espacio else []
    if flota:
        ordenes += [f'hl.dsp.window.float({{ action = "set", {cual} }})', f"hl.dsp.window.resize({{ x = {ancho}, y = {alto}, {cual} }})",
                    f"hl.dsp.window.move({{ x = {x}, y = {y}, {cual} }})"]
    if ordenes:
        hyprland.hacer(*ordenes)


def mirar() -> tuple[list[dict], list[str]]:
    puestos, dudas = [], []
    for c in sorted(hyprland.clientes(), key=lambda c: c["focusHistoryID"]):
        v, programa = c["id"], hyprland.nombre_de(c)
        if hyprland.es_mia(c) or bordes.juego(v):
            continue
        comun = {"v": v, "sitio": donde(v), "programa": programa}
        if programa in NAVEGADORES:
            if "private" in c["title"].lower() or "privada" in c["title"].lower():
                continue
            direccion = ""
            with contextlib.suppress(Rechazada):
                direccion = botones.pagina_web(v)[1]  # aquí solo se sabe la que tiene a la vista
            if direccion.startswith(("http://", "https://", "file:///")):
                puestos.append({**comun, "tipo": "paginas", "abre": [direccion]})
            else:
                dudas.append(programa)
            continue
        try:
            orden = psutil.Process(c["pid"]).cmdline()
        except psutil.Error:
            continue
        rutas = [a for a in orden[1:] if a.startswith("/") and Path(a).exists()]
        if rutas:
            puestos.append({**comun, "tipo": "carpeta" if Path(rutas[0]).is_dir() else "archivo", "abre": rutas[:1]})
        elif orden:
            puestos.append({**comun, "tipo": "programa", "abre": [shlex.join(orden)]})
    return puestos, dudas


def abrir_programa(cual: str) -> None:
    sistema.lanzar(*shlex.split(cual))
