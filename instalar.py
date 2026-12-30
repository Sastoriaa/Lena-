"""Deja a Lena como una app de Windows: su programa en un sitio fijo, su icono y sus accesos. En Linux lo hace linux/instalar.sh.

Se puede repetir, y así se actualiza. Lo que sabe de su dueño está aparte, en ~/.lena, y no se toca.
"""

import shutil
import socket
import sys
from pathlib import Path

import nuclear
from comun import escribir_json, leer_json
from herramientas import BASE, DATOS
from servidor import PUERTO

SITIO = DATOS / "programa"
VA = ("windows", "linux", "pruebas", "web", "calculadora", "tocadiscos", "nuclear-lena", "pear-lena", "requirements.txt", "vocabulario.txt", "LEEME.md", "PENDIENTES.md")
PERSONAJE, PALABRAS = Path("web/personaje/lena.vrm"), Path("vocabulario.txt")
ACCESOS = {"Desktop": "", "Programs": "", "Startup": " --al-prender"}  # escritorio, menú Inicio y arranque


def copiar(sitio: Path = SITIO) -> None:
    """Arma la copia aparte y la cambia de una vez: si algo falla a medias, queda la de antes."""
    nueva, vieja = sitio.with_name(sitio.name + ".nueva"), sitio.with_name(sitio.name + ".vieja")
    for sobra in (nueva, vieja):
        shutil.rmtree(sobra, ignore_errors=True)
    nueva.mkdir(parents=True)
    for p in (*BASE.glob("*.py"), *BASE.glob("*.bat"), *(BASE / n for n in VA if (BASE / n).exists())):
        if p.is_dir():
            shutil.copytree(p, nueva / p.name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(p, nueva)
    if sitio.exists():
        # Lo que su dueño pudo cambiar ahí por su cuenta: el personaje y las palabras que agregó.
        suyo = sitio / PERSONAJE
        if suyo.exists() and suyo.stat().st_mtime > (nueva / PERSONAJE).stat().st_mtime:
            shutil.copy2(suyo, nueva / PERSONAJE)
        leer = lambda p: p.read_text(encoding="utf-8").splitlines()
        if (sitio / PALABRAS).exists() and (faltan := [x for x in leer(sitio / PALABRAS) if x.strip() and x not in leer(nueva / PALABRAS)]):
            with (nueva / PALABRAS).open("a", encoding="utf-8", newline="\n") as f:
                f.write("\n" + "\n".join(faltan) + "\n")
        sitio.rename(vieja)
    nueva.rename(sitio)
    shutil.rmtree(vieja, ignore_errors=True)


def conectar(hacia: Path = DATOS / "conectados") -> None:
    """Los programas conectados que trae Lena. Los que agregó esa persona se quedan, y uno que apagó sigue apagado."""
    for p in (BASE / "conectados").glob("*"):
        suyo = hacia / p.name
        if p.is_dir():
            shutil.copytree(p, suyo, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        elif p.suffix != ".json":
            shutil.copy2(p, suyo)
        else:
            apagado = leer_json(suyo, {"encendido": True})["encendido"] is False
            escribir_json(suyo, leer_json(p, {}) | ({"encendido": False} if apagado else {}))


def poner_accesos(sitio: Path = SITIO) -> list[Path]:
    from win32com.client import Dispatch
    windows, puestos = Dispatch("WScript.Shell"), []
    for carpeta, orden in ACCESOS.items():
        donde = Path(windows.SpecialFolders(carpeta)) / "Lena.lnk"
        acceso = windows.CreateShortcut(str(donde))
        acceso.TargetPath = str(DATOS / "venv/Scripts/pythonw.exe")
        acceso.Arguments = f'"{sitio / "lena.py"}"{orden}'
        acceso.WorkingDirectory = str(DATOS)  # no la del programa: así se puede actualizar
        acceso.IconLocation = f"{sitio / 'web/lena.ico'},0"
        acceso.Description = "Lena, tu asistente de voz"
        acceso.Save()
        puestos.append(donde)
    return puestos


def poner_acceso_de_nuclear(sitio: Path = SITIO) -> Path | None:
    """El del menú Inicio pasa por Lena: si ella lo tiene abierto donde no se ve, abrirlo otra vez no haría nada."""
    from win32com.client import Dispatch

    windows = Dispatch("WScript.Shell")
    donde = Path(windows.SpecialFolders("Programs")) / "Nuclear.lnk"
    if not nuclear.se_puede() or not donde.exists():
        return None
    acceso = windows.CreateShortcut(str(donde))
    acceso.TargetPath, acceso.Arguments = str(DATOS / "venv/Scripts/pythonw.exe"), f'-X utf8 "{sitio / "nuclear.py"}"'
    acceso.WorkingDirectory, acceso.IconLocation = str(DATOS), f"{nuclear.EXE},0"
    acceso.Save()
    return donde


def main() -> None:
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", PUERTO)) == 0:
            sys.exit("Lena esta abierta. Cierrala desde su icono, junto al reloj, y vuelve a intentarlo.")
    if BASE != SITIO:
        copiar()
    conectar()
    print("Lista en", SITIO)
    for p in (*poner_accesos(), poner_acceso_de_nuclear()):
        if p:
            print("Acceso:", p)


if __name__ == "__main__":
    main()
