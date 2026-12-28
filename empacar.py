"""Arma en Descargas un solo archivo con Lena y lo que sabe de su dueño, para instalarla en Linux. Las claves no van."""

import sys
import tarfile
from pathlib import Path

from herramientas import BASE, CARPETAS, DATOS

SALIDA = CARPETAS["Descargas"] / "Lena para Linux.tar"
# Lo que necesita para funcionar y lo que ya aprendió. Lo que no esté en esta lista se queda en Windows.
DATOS_QUE_VAN = ("modelos", "palabras.json", "musica.json", "apuntes", "frases", "sobre_ti.txt", "ajustes.json", "tono.json", "mi_voz.json", "pronuncia.json", "lecturas", "charlas", "avisos.json", "contactos.json",
                 "modos.json", "ciudad.json", "repaso.json", "juegos.json", "iniciativa.json", "agenda.json", "gastos.json", "historias.json", "club.json", "vgc", "medicina")
NO_VAN = {"__pycache__", "windows", ".claude", "voces", "parakeet"}  # Parakeet era el oído de antes


def empacar(salida: Path) -> list[str]:
    nombres = []

    def limpio(f: tarfile.TarInfo) -> tarfile.TarInfo | None:
        p = Path(f.name)
        if p.name in NO_VAN or p.suffix == ".clave":
            return None
        f.uid = f.gid = 0
        f.uname = f.gname = ""
        f.mode = 0o755 if f.isdir() or p.suffix == ".sh" else 0o644
        nombres.append(f.name)
        return f

    parcial = salida.with_suffix(".parcial")
    with tarfile.open(parcial, "w") as t:
        t.add(BASE / "linux/instalar.sh", "Lena/instalar.sh", filter=limpio)
        for p in (*BASE.glob("*.py"), *(BASE / n for n in ("linux", "web", "pruebas", "calculadora", "tocadiscos", "requirements.txt", "vocabulario.txt", "LEEME.md"))):
            t.add(p, f"Lena/programa/{p.name}", filter=limpio)
        for n in DATOS_QUE_VAN:
            if (DATOS / n).exists():
                t.add(DATOS / n, f"Lena/datos/{n}", filter=limpio)
    parcial.replace(salida)
    return nombres


if __name__ == "__main__":
    empacar(Path(sys.argv[1]) if len(sys.argv) > 1 else SALIDA)
    print(f"Quedó en {SALIDA if len(sys.argv) < 2 else sys.argv[1]}.")
