"""Copias cifradas de lo que Lena sabe de ti, con Kopia: copias.py preparar | hacer | estado | versiones | recuperar [cual].

Van a una carpeta de OneDrive. La contraseña la escribe esa persona en una ventana y la guarda Windows; aquí nunca se lee ni se imprime.
"""

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DATOS = Path.home() / ".lena"
KOPIA = DATOS / "programas/Kopia/kopia.exe"
CONFIG = DATOS / "copias/repositorio.config"
SITIO = Path(os.environ.get("OneDrive") or Path.home()) / "Copias de Lena"
# Solo lo que no se puede volver a bajar. Las claves y las sesiones de sus cuentas no van, ni siquiera cifradas.
SE_COPIA = "/*\n!/*.json\n!/*.txt\n!/apuntes/\n!/charlas/\n!/conectados/\n!/frases/\n!/lecturas/\n!/respaldos/\n!/vgc/\n*.clave\n"
SIN_VENTANA = 0x08000000


def kopia(*orden, clave: str = "", segundos: int = 1500) -> str:
    entorno = os.environ | {"KOPIA_CONFIG_PATH": str(CONFIG), "KOPIA_CHECK_FOR_UPDATES": "false"} | ({"KOPIA_PASSWORD": clave} if clave else {})
    r = subprocess.run([KOPIA, *map(str, orden)], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                       env=entorno, creationflags=SIN_VENTANA, timeout=segundos)
    if r.returncode:
        raise SystemExit(f"Kopia no pudo: {(r.stderr or r.stdout).strip()[-600:]}")
    return r.stdout


def lista() -> bool:
    return CONFIG.is_file()


def conectar(clave: str) -> None:
    """Crea las copias, o vuelve a las que ya estaban en esa carpeta, por ejemplo en un PC nuevo."""
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    ya = (SITIO / "kopia.repository.f").exists()
    SITIO.mkdir(parents=True, exist_ok=True)
    kopia("repository", "connect" if ya else "create", "filesystem", "--path", SITIO, "--cache-directory", CONFIG.parent / "temporal", clave=clave)


def hacer() -> str:
    if not lista():
        raise SystemExit("Todavía no hay contraseña para las copias. Usa la acción preparar: se abre una ventana y la escribe él.")
    (DATOS / ".kopiaignore").write_text(SE_COPIA, encoding="utf-8", newline="\n")
    s = json.loads(kopia("snapshot", "create", DATOS, "--json"))
    if fallo := s["rootEntry"]["summ"].get("numFailed"):
        return f"La copia quedó, pero no se pudieron leer {fallo} archivos."
    return f"Copia hecha: {s['rootEntry']['summ']['files']} archivos, {s['rootEntry']['summ']['size'] / 1e6:.0f} MB."


def versiones() -> list[dict]:
    if not lista():
        raise SystemExit("Todavía no hay copias: falta que escriba la contraseña, con la acción preparar.")
    return json.loads(kopia("snapshot", "list", DATOS, "--json") or "[]") or []


def cuando(v: dict) -> str:
    return f"{datetime.fromisoformat(v['endTime'].replace('Z', '+00:00')).astimezone():%Y-%m-%d %H:%M}"


def estado() -> str:
    hay = versiones()
    pesa = sum(f.stat().st_size for f in SITIO.rglob("*") if f.is_file()) / 1e6
    return f"Hay {len(hay)} copias en {SITIO}, que ocupan {pesa:.0f} MB. La última es del {cuando(hay[-1])}." if hay else f"Está lista en {SITIO}, y todavía no se ha hecho la primera."


def recuperar(cual: str = "") -> str:
    """En una carpeta nueva: lo que Lena usa ahora no se toca."""
    hay = [v for v in versiones() if cuando(v).startswith(cual)]
    if not hay:
        raise SystemExit("No hay una copia de esa fecha. Mira las versiones.")
    destino = Path.home() / f"Lena recuperada {cuando(hay[-1]).replace(':', '.')}"
    if destino.exists():
        raise SystemExit(f"Ya está en {destino}.")
    kopia("snapshot", "restore", hay[-1]["id"], destino)
    return f"Quedó en {destino}. Lo que Lena usa ahora sigue igual."


def preparar() -> None:
    from PySide6.QtWidgets import QApplication, QDialog, QLabel, QLineEdit, QPushButton, QVBoxLayout
    app = QApplication(sys.argv)
    v = QDialog()
    v.setWindowTitle("Copias de Lena")
    v.setMinimumWidth(420)
    ya = (SITIO / "kopia.repository.f").exists()
    texto = QLabel(f"Las copias van cifradas a:\n{SITIO}\n\n" + ("Ya hay copias ahí. Escribe la contraseña que les pusiste." if ya else
                   "Escribe una contraseña para ellas. Guárdala bien: si la pierdes,\nnadie puede recuperar las copias. Lena no la ve ni la guarda."))
    uno, otro, dice, boton = QLineEdit(), QLineEdit(), QLabel(), QPushButton("Guardar y hacer la primera copia")
    uno.setPlaceholderText("Contraseña")
    otro.setPlaceholderText("Otra vez")
    otro.setVisible(not ya)
    for c in (uno, otro):
        c.setEchoMode(QLineEdit.EchoMode.Password)
    dice.setWordWrap(True)
    caja = QVBoxLayout(v)
    for x in (texto, uno, otro, dice, boton):
        caja.addWidget(x)

    def guardar() -> None:
        if len(uno.text()) < 8:
            return dice.setText("Usa al menos 8 letras o números.")
        if not ya and uno.text() != otro.text():
            return dice.setText("No son iguales.")
        boton.setEnabled(False)
        dice.setText("Haciendo la copia…")
        app.processEvents()
        try:
            if not lista():
                conectar(uno.text())
            dice.setText(hacer() + " Ya puedes cerrar esta ventana.")
        except (SystemExit, OSError, subprocess.SubprocessError) as e:
            boton.setEnabled(True)
            dice.setText(str(e) if "password" not in str(e).lower() else "Esa no es la contraseña de esas copias.")
        uno.clear()
        otro.clear()

    boton.clicked.connect(guardar)
    v.exec()


if __name__ == "__main__":
    que, *resto = sys.argv[1:] or ["estado"]
    if que == "preparar":
        preparar()
    elif que == "versiones":
        print("\n".join(cuando(v) for v in versiones()) or "Todavía ninguna.")
    else:
        print({"hacer": hacer, "estado": estado, "recuperar": recuperar}[que](*resto))
