"""Construye el Norbanner que trae a Lena: el de siempre, con `lena.patch` encima.

    python norbanner/construir.py [--probar]

Deja el programa en `~/.lena/norbanner/norbanner.exe`; no toca el que está abierto. Para usarlo, «Lena, usa tu Norbanner», y para volver, «usa el
Norbanner oficial» (`conectados/norbanner/norbanner.py version lena|oficial`). Necesita git y Rust, que se instala aparte en `~/.lena/rust` (ver `LEEME.md`).
"""

import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

AQUI, SITIO = Path(__file__).resolve().parent, Path.home() / ".lena/norbanner"
CODIGO, RUST, LISTO = SITIO / "codigo", Path.home() / ".lena/rust", SITIO / "norbanner.exe"
DE, VERSION, RAMA = "https://github.com/NobodyNot543/Norbanner", "v0.2.44", "lena"
PARA, QUIEN = "x86_64-pc-windows-gnu", "Norbanner con Lena"  # así lo distingue `norbanner.py version`
LLD = RUST / f"rustup/toolchains/stable-{PARA}/lib/rustlib/{PARA}/bin/rust-lld.exe"


def hacer(*orden, **mas) -> None:
    subprocess.run([str(x) for x in orden], check=True, **mas)


def traer() -> None:
    """El código oficial de esa versión, con lo de Lena encima. Si ya está, no se toca: puede tener cambios."""
    if CODIGO.exists():
        return
    hacer("git", "clone", "--branch", VERSION, "--depth", "1", DE, CODIGO)
    hacer("git", "switch", "-c", RAMA, cwd=CODIGO)
    hacer("git", "apply", "--whitespace=nowarn", AQUI / "lena.patch", cwd=CODIGO)


def cargo(*orden) -> None:
    if not (dlltool := RUST / "ayudas/llvm-dlltool.exe").exists():  # es el mismo programa: mira con qué nombre lo llaman
        dlltool.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(LLD.with_name("llvm-ar.exe"), dlltool)
    puntos = {"RUSTUP_HOME": RUST / "rustup", "CARGO_HOME": RUST / "cargo", "RUSTUP_TOOLCHAIN": f"stable-{PARA}", "CARGO_BUILD_TARGET": PARA,
              # El dlltool que trae Rust pide un ensamblador que no trae: el de LLVM no lo necesita. Y con su enlazador de siempre quedan funciones sueltas.
              "CARGO_ENCODED_RUSTFLAGS": "\x1f".join((f"-Cdlltool={dlltool.as_posix()}", f"-Clinker={LLD.as_posix()}",
                                                      "-Clinker-flavor=ld.lld", "-Clink-self-contained=yes"))}
    # La gráfica integrada comparte la memoria con el procesador: con todos los núcleos ocupados, aunque sea con calma, Lena se dibuja a saltos.
    puntos["CARGO_BUILD_JOBS"] = min(4, max(1, (os.cpu_count() or 2) // 4))
    hacer(RUST / "cargo/bin/cargo.exe", *orden, cwd=CODIGO, env=os.environ | {k: str(v) for k, v in puntos.items()}, creationflags=0x4000)  # con calma


def _ficha(nombre: str, valor: bytes, texto: bool, hijos: bytes = b"") -> bytes:
    """Un renglón de los datos de versión, como los guarda Windows: todo va alineado de a cuatro."""
    def cuadrar(b: bytes) -> bytes:
        return b + b"\0" * (-len(b) % 4)
    cabeza = cuadrar(b"\0" * 6 + nombre.encode("utf-16-le") + b"\0\0")
    todo = cuadrar(cabeza + valor) + hijos if hijos else cabeza + valor
    return struct.pack("<HHH", len(todo), len(valor) // 2 if texto else len(valor), texto) + todo[6:]


def _version(numeros: tuple[int, ...]) -> bytes:
    a, b, c = numeros
    fijos = struct.pack("<13I", 0xFEEF04BD, 0x10000, a << 16 | b, c << 16, a << 16 | b, c << 16, 0x3F, 0, 0x40004, 1, 0, 0, 0)
    hijos = b""
    for k, v in {"ProductName": "Norbanner", "FileDescription": QUIEN, "FileVersion": VERSION[1:], "ProductVersion": VERSION[1:]}.items():
        hijos += b"\0" * (-len(hijos) % 4) + _ficha(k, v.encode("utf-16-le") + b"\0\0", True)
    textos = _ficha("StringFileInfo", b"", True, _ficha("040904b0", b"", True, hijos))
    return _ficha("VS_VERSION_INFO", fijos, False, textos + b"\0" * (-len(textos) % 4) + _ficha("VarFileInfo", b"", True, _ficha("Translation", struct.pack("<HH", 0x409, 1200), False)))


def poner_recursos(exe: Path) -> None:
    """El ícono, el manifiesto y la versión: los pone el compilador de recursos de Microsoft, que aquí no está. Sin el manifiesto se vería borroso y sin
    menús modernos; por la versión se distingue del oficial."""
    import win32api

    manifiesto = re.search(r'const MANIFEST: &str = r#"(.*?)"#;', (CODIGO / "apps/shell/build.rs").read_text(encoding="utf-8"), re.S)[1]
    icono = (CODIGO / "assets/brand/norbanner.ico").read_bytes()
    cuantos = struct.unpack_from("<H", icono, 4)[0]
    fichas = [struct.unpack_from("<BBBBHHII", icono, 6 + 16 * n) for n in range(cuantos)]
    h = win32api.BeginUpdateResource(str(exe), False)
    win32api.UpdateResource(h, 24, 1, manifiesto.encode(), 1033)
    win32api.UpdateResource(h, 16, 1, _version(tuple(map(int, VERSION[1:].split(".")))), 1033)
    for n, f in enumerate(fichas, 1):
        win32api.UpdateResource(h, 3, n, icono[f[7]:f[7] + f[6]], 1033)
    grupo = struct.pack("<HHH", 0, 1, cuantos) + b"".join(struct.pack("<BBBBHHIH", *f[:7], n) for n, f in enumerate(fichas, 1))
    win32api.UpdateResource(h, 14, 1, grupo, 1033)
    win32api.EndUpdateResource(h, False)


def sueltas(exe: Path) -> list[str]:
    """Funciones de Windows que el programa usa y que Windows no le llenaría al abrirlo: se caería al llegar ahí. Pasa si se mezclan mal las bibliotecas."""
    d = exe.read_bytes()
    pe = struct.unpack_from("<I", d, 0x3C)[0]
    secciones, tam = struct.unpack_from("<H", d, pe + 6)[0], struct.unpack_from("<H", d, pe + 20)[0]
    donde = [struct.unpack_from("<IIII", d, pe + 24 + tam + 40 * n + 8) for n in range(secciones)]

    def en(rva: int) -> int:
        return next(rva - va + sitio for largo, va, crudo, sitio in donde if va <= rva < va + max(largo, crudo))

    ficha, cubre, zonas = en(struct.unpack_from("<I", d, pe + 24 + 120)[0]), set(), []
    while (entrada := struct.unpack_from("<5I", d, ficha))[3]:
        desde = hasta = entrada[4]
        while struct.unpack_from("<Q", d, en(hasta))[0]:
            cubre.add(hasta)
            hasta += 8
        zonas.append((desde, hasta))
        ficha += 20
    faltan = [r for r in range(min(z[0] for z in zonas), max(z[1] for z in zonas), 8) if r not in cubre and struct.unpack_from("<Q", d, en(r))[0]]
    return [d[(o := en(struct.unpack_from("<Q", d, en(r))[0]) + 2):d.index(b"\0", o)].decode("latin1") for r in faltan]


def main() -> None:
    traer()
    if "--probar" in sys.argv:
        cargo("test", "--release", "--locked", "-p", "norbanner")
    cargo("build", "--release", "--locked", "-p", "norbanner")
    nuevo = LISTO.with_suffix(".nuevo")
    nuevo.write_bytes((CODIGO / f"target/{PARA}/release/norbanner.exe").read_bytes())
    if faltan := sueltas(nuevo):
        sys.exit(f"Quedó mal enlazado, no sirve: {', '.join(faltan)}")
    poner_recursos(nuevo)
    nuevo.replace(LISTO)
    print(f"Listo: {LISTO} ({LISTO.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
