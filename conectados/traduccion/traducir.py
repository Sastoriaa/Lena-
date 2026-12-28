"""Subtítulos traducidos de lo que suena en el PC, con LiveCaptions Translator encima de los subtítulos en vivo de Windows: traducir.py poner|quitar [idioma]"""

import json
import subprocess
import sys
import time
from pathlib import Path

import psutil

CARPETA = Path.home() / ".lena/programas/LiveCaptionsTranslator"
PROGRAMA = CARPETA / "LiveCaptionsTranslator.exe"
AJUSTES = CARPETA / "setting.json"


def abiertos(*nombres: str) -> list[psutil.Process]:
    return [p for p in psutil.process_iter(["name"]) if p.info["name"] in nombres]


def poner(idioma: str) -> str:
    try:
        ajustes = json.loads(AJUSTES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        ajustes = {}
    primera, cambia = not ajustes, ajustes.get("TargetLanguage") != idioma
    if abiertos(PROGRAMA.name):
        if not cambia:
            return "Ya estaba puesta."
        quitar()
    if cambia:
        AJUSTES.write_text(json.dumps(ajustes | {"TargetLanguage": idioma}, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.Popen([PROGRAMA], cwd=CARPETA, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    return "Puesta." + (" Como es la primera vez: Windows va a pedir permiso y a bajar el idioma que se va a oír; que elija ese idioma en el engranaje de los subtítulos y, en Posición, "
                        "«Superpuesto en la pantalla». El texto se manda al Traductor de Google, y lo traducido queda en un historial que se puede borrar en el programa." if primera else "")


def quitar() -> str:
    hay = abiertos(PROGRAMA.name)
    for p in hay:
        subprocess.run(["taskkill", "/PID", str(p.pid)], capture_output=True, creationflags=0x08000000)  # por las buenas: así deja bien los de Windows
    _, siguen = psutil.wait_procs(hay, 6)
    for p in siguen:
        p.kill()
    time.sleep(0.5)
    if hay:
        for p in abiertos("LiveCaptions.exe"):  # los puso él para traducir, y quedaría escondido y oyendo
            p.kill()
    return "Quitada." if hay else "No estaba puesta."


if __name__ == "__main__":
    print(poner(sys.argv[2]) if sys.argv[1] == "poner" else quitar())
