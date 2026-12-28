"""Busca dentro de los documentos con Kensaku: contenido.py <texto> [--tipo pdf] [--desde 30d] [--cuantos n]

Su índice vive en `~/.lena/programas/Kensaku-app/data`. Después de cada búsqueda se pone al día por detrás, y el programa se cierra.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

PROGRAMAS = Path.home() / ".lena/programas"
BUSCA, INDEXA, DATOS = PROGRAMAS / "Kensaku/kensaku.exe", PROGRAMAS / "Kensaku-app/kensaku.exe", PROGRAMAS / "Kensaku-app/data"
SIN_VENTANA, AL_DIA = 0x08000000, 240  # segundos que se le dan para ponerse al día


def suyos() -> list:
    import psutil
    hay = []
    for p in psutil.process_iter(["exe"]):
        if p.info["exe"] and Path(p.info["exe"]) == INDEXA:
            hay.append(p)
    return hay


def al_dia() -> None:
    if suyos():
        return
    p = subprocess.Popen([INDEXA], cwd=INDEXA.parent, creationflags=SIN_VENTANA | 0x4000)  # con calma
    limite, quieto = time.monotonic() + AL_DIA, 0
    import psutil
    yo = psutil.Process(p.pid)
    while time.monotonic() < limite and quieto < 6 and p.poll() is None:
        quieto = quieto + 1 if yo.cpu_percent(5) < 2 else 0  # medio minuto sin trabajar: ya terminó
    p.terminate()


def main() -> None:
    if sys.argv[1:] == ["--al-dia"]:
        return al_dia()
    p = argparse.ArgumentParser()
    p.add_argument("texto")
    p.add_argument("--tipo")
    p.add_argument("--desde")
    p.add_argument("--cuantos", type=int, default=12)
    a = p.parse_args()
    orden = [BUSCA, "search", a.texto, "--json", "--limit", str(max(1, min(a.cuantos, 40)))] + (["--ext", a.tipo.strip(".")] if a.tipo else []) + (["--since", a.desde] if a.desde else [])
    for _ in range(4):
        r = subprocess.run(orden, capture_output=True, text=True, encoding="utf-8", errors="replace", env=os.environ | {"KENSAKU_DATA_DIR": str(DATOS)}, creationflags=SIN_VENTANA)
        if "locked" not in r.stderr:
            break
        time.sleep(2)  # está guardando lo nuevo
    if r.returncode:
        sys.exit("Está poniendo al día el índice: vuelve a intentarlo en un minuto." if "locked" in r.stderr else r.stderr[-500:])
    d = json.loads(r.stdout)
    for x in d if isinstance(d, list) else d.get("results", []):
        print(x["path"] + (f"\n    …{' '.join(x['snippet'].split())[:300]}…" if x.get("snippet") else ""))
        d = None
    if d is not None:
        print("No hay nada con eso. Si el archivo es de hoy, vuelve a buscar en un par de minutos.")
    subprocess.Popen([sys.executable, __file__, "--al-dia"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=SIN_VENTANA, close_fds=True)


if __name__ == "__main__":
    main()
