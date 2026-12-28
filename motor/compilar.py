"""Arma `jugada.exe`, el simulador que usa Lena en las partidas de Pokémon: compilar.py <carpeta de pokemon_engine> <carpeta de Rust> [destino]

El motor es pokemon_engine (licencia MIT), que se comprueba contra Pokémon Showdown. Solo necesita bibliotecas de fuera para leer y escribir JSON,
y Lena no usa eso: aquí se le quita esa parte y se compila sin bajar nada más. El código original no se toca; se trabaja en una copia.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent


def sin_json(src: Path) -> None:
    for f in ("replay.rs", "format.rs", "teams.rs"):
        (src / f).unlink()
    shutil.rmtree(src / "bin")
    for f in src.glob("*.rs"):
        t = f.read_text(encoding="utf-8")
        t = re.sub(r"^\s*#\[serde\([^\n]*\)\]\n", "", t, flags=re.M)
        t = re.sub(r"^use serde::[^\n]*\n", "", t, flags=re.M)
        t = re.sub(r"(,\s*)?\b(?:serde::)?(?:Serialize|Deserialize)\b", "", t) if "derive" in t else t
        f.write_text(t, encoding="utf-8", newline="\n")
    lib = src / "lib.rs"
    lib.write_text(re.sub(r"^pub mod (?:replay|format|teams);\n", "", lib.read_text(encoding="utf-8"), flags=re.M), encoding="utf-8", newline="\n")
    p = src / "position.rs"
    p.write_text(re.sub(r"    pub fn to_json.*?\n    }\n    pub fn from_json.*?\n    }\n", "", p.read_text(encoding="utf-8"), flags=re.S), encoding="utf-8", newline="\n")
    # Quién podría estar disfrazado según el reglamento: sale de un archivo JSON, y solo cuenta cuando se le da el equipo registrado, que aquí no se da
    s = src / "shown.rs"
    s.write_text(re.sub(r"let rule = crate::format::Format::current\(\)[^;]*;\s*rule\.is_some_and\([^\n]*\n", "false\n", s.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")


def main(motor: str, rust: str, destino: str = str(Path.home() / ".lena/programas/motor-pokemon")) -> None:
    taller = Path(motor).with_name("motor-compilar")
    shutil.rmtree(taller, ignore_errors=True)
    shutil.copytree(Path(motor) / "src", taller / "src")
    sin_json(taller / "src")
    shutil.copy(AQUI / "jugada.rs", taller)
    rustc = [str(Path(rust) / "bin/rustc.exe"), "--edition", "2024", "-C", "opt-level=3", "-C", "codegen-units=1", "-C", "panic=unwind", "-C", "strip=symbols", "--cap-lints", "allow"]
    subprocess.run([*rustc, "--crate-type", "rlib", "--crate-name", "vgc_engine", "src/lib.rs"], cwd=taller, check=True)
    subprocess.run([*rustc, "--extern", "vgc_engine=libvgc_engine.rlib", "-C", "target-feature=+crt-static", "jugada.rs"], cwd=taller, check=True)
    Path(destino).mkdir(parents=True, exist_ok=True)
    shutil.copy(taller / "jugada.exe", destino)
    shutil.copy(Path(motor) / "LICENSE", Path(destino) / "LICENSE")
    print("Listo:", Path(destino) / "jugada.exe")


if __name__ == "__main__":
    main(*sys.argv[1:])
