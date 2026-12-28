"""El celular, por KDE Connect: hacerlo sonar, pasarle archivos y texto, ver sus notificaciones. celular.py <acción> [datos]"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

FALTA = ("KDE Connect no está instalado en este PC. Se instala desde la Microsoft Store (buscar «KDE Connect», de KDE e.V.) y en el celular desde Google Play; con los dos en el mismo wifi, "
         "se abre en los dos y se acepta emparejar. Es una sola vez, y lo hace él.")
_OCULTO = {"stdin": subprocess.DEVNULL, "capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "creationflags": 0x08000000 if os.name == "nt" else 0}


def programa() -> str:
    if hallado := shutil.which("kdeconnect-cli"):
        return hallado
    if os.name == "nt":
        for base in filter(None, (os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA") and os.environ["LOCALAPPDATA"] + "/Programs")):
            if (p := Path(base) / "KDE Connect/bin/kdeconnect-cli.exe").exists():
                return str(p)
        r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", "(Get-AppxPackage *KDEConnect* | Select-Object -First 1).InstallLocation"], timeout=30, **_OCULTO)
        if (sitio := r.stdout.strip()) and (p := Path(sitio) / "bin/kdeconnect-cli.exe").exists():
            return str(p)
    raise SystemExit(FALTA)


def correr(*orden: str) -> str:
    try:
        r = subprocess.run([programa(), *orden], timeout=40, **_OCULTO)
    except subprocess.TimeoutExpired:
        raise SystemExit("KDE Connect no contesta. Que lo abra una vez en el PC.") from None
    except PermissionError:
        raise SystemExit("Windows no deja usar el KDE Connect de la tienda desde otro programa. Sirve el instalador de kdeconnect.kde.org.") from None
    if r.returncode:
        raise SystemExit(f"KDE Connect dijo: {(r.stderr or r.stdout).strip()[-400:] or r.returncode}")
    return r.stdout.strip()


def equipo() -> str:
    hay = correr("--list-available", "--id-only").split()
    if not hay:
        raise SystemExit("El celular no aparece. Tiene que estar en el mismo wifi, con KDE Connect abierto y emparejado con este PC.")
    return hay[0]


def main(que: str, *d: str) -> str:
    if que == "estado":
        correr("--refresh")
        return correr("--list-devices") or "No ve ningún celular. Los dos tienen que estar en el mismo wifi y con KDE Connect abierto."
    e = ["--device", equipo()]
    if que == "sonar":
        correr(*e, "--ring")
        return "Está sonando."
    if que == "archivo":
        correr(*e, "--share", str(Path(d[0]).resolve()))
        return "Enviado al celular; queda en sus descargas."
    if que == "texto":
        correr(*e, *(("--share", d[0]) if d[0].startswith(("http://", "https://")) else ("--share-text", d[0])))
        return "Enviado al celular."
    if que == "portapapeles":
        correr(*e, "--send-clipboard")
        return "Lo copiado en el PC ya está en el celular."
    if que == "notificaciones":
        return correr(*e, "--list-notifications") or "No tiene notificaciones."
    if que == "sms":
        correr(*e, "--send-sms", d[1], "--destination", d[0])
        return "Mensaje de texto enviado."
    raise SystemExit("No sé hacer eso.")


if __name__ == "__main__":
    print(main(*sys.argv[1:]))
