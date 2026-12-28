"""Trabajos con archivos: comprimir, pasar a PDF, tenerlos listos para pegar, y saber si son los que pidió."""

import base64
import contextlib
import mimetypes
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

import sistema
from comun import Rechazada, normalizar
from sistema import en_el_portapapeles  # noqa: F401

TIPOS = {
    "imagen": {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".heic"},
    "video": {".mp4", ".mkv", ".mov", ".avi", ".webm"},
    "audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus"},
    "documento": {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".txt", ".md", ".csv", ".odt", ".rtf"},
    "comprimido": {".zip", ".rar", ".7z", ".gz", ".tar"},
}
OFICINA = {".docx": "word", ".doc": "word", ".rtf": "word", ".odt": "word", ".xlsx": "excel", ".xls": "excel", ".csv": "excel",
           ".pptx": "powerpoint", ".ppt": "powerpoint"}
MAX_CORREO = 17_000_000  # Gmail admite 25 MB, contando lo que crecen al codificarse


def libre(p: Path) -> Path:
    """El mismo nombre, con un número si ya está ocupado: nunca se reemplaza nada."""
    base, n = p, 2
    while p.exists():
        p, n = base.with_name(f"{base.stem} ({n}){base.suffix}"), n + 1
    return p


def tipo_de(p: Path) -> str:
    return next((t for t, extensiones in TIPOS.items() if p.suffix.lower() in extensiones), "otro")


# ---------- Comprimir ----------

def comprimir(origenes: list[Path], destino: Path, privada) -> Path:
    destino = libre(destino if destino.suffix.lower() == ".zip" else destino.with_name(destino.name + ".zip"))
    dentro: dict[str, Path] = {}
    for o in origenes:
        nombre, n = o.name, 2
        while nombre in dentro or any(k.startswith(nombre + "/") for k in dentro):
            nombre, n = f"{o.stem} ({n}){o.suffix}", n + 1
        if o.is_file():
            dentro[nombre] = o
        for actual, carpetas, archivos in os.walk(o) if o.is_dir() else ():
            carpetas[:] = [c for c in carpetas if not privada(Path(actual, c))]
            for a in archivos:
                p = Path(actual, a)
                if not privada(p):
                    dentro[f"{nombre}/{p.relative_to(o).as_posix()}"] = p
    if not dentro:
        raise Rechazada("Ahí no hay ningún archivo que comprimir.")
    if sum(p.stat().st_size for p in dentro.values()) > shutil.disk_usage(destino.parent).free * 0.9:
        raise Rechazada("No cabe en el disco.")
    parcial = destino.with_name(destino.name + ".parcial")
    try:
        with zipfile.ZipFile(parcial, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as z:
            for nombre, p in dentro.items():
                z.write(p, nombre)
        parcial.rename(destino)
    finally:
        parcial.unlink(missing_ok=True)
    return destino


def descomprimir(p: Path, carpeta: Path) -> Path:
    if tipo_de(p) != "comprimido":
        raise Rechazada("Eso no es un archivo comprimido.")
    if carpeta.exists() and any(carpeta.iterdir()):
        carpeta = libre(carpeta / p.stem)
    espacio = shutil.disk_usage(p.parent).free * 0.9
    if p.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(p) as z:
                if sum(i.file_size for i in z.infolist()) > espacio:
                    raise Rechazada("Lo que trae no cabe en el disco.")
                if any(i.flag_bits & 1 for i in z.infolist()):
                    raise Rechazada("Tiene contraseña: hay que abrirlo a mano.")
                carpeta.mkdir(parents=True, exist_ok=True)
                z.extractall(carpeta)  # deja dentro de la carpeta también lo que intente salirse
        except zipfile.BadZipFile:
            raise Rechazada("El archivo comprimido está dañado.")
        return carpeta
    carpeta.mkdir(parents=True, exist_ok=True)
    if not sistema.extraer(p, carpeta):
        with contextlib.suppress(OSError):
            carpeta.rmdir()  # solo si quedó vacía
        raise Rechazada("No se pudo abrir; quizá tiene contraseña o está dañado.")
    return carpeta


# ---------- PDF ----------


def _imagenes_a_pdf(imagenes: list[Path], destino: Path) -> None:
    from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
    from PySide6.QtGui import QImageReader, QPageLayout, QPageSize, QPainter, QPdfWriter

    pdf, pintor = QPdfWriter(str(destino)), QPainter()
    pdf.setResolution(150)
    for i, p in enumerate(imagenes):
        lector = QImageReader(str(p))
        lector.setAutoTransform(True)  # las fotos del celular vienen acostadas, con una nota de cómo girarlas
        foto = lector.read()
        if foto.isNull():
            if pintor.isActive():
                pintor.end()
            raise Rechazada(f"No pude abrir {p.name}.")
        if max(foto.width(), foto.height()) > 2200:
            foto = foto.scaled(2200, 2200, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        medida = QSizeF(210, 297) if foto.height() >= foto.width() else QSizeF(297, 210)
        pdf.setPageLayout(QPageLayout(QPageSize(medida, QPageSize.Millimeter), QPageLayout.Portrait, QMarginsF(0, 0, 0, 0)))
        if i:
            pdf.newPage()
        else:
            pintor.begin(pdf)
        hoja = QRectF(0, 0, pdf.width(), pdf.height())
        escala = min(hoja.width() / foto.width(), hoja.height() / foto.height())
        ancho, alto = foto.width() * escala, foto.height() * escala
        pintor.drawImage(QRectF((hoja.width() - ancho) / 2, (hoja.height() - alto) / 2, ancho, alto), foto)
    pintor.end()


def a_pdf(origenes: list[Path], destino: Path | None) -> list[Path]:
    """Las imágenes van juntas en un PDF; cada documento de Office, en el suyo."""
    raros = [p.name for p in origenes if tipo_de(p) != "imagen" and p.suffix.lower() not in OFICINA]
    if raros:
        raise Rechazada(f"No sé pasar a PDF: {', '.join(raros)}.")
    hechos, imagenes = [], [p for p in origenes if tipo_de(p) == "imagen"]
    otros = [p for p in origenes if p not in imagenes]
    if imagenes:
        salida = libre((destino if destino and not otros else imagenes[0]).with_suffix(".pdf"))
        try:
            _imagenes_a_pdf(imagenes, salida)
        except Rechazada:
            salida.unlink(missing_ok=True)
            raise
        hechos.append(salida)
    for p in otros:
        salida = libre((destino if destino and len(origenes) == 1 else p).with_suffix(".pdf"))
        if not sistema.oficina_a_pdf(p, OFICINA[p.suffix.lower()], salida) or not salida.exists():
            raise Rechazada(f"No se pudo pasar {p.name} a PDF; quizá tiene contraseña o está abierto.")
        hechos.append(salida)
    return hechos


# ---------- Cuáles archivos ----------

_seleccion: tuple[float, set[str]] = -1e9, set()


def escogio(rutas: list[Path]) -> None:
    """Los marcó o se los dio él mismo: no hay duda de cuáles son."""
    global _seleccion
    _seleccion = time.monotonic(), {str(r).lower() for r in rutas}


def seleccionados(ventanas: list[int]) -> list[Path]:
    """Lo que tiene marcado en su explorador de archivos, mirando las ventanas en orden; `0` es el escritorio."""
    for v in ventanas:
        rutas = [r for r in sistema.seleccion(v) if r.exists()]
        if rutas:
            escogio(rutas)
            return rutas
    return []


_ULTIMO = re.compile(r"\b(?:ultim|recien|acab|captura|pantallazo|nuev)")


def _la_mas_reciente(p: Path) -> bool:
    with contextlib.suppress(OSError):
        hermanos = [x.stat().st_mtime for x in p.parent.iterdir() if x.is_file() and tipo_de(x) == tipo_de(p)]
        return p.stat().st_mtime >= max(hermanos)
    return False


def es_el_que_pidio(p: Path, dicho: list[str]) -> bool:
    """Que no salga el archivo equivocado: lo nombró, lo tenía marcado, o pidió el último y ese es."""
    if time.monotonic() - _seleccion[0] < 300 and str(p).lower() in _seleccion[1]:
        return True
    hablado = normalizar(" ".join(dicho))
    if _ULTIMO.search(hablado) and _la_mas_reciente(p):
        return True
    dichas = {x[:5] for x in re.findall(r"[a-zñ]{3,}|\d+", hablado)}
    suyas = [x[:5] for x in re.findall(r"[a-zñ]{3,}|\d+", normalizar(p.stem))]
    return bool(suyas) and sum(x in dichas for x in suyas) >= 0.5 * len(suyas)


_PONER = re.compile(r"\b(?:peg[aou]|adjunt|sub[aei]|carg[au]|pon|met[ae]|agreg|anad|mand|envi)")


def ordeno_poner(dicho: list[str]) -> bool:
    return bool(dicho) and _PONER.search(normalizar(dicho[-1])) is not None


# ---------- Adjuntar ----------


def para_correo(rutas: list[Path]) -> list[dict]:
    if sum(p.stat().st_size for p in rutas) > MAX_CORREO:
        raise Rechazada("Pesan demasiado para un correo. Súbelos a Drive y manda el enlace.")
    return [{"filename": p.name, "mimeType": mimetypes.guess_type(p.name)[0] or "application/octet-stream",
             "content": base64.b64encode(p.read_bytes()).decode()} for p in rutas]


def peso(p: Path) -> str:
    n = p.stat().st_size
    return f"{n / 1e6:.1f} MB" if n > 1e6 else f"{max(1, n // 1000)} KB"


def describir(rutas: list[Path]) -> str:
    return "\n".join(f"{p.name} ({peso(p)}, en {p.parent.name})" for p in rutas)


def lista(datos: list[tuple[float, Path]]) -> list[dict]:
    return [{"ruta": str(p), "cambio": time.strftime("%Y-%m-%d %H:%M", time.localtime(cuando))} for cuando, p in datos]


