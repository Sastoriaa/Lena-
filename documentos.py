"""Extrae lo que dicen los documentos: PDF, Word, Excel, PowerPoint e imágenes."""

import base64
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from comun import Imagen, Rechazada

IMAGENES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
LADO = 1456  # píxeles; con más, Claude la reduce igual
MAX_XML = 60_000_000


def imagen(origen, texto: str) -> Imagen:
    """`origen` es una ruta o un QImage."""
    from PySide6.QtCore import QBuffer, QIODevice, Qt
    from PySide6.QtGui import QImage

    foto = origen if isinstance(origen, QImage) else QImage(str(origen))
    if foto.isNull():
        raise Rechazada("No pude abrir esa imagen.")
    if max(foto.width(), foto.height()) > LADO:
        foto = foto.scaled(LADO, LADO, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    lienzo = QImage(foto.size(), QImage.Format_RGB32)  # JPEG no tiene transparencia
    lienzo.fill(Qt.white)
    from PySide6.QtGui import QPainter
    pintor = QPainter(lienzo)
    pintor.drawImage(0, 0, foto)
    pintor.end()
    memoria = QBuffer()
    memoria.open(QIODevice.WriteOnly)
    lienzo.save(memoria, "JPEG", 85)
    return Imagen(texto, base64.b64encode(memoria.data().data()).decode())


def leer(p: Path) -> str | Imagen | None:
    """El contenido, o None si no es uno de estos formatos."""
    tipo = p.suffix.lower()
    if tipo in IMAGENES:
        return imagen(p, p.name)
    if tipo == ".pdf":
        return _pdf(p)
    lector = {".docx": _word, ".xlsx": _excel, ".pptx": _powerpoint}.get(tipo)
    if not lector:
        return None
    try:
        with zipfile.ZipFile(p) as z:
            return lector(z)
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
        raise Rechazada("El documento está dañado o tiene contraseña.")


def _pdf(p: Path) -> str | Imagen:
    from PySide6.QtCore import QSize
    from PySide6.QtPdf import QPdfDocument

    doc = QPdfDocument()
    if doc.load(str(p)) != QPdfDocument.Error.None_:
        raise Rechazada("No pude abrir el PDF; quizá tiene contraseña.")
    try:
        paginas, largo = [], 0
        for i in range(doc.pageCount()):
            paginas.append(f"[Página {i + 1}]\n{doc.getAllText(i).text()}")
            largo += len(paginas[-1])
            if largo > 40_000:
                break
        if any(re.search(r"\w", x.split("\n", 1)[1]) for x in paginas):
            return "\n".join(paginas)
        medida = doc.pagePointSize(0)  # escaneado: solo tiene fotos de las páginas
        alto = LADO
        foto = doc.render(0, QSize(round(alto * medida.width() / max(medida.height(), 1)), alto))
        return imagen(foto, f"Es un PDF escaneado de {doc.pageCount()} páginas. Esta es la primera.")
    finally:
        doc.close()


def paginas_pdf(p: Path) -> tuple[list[str], set[str]]:
    """El texto de todas las páginas, sin límite, y los títulos de su índice."""
    from PySide6.QtCore import QModelIndex
    from PySide6.QtPdf import QPdfBookmarkModel, QPdfDocument

    doc, marcas = QPdfDocument(), QPdfBookmarkModel()
    if doc.load(str(p)) != QPdfDocument.Error.None_:
        raise Rechazada("No pude abrir el PDF; quizá tiene contraseña.")
    try:
        marcas.setDocument(doc)

        def recorrer(padre):
            for fila in range(marcas.rowCount(padre)):
                i = marcas.index(fila, 0, padre)
                yield str(marcas.data(i, QPdfBookmarkModel.Role.Title.value)).strip()
                yield from recorrer(i)

        return [doc.getAllText(i).text() for i in range(doc.pageCount())], set(recorrer(QModelIndex()))
    finally:
        doc.close()


def _xml(z: zipfile.ZipFile, nombre: str) -> ElementTree.Element:
    if z.getinfo(nombre).file_size > MAX_XML:
        raise Rechazada("El documento es demasiado grande.")
    return ElementTree.fromstring(z.read(nombre))


def _textos(nodo, etiqueta: str) -> str:
    return "".join(t.text or "" for t in nodo.iter() if t.tag.endswith("}" + etiqueta))


def _word(z) -> str:
    return "\n".join(_textos(p, "t") for p in _xml(z, "word/document.xml").iter() if p.tag.endswith("}p"))


def _numeradas(z, patron: str) -> list[str]:
    hallados = [(int(m[1]), n) for n in z.namelist() if (m := re.fullmatch(patron, n))]
    return [n for _, n in sorted(hallados)]


def _powerpoint(z) -> str:
    laminas = _numeradas(z, r"ppt/slides/slide(\d+)\.xml")
    return "\n\n".join(
        f"[Diapositiva {i}]\n" + "\n".join(_textos(p, "t") for p in _xml(z, n).iter() if p.tag.endswith("}p"))
        for i, n in enumerate(laminas, 1))


def _excel(z) -> str:
    comunes = []
    if "xl/sharedStrings.xml" in z.namelist():
        comunes = [_textos(x, "t") for x in _xml(z, "xl/sharedStrings.xml")]
    partes = []
    for i, nombre in enumerate(_numeradas(z, r"xl/worksheets/sheet(\d+)\.xml"), 1):
        partes.append(f"[Hoja {i}]")
        for fila in (f for f in _xml(z, nombre).iter() if f.tag.endswith("}row")):
            celdas = []
            for c in fila:
                valor = _textos(c, "v") or _textos(c, "t")
                if c.get("t") == "s" and valor:
                    valor = comunes[int(valor)]
                if valor:
                    celdas.append(f"{c.get('r')}={valor}")
            if celdas:
                partes.append(" | ".join(celdas))
            if len(partes) > 3000:
                return "\n".join(partes)
    return "\n".join(partes)


# ---------- Escribir un Word ----------

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_TIPOS_WORD = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>\
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>\
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>"""
_RELACION = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\
<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/%s" Target="%s"/></Relationships>"""


def _estilos() -> str:
    def titulo(n: int, medida: int, color: str) -> str:
        return (f'<w:style w:type="paragraph" w:styleId="Heading{n}"><w:name w:val="heading {n}"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
                f'<w:pPr><w:keepNext/><w:spacing w:before="{280 if n > 1 else 0}" w:after="100"/><w:outlineLvl w:val="{n - 1}"/></w:pPr>'
                f'<w:rPr><w:b/><w:color w:val="{color}"/><w:sz w:val="{medida}"/></w:rPr></w:style>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {_W}><w:docDefaults><w:rPrDefault><w:rPr>'
            '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:sz w:val="22"/><w:lang w:val="es-CO"/></w:rPr></w:rPrDefault>'
            '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
            + titulo(1, 36, "8A1C35") + titulo(2, 28, "8A1C35") + titulo(3, 24, "3D3442") + "</w:styles>")


def _parrafo(texto: str, estilo: str = "", vineta: bool = False) -> str:
    from xml.sax.saxutils import escape

    trozos = []
    for i, parte in enumerate(re.split(r"\*\*(.+?)\*\*", re.sub(r"(?<!\*)\*(?!\*)|`", "", texto))):
        if parte:
            trozos.append(f'<w:r>{"<w:rPr><w:b/></w:rPr>" if i % 2 else ""}<w:t xml:space="preserve">{escape(parte)}</w:t></w:r>')
    forma = (f'<w:pStyle w:val="{estilo}"/>' if estilo else "") + ('<w:ind w:left="360" w:hanging="240"/>' if vineta else "")
    return f'<w:p>{f"<w:pPr>{forma}</w:pPr>" if forma else ""}{"".join(trozos)}</w:p>'


def _tabla(filas: list[list[str]]) -> str:
    bordes = "".join(f'<w:{lado} w:val="single" w:sz="4" w:color="B9ABB6"/>' for lado in ("top", "left", "bottom", "right", "insideH", "insideV"))
    ancho = max(map(len, filas))
    celdas = "".join("<w:tr>" + "".join(f'<w:tc><w:tcPr><w:tcW w:w="{9000 // ancho}" w:type="dxa"/></w:tcPr>'
                                        f'{_parrafo(f"**{c}**" if n == 0 and c and "**" not in c else c)}</w:tc>' for c in [*fila, *[""] * (ancho - len(fila))])
                     + "</w:tr>" for n, fila in enumerate(filas))
    return f'<w:tbl><w:tblPr><w:tblW w:w="9000" w:type="dxa"/><w:tblBorders>{bordes}</w:tblBorders></w:tblPr>{celdas}</w:tbl>{_parrafo("")}'


def escribir_word(texto: str, salida: Path) -> None:
    """Un .docx a partir de texto con marcas sencillas: títulos con #, viñetas con -, **negrita** y tablas con |."""
    partes, tabla = [], []
    for linea in [*(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", x).strip() for x in texto.splitlines()), ""]:
        if linea.startswith("|"):
            fila = [c.strip() for c in linea.strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", c) for c in fila):
                tabla.append(fila)
            continue
        if tabla:
            partes.append(_tabla(tabla))
            tabla = []
        if m := re.match(r"(#{1,3})#* +(.+)", linea):
            partes.append(_parrafo(m[2].replace("**", ""), f"Heading{len(m[1])}"))
        elif m := re.match(r"(?:[-*•]|(\d+[.)])) +(.+)", linea):
            partes.append(_parrafo(f"{m[1] or '•'} {m[2]}", vineta=True))
        elif linea and not re.fullmatch(r"-{3,}", linea):
            partes.append(_parrafo(linea))
    documento = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {_W}><w:body>{"".join(partes)}'
                 '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1300" w:right="1300" w:bottom="1300" w:left="1300" w:header="700" '
                 'w:footer="700" w:gutter="0"/></w:sectPr></w:body></w:document>')
    with zipfile.ZipFile(salida, "x", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _TIPOS_WORD)
        z.writestr("_rels/.rels", _RELACION % ("officeDocument", "word/document.xml"))
        z.writestr("word/_rels/document.xml.rels", _RELACION % ("styles", "styles.xml"))
        z.writestr("word/document.xml", documento)
        z.writestr("word/styles.xml", _estilos())


def agregar_a_word(p: Path, parrafos: list[str]) -> None:
    """Suma párrafos al final de un Word ajeno sin tocar lo demás, con la letra y la sangría del último que tenga texto."""
    from xml.sax.saxutils import escape

    with zipfile.ZipFile(p) as z:
        partes = [(i, z.read(i)) for i in z.infolist()]
    documento = next(d for i, d in partes if i.filename == "word/document.xml").decode("utf-8")
    fin = max(documento.rfind("<w:sectPr"), 0) if documento.rfind("<w:sectPr") > documento.rfind("</w:p>") else documento.rfind("</w:body>")
    if fin <= 0:
        raise Rechazada("Ese Word tiene un formato que no sé modificar.")
    forma = letra = ""
    for parrafo in reversed(re.findall(r"(?s)<w:p[ >].*?</w:p>", documento[:fin])):
        if re.search(r"<w:t[ >]", parrafo) and "<w:sectPr" not in parrafo and not re.search(r'<w:pStyle w:val="(?:Heading|T.?tulo|Title)', parrafo):
            forma = (re.search(r"(?s)<w:pPr>.*?</w:pPr>", parrafo) or [""])[0]
            letra = (re.search(r"(?s)<w:r[ >](?:(?!</w:r>).)*?(<w:rPr>.*?</w:rPr>)", parrafo) or ["", ""])[1]
            break
    nuevos = "".join(f'<w:p>{forma}<w:r>{letra}<w:t xml:space="preserve">{escape(t)}</w:t></w:r></w:p>' for t in parrafos)
    documento = documento[:fin] + nuevos + documento[fin:]
    ElementTree.fromstring(documento)  # si quedó mal, que falle antes de tocar el archivo
    parcial = p.with_name(f"~{p.name}.nuevo")
    with zipfile.ZipFile(parcial, "w", zipfile.ZIP_DEFLATED) as z:
        for i, d in partes:
            z.writestr(i, documento.encode("utf-8") if i.filename == "word/document.xml" else d)
    try:
        parcial.replace(p)
    except PermissionError:
        parcial.unlink()
        raise


def titulos_word(p: Path) -> set[str]:
    """Los párrafos con estilo de título."""
    with zipfile.ZipFile(p) as z:
        return {t for q in _xml(z, "word/document.xml").iter() if q.tag.endswith("}p")
                and any(re.match(r"(?i)(?:heading|t\w?tulo)\d", str(v)) for e in q.iter() if e.tag.endswith("}pStyle") for v in e.attrib.values())
                and (t := _textos(q, "t").strip())}
