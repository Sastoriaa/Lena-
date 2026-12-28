"""Busca fotos por lo que muestran, con rclip: fotos.py <descripción o foto> [--carpeta c] [--cuantas n]. Todo pasa en este PC."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

AQUI = Path.home() / ".lena/programas/rclip"


def imagenes() -> Path:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
        return Path(os.path.expandvars(winreg.QueryValueEx(k, "My Pictures")[0]))


def main() -> None:
    if solo := sys.argv[1:] == ["--al-dia"]:  # buscar cualquier cosa mira antes las fotos nuevas
        sys.argv[1:] = ["photo", "--cuantas", "1"]
    p = argparse.ArgumentParser()
    p.add_argument("que")
    p.add_argument("--carpeta", type=Path)
    p.add_argument("--cuantas", type=int, default=8)
    a = p.parse_args()
    r = subprocess.run([AQUI / "rclip-x86_64-pc-windows-msvc/rclip.exe", a.que, "--json", "--top", str(max(1, min(a.cuantas, 30)))], cwd=a.carpeta or imagenes(), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, env=os.environ | {"RCLIP_DATADIR": str(AQUI / "datos")}, creationflags=0x08000000 | (0x4000 if solo else 0))
    if r.returncode:
        sys.exit(r.stderr[-800:])
    if solo:
        return print("Al día.")
    print("\n".join(f"{x['score']:.2f}  {x['filepath']}" for x in json.loads(r.stdout or "[]")) or "No hay fotos en esa carpeta.")


if __name__ == "__main__":
    main()
