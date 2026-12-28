"""Arke, el explorador de archivos, por su conexión JSON: explorador.py abrir <ruta> [--aparte] | marcado"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

PROGRAMA = Path.home() / ".lena/programas/Arke/Arke.exe"


def pedir(**que) -> dict:
    r = subprocess.run([PROGRAMA, "--api", "-"], input=json.dumps({"v": 1} | que), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40, creationflags=0x08000000)
    try:
        d = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        sys.exit(f"Arke no respondió. {r.stderr[-300:]}")
    if r.returncode or d.get("ok") is False or "error" in d:
        sys.exit(f"Arke no pudo: {json.dumps(d.get('error', d), ensure_ascii=False)[:300]}")
    return d


def abrir(ruta: Path, aparte: bool) -> None:
    carpeta = ruta if ruta.is_dir() else ruta.parent
    if not ventanas():  # con la conexión se quedaría esperando a que Arke se cierre: la primera vez se abre suelto
        subprocess.Popen([PROGRAMA, str(carpeta)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        for _ in range(40):
            time.sleep(0.5)
            if ventanas():
                break
        else:
            sys.exit("Arke no terminó de abrir.")
        aparte = False
    if not ruta.is_dir():
        pedir(cmd="open", path=str(carpeta), new_tab=aparte, select=[ruta.name])
    else:
        pedir(cmd="open", path=str(carpeta), new_tab=aparte)


def ventanas() -> list:
    return pedir(cmd="state").get("windows", [])


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("orden", choices=("abrir", "marcado"))
    p.add_argument("ruta", nargs="?", type=Path)
    p.add_argument("--aparte", action="store_true")
    a = p.parse_args()
    if a.orden == "abrir":
        abrir(a.ruta, a.aparte)
        return print("Abierto.")
    hay = ventanas()
    print(json.dumps(hay, ensure_ascii=False)[:15_000] if hay else "Arke no está abierto.")


if __name__ == "__main__":
    main()
