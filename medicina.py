"""Fuentes serias de medicina: un libro entero en el PC, fichas técnicas oficiales de medicamentos y guías publicadas.

El libro es StatPearls, de la biblioteca de los NIH de Estados Unidos: gratis para uso personal, con licencia CC BY-NC-ND. Se
descarga aparte y nunca va con el programa. A internet solo sale el término que se busca, y nunca datos de un paciente.
"""

import json
import re
import sqlite3
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request
import zlib
from contextlib import closing
from html import unescape
from pathlib import Path
from xml.etree import ElementTree

from comun import DATOS, Rechazada, normalizar

CARPETA = DATOS / "medicina"
LIBRO = CARPETA / "statpearls.db"
DESCARGA = "https://ftp.ncbi.nlm.nih.gov/pub/litarch/3d/12/statpearls_NBK430685.tar.gz"
ENLACE = "https://www.ncbi.nlm.nih.gov/books/n/statpearls/"
FUENTES = ("libro", "medicamento", "medicamento_eeuu", "guias", "articulos", "uptodate")
APARTADOS = {"indicaciones": "4.1", "dosis": "4.2", "contraindicaciones": "4.3", "advertencias": "4.4", "interacciones": "4.5",
             "embarazo_y_lactancia": "4.6", "efectos_adversos": "4.8", "sobredosis": "4.9", "mecanismo": "5.1", "farmacocinetica": "5.2"}
_FDA = {"indicaciones": "indications_and_usage", "dosis": "dosage_and_administration", "contraindicaciones": "contraindications",
        "advertencias": "boxed_warning", "interacciones": "drug_interactions", "embarazo_y_lactancia": "pregnancy", "efectos_adversos": "adverse_reactions",
        "sobredosis": "overdosage", "mecanismo": "mechanism_of_action", "farmacocinetica": "pharmacokinetics"}
SOBRAN = re.compile(r"(?i)references|review questions|enhancing healthcare team|nursing, allied health|continuing education activity|disclosure")
MAX = 11_000  # letras que le llegan a Claude en cada consulta


# ---------- El libro ----------


def _texto(nodo) -> str:
    """Párrafos, viñetas y tablas de un apartado, sin las llamadas a referencias."""
    partes: list[str] = []

    def plano(n) -> str:
        if n.tag == "xref" and n.get("ref-type") == "bibr":
            return ""
        return (n.text or "") + "".join(plano(h) + (h.tail or "") for h in n)

    def limpio(n) -> str:
        return " ".join(re.sub(r"\[\s*[,–-]*\s*\]", "", plano(n)).split())

    def bajar(n) -> None:
        for h in n:
            if h.tag in ("p", "title", "caption") and not h.findall("list"):
                partes.append(limpio(h))
            elif h.tag == "tr":
                partes.append(" | ".join(limpio(c) for c in h if c.tag in ("td", "th")))
            elif h.tag == "list-item":
                partes.append("- " + limpio(h))
            elif h.tag not in ("fig", "media", "ref-list"):
                bajar(h)
    bajar(nodo)
    return "\n".join(p for p in partes if p.strip(" |-"))


def _capitulo(xml: bytes) -> tuple[str, str, list[tuple[str, str]]] | None:
    raiz = ElementTree.fromstring(xml)
    titulo = raiz.find(".//book-part-meta//title")
    if titulo is None:
        return None
    titulo = " ".join("".join(titulo.itertext()).split())
    f = raiz.find(".//book-part-meta/pub-history/date[@date-type='updated']")
    dia = "" if f is None else "-".join((f.findtext(k) or "1").zfill(2) for k in ("year", "month", "day"))
    apartados = []
    for s in raiz.findall(".//book-part/body/sec"):
        nombre = " ".join("".join(s.find("title").itertext()).split()) if s.find("title") is not None else ""
        if not SOBRAN.search(nombre) and (texto := _texto(s).removeprefix(nombre).strip()):
            apartados.append((nombre, texto))
    return titulo, dia, apartados


def indexar(paquete: Path, salida: Path = LIBRO) -> dict:
    """Del paquete de la descarga a un índice donde se busca al instante. Solo lee los capítulos: ni fotos ni videos."""
    parcial = salida.with_suffix(".nuevo")
    parcial.unlink(missing_ok=True)
    capitulos = apartados = 0
    with closing(sqlite3.connect(parcial)) as db, tarfile.open(paquete, "r|gz") as t:
        db.executescript("""create table capitulo(id integer primary key, articulo text, titulo text, dia text);
                            create table apartado(id integer primary key, capitulo integer, nombre text, texto blob);
                            create virtual table busca using fts5(titulo, nombre, texto, content='', tokenize='porter unicode61');""")
        for m in t:
            if not m.name.endswith(".nxml") or not m.isfile() or m.size > 20_000_000:
                continue
            try:
                hallado = _capitulo(t.extractfile(m).read())
            except ElementTree.ParseError:
                continue
            # Los que son copia para enfermería repiten el mismo tema.
            if not hallado or not hallado[2] or hallado[0].endswith("(Nursing)"):
                continue
            capitulos += 1
            db.execute("insert into capitulo values(?,?,?,?)", (capitulos, Path(m.name).stem, hallado[0], hallado[1]))
            for nombre, texto in hallado[2]:
                apartados += 1
                db.execute("insert into apartado values(?,?,?,?)", (apartados, capitulos, nombre, zlib.compress(texto.encode(), 6)))
                db.execute("insert into busca(rowid,titulo,nombre,texto) values(?,?,?,?)", (apartados, hallado[0], nombre, texto))
        db.execute("insert into busca(busca) values('optimize')")
        db.commit()
    parcial.replace(salida)
    return {"capitulos": capitulos, "apartados": apartados}


def _en_el_libro(buscar: str) -> str:
    if not LIBRO.exists():
        raise Rechazada("El libro de medicina no está descargado en este PC. Usa guias, articulos o medicamento.")
    palabras = list(dict.fromkeys(re.findall(r"[a-z0-9]{2,}", normalizar(buscar))))[:14]
    if not palabras:
        raise Rechazada("Falta qué buscar, en inglés.")
    # Como llama el libro a esos apartados.
    palabras += [suyo for dice, suyo in (("diagnos", "evaluation"), ("manage", "treatment"), ("therap", "treatment"), ("symptom", "history"), ("cause", "etiology"), ("child", "pediatric"), ("infant", "pediatric"))
                 if any(p.startswith(dice) for p in palabras) and suyo not in palabras]
    tema = [p for p in palabras if not re.match(r"treat|manag|diagnos|evaluat|dos(?:e|ing|age)|criteria|history|etiolog|cause|sympt|sign|therap|child|infant", p)]
    with closing(sqlite3.connect(f"file:{LIBRO.as_posix()}?mode=ro", uri=True)) as db:
        # El título del capítulo pesa mucho: se busca una enfermedad, no una mención de paso.
        filas = db.execute("""select b.rowid, a.capitulo, c.titulo, c.articulo, c.dia, a.nombre, a.texto, bm25(busca, 9.0, 4.0, 1.0) p
                              from busca b join apartado a on a.id=b.rowid join capitulo c on c.id=a.capitulo
                              where busca match ? order by p limit 60""", (" OR ".join(f'"{p}"' for p in palabras),)).fetchall()
        if not filas:
            raise Rechazada("El libro no tiene nada con esas palabras. Prueba con el nombre de la enfermedad en inglés.")
        por_capitulo: dict[int, list] = {}
        for f in filas:
            por_capitulo.setdefault(f[1], []).append(f)

        def vale(c: int) -> float:
            """Antes «Appendicitis» que «Appendicitis in Pregnancy», si no preguntó por embarazo; y lo vigente antes que lo archivado."""
            titulo = [p for p in re.findall(r"[a-z0-9]{3,}", normalizar(por_capitulo[c][0][2])) if p not in ("the", "and", "archived")]
            coinciden = sum(any(t[:6] == p[:6] for p in palabras) for t in titulo)
            parecido = 2 * coinciden / (len(titulo) + len(tema)) if tema else 0
            return sum(-f[7] for f in por_capitulo[c][:4]) * (0.2 + parecido) * (0.6 if "(Archived)" in por_capitulo[c][0][2] else 1)
        mejores = sorted(por_capitulo, key=vale, reverse=True)[:2]
        mejores = mejores[:1] if len(mejores) > 1 and vale(mejores[1]) < vale(mejores[0]) * 0.45 else mejores
        salida, resta = [], MAX
        for c in mejores:
            # Si preguntó por el tratamiento, ese apartado va de primero aunque otro repita más sus palabras.
            pedidos = [f for f in db.execute("""select a.id, a.capitulo, c.titulo, c.articulo, c.dia, a.nombre, a.texto, 0 from apartado a
                                                join capitulo c on c.id=a.capitulo where a.capitulo=?""", (c,))
                       if any(p in f[5].lower() for p in palabras if p in ("treatment", "evaluation", "history", "etiology", "differential", "prognosis", "complications"))]
            suyos = [*pedidos[:2], *(f for f in por_capitulo[c] if f[0] not in {p[0] for p in pedidos[:2]})][:4 if c == mejores[0] else 2]
            viejo = " Está ARCHIVADO: ya no lo actualizan, dilo." if "(Archived)" in suyos[0][2] else ""
            salida.append(f"# {suyos[0][2]}\nStatPearls, actualizado el {suyos[0][4] or 'sin fecha'}.{viejo} {ENLACE}{suyos[0][3]}/")
            for f in suyos:
                texto = zlib.decompress(f[6]).decode()
                trozo = _lo_que_importa(texto, palabras, min(4500, resta))
                resta -= len(trozo)
                salida.append(f"## {f[5]}\n{trozo}")
                if resta < 600:
                    break
            otros = [n for (n,) in db.execute("select nombre from apartado where capitulo=?", (c,)) if n not in {f[5] for f in suyos}]
            if otros:
                salida.append(f"(También tiene: {', '.join(otros[:12])}.)")
            if resta < 600:
                break
    return "\n\n".join(salida)


def _lo_que_importa(texto: str, palabras: list[str], tope: int) -> str:
    """Si no cabe entero, los párrafos que más tocan lo que se busca, en su orden."""
    if len(texto) <= tope:
        return texto
    parrafos = texto.split("\n")
    puntos = sorted(range(len(parrafos)), key=lambda i: -sum(p[:6] in normalizar(parrafos[i]) for p in palabras) - (0.5 if i == 0 else 0))
    van, largo = set(), 0
    for i in puntos:
        if largo + len(parrafos[i]) > tope:
            continue
        van.add(i)
        largo += len(parrafos[i]) + 1
    return "\n".join(p if i in van else "…" for i, p in enumerate(parrafos) if i in van or i - 1 in van)


# ---------- En internet ----------


def _pedir(url: str, **datos) -> dict:
    pedido = urllib.request.Request(f"{url}?{urllib.parse.urlencode(datos)}", headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(pedido, timeout=15) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:  # así dicen algunas que no hay nada
            return {}
        raise Rechazada("Esa fuente no contestó. Prueba con otra.") from None
    except (OSError, ValueError):
        raise Rechazada("Esa fuente no contestó. Prueba con otra.") from None


def _sin_etiquetas(html: str) -> str:
    html = re.sub(r"(?is)<(style|script)\b.*?</\1>", "", html)
    html = re.sub(r"(?i)</t[dh]>\s*<t[dh][^>]*>", " | ", html)
    html = re.sub(r"(?i)</(?:p|div|h\d|li|tr)>|<br\s*/?>", "\n", html)
    lineas = (" ".join(x.split()) for x in unescape(re.sub(r"<[^>]+>", " ", html)).splitlines())
    return "\n".join(x for x in lineas if x.strip(" |"))


def _apartado(apartado: str) -> str:
    return apartado if apartado in APARTADOS else "dosis"


def _medicamento(nombre: str, apartado: str) -> str:
    """La ficha técnica oficial de España (AEMPS), en español."""
    que = _apartado(apartado)
    d = _pedir("https://cima.aemps.es/cima/rest/medicamentos", practiv1=nombre, comerc=1)
    con_ficha = [m for m in d.get("resultados") or [] if any(x.get("tipo") == 1 and x.get("secc") for x in m.get("docs") or [])]
    # Solo ese principio activo, y no una combinación, si se puede.
    con_ficha.sort(key=lambda m: ("/" in m["nombre"].split(" mg")[0], len(m["nombre"])))
    if not con_ficha:
        raise Rechazada("La agencia española no tiene ese principio activo. Prueba con su nombre en España (paracetamol, metamizol) o con medicamento_eeuu, en inglés.")
    vistas, salida = set(), []
    for m in con_ficha:
        forma = normalizar((m.get("formaFarmaceuticaSimplificada") or {}).get("nombre", ""))
        if forma in vistas:
            continue
        vistas.add(forma)
        c = _pedir("https://cima.aemps.es/cima/rest/docSegmentado/contenido/1", nregistro=m["nregistro"], seccion=APARTADOS[que])
        c = c if isinstance(c, list) else [c]
        texto = "\n".join(_sin_etiquetas(x.get("contenido") or "") for x in c if isinstance(x, dict)).strip()
        if texto:
            salida.append(f"# {m['nombre']}\nFicha técnica oficial, AEMPS (España). Apartado {APARTADOS[que]}, {que.replace('_', ' ')}. "
                          f"https://cima.aemps.es/cima/publico/detalle.html?nregistro={m['nregistro']}\n{texto[:6000]}")
        if len(salida) == 2 or len(vistas) == 4:  # una de tabletas y otra inyectable, por ejemplo
            break
    if not salida:
        raise Rechazada("Esa ficha no trae ese apartado. Prueba con medicamento_eeuu.")
    return "\n\n".join(salida)[:MAX]


def _fda(nombre: str, apartado: str) -> str:
    que = _apartado(apartado)
    limpio = re.sub(r'[^\w -]', " ", nombre).strip()
    d = _pedir("https://api.fda.gov/drug/label.json", search=f'openfda.generic_name:"{limpio}" AND _exists_:{_FDA[que]}', limit=3)
    for r in sorted(d.get("results") or [], key=lambda r: len((r.get("openfda") or {}).get("generic_name") or [""])):
        texto = "\n".join(r.get("boxed_warning", []) if que != "advertencias" else []) + "\n" + "\n".join(r[_FDA[que]])
        dia = r.get("effective_time", "")
        return (f"# {', '.join((r.get('openfda') or {}).get('generic_name') or [limpio])}\nEtiqueta oficial, FDA (Estados Unidos), del {dia[:4]}-{dia[4:6]}. "
                f"{que.replace('_', ' ')}.\n{' '.join(texto.split())[:MAX - 500]}")
    raise Rechazada("La FDA no tiene esa ficha con ese apartado. Usa el nombre genérico en inglés.")


def _publicado(buscar: str, guias: bool) -> str:
    limpio = re.sub(r"[^\w -]", " ", buscar).strip()
    tipo = '(PUB_TYPE:"practice guideline" OR PUB_TYPE:"guideline" OR PUB_TYPE:"consensus development conference")' if guias \
        else '(PUB_TYPE:"meta-analysis" OR PUB_TYPE:"systematic review" OR PUB_TYPE:"randomized controlled trial")'
    r = []
    for donde in ("TITLE", "TITLE_ABS"):  # que sea el tema, y no una mención
        campo = f"TITLE:({limpio})" if donde == "TITLE" else f"(TITLE:({limpio}) OR ABSTRACT:({limpio}))"
        d = _pedir("https://www.ebi.ac.uk/europepmc/webservices/rest/search", query=f"{campo} AND {tipo} AND PUB_YEAR:[2015 TO 2100] AND SRC:MED sort_date:y" if guias
                   else f"{campo} AND {tipo} AND PUB_YEAR:[2015 TO 2100] AND SRC:MED", format="json", resultType="core", pageSize=8)
        r = (d.get("resultList") or {}).get("result") or []
        if len(r) >= 2:
            break
    if not r:
        raise Rechazada("No hay nada publicado con esas palabras. Usa menos, en inglés: «neonatal sepsis».")
    salida = []
    for x in r[:6]:
        salida.append(f"# {_sin_etiquetas(x.get('title', ''))}\n{(x.get('journalInfo') or {}).get('journal', {}).get('title', '')}, {x.get('pubYear', '')}. "
                      f"Citado {x.get('citedByCount', 0)} veces. PubMed {x.get('pmid', '')}\n{_sin_etiquetas(x.get('abstractText') or 'Sin resumen.')[:1900]}")
    return "\n\n".join(salida)[:MAX]


def uptodate(buscar: str) -> str:
    return "https://www.uptodate.com/contents/search?" + urllib.parse.urlencode({"search": buscar.strip()[:120]})


def consultar_medicina(fuente: str, buscar: str, apartado: str) -> str:
    buscar = " ".join(buscar.split())
    if not buscar:
        raise Rechazada("Falta qué buscar.")
    if len(buscar) > 160 or re.search(r"\d{6,}", buscar):  # una historia clínica pegada, un documento
        raise Rechazada("Busca solo el tema médico, en pocas palabras y sin nada de un paciente.")
    if fuente == "libro":
        return _en_el_libro(buscar)
    if fuente == "medicamento":
        return _medicamento(buscar, apartado)
    if fuente == "medicamento_eeuu":
        return _fda(buscar, apartado)
    return _publicado(buscar, fuente == "guias")


def hay_libro() -> bool:
    return LIBRO.exists()


if __name__ == "__main__":  # python medicina.py paquete.tar.gz
    print(indexar(Path(sys.argv[1])))
