"""El club de lectura: qué libro lee, por dónde va y qué ha dicho de él. Nunca le cuenta más allá de donde va."""

import json
import re
import threading
import zipfile
from datetime import date
from html import unescape
from pathlib import Path
from posixpath import join, normpath
from urllib.parse import unquote

import documentos
from comun import DATOS, Imagen, Rechazada, escribir_json, leer_json, normalizar

ARCHIVO = DATOS / "club.json"
VACIO = {"libros": []}
NUMEROS = ("uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis diecisiete dieciocho diecinueve veinte "
           "veintiuno veintidos veintitres veinticuatro veinticinco veintiseis veintisiete veintiocho veintinueve treinta").split()
ORDINALES = "primero segundo tercero cuarto quinto sexto septimo octavo noveno decimo".split()
_candado = threading.Lock()

COMO = ("Cómo es el club: comentas el libro como alguien que también lo leyó y tiene opinión. La regla sagrada es no contar nada que pase después de donde va, "
        "ni insinuarlo: nada de «espera a ver», «ya verás» ni sonrisitas, y tampoco si un personaje sigue vivo o es importante. Si pregunta por algo que se "
        "aclara más adelante, dile solo que eso todavía no lo ha leído. Si pregunta quién era alguien, contesta con lo que se sabe hasta donde va. Si no "
        "conoces bien el libro, o no estás segura de en qué parte pasa algo, dilo: no inventes escenas ni citas. Antes de buscarlo en internet ten presente que "
        "los resúmenes traen el final: usa solo lo de antes. Haz una pregunta a la vez, de las que dan para hablar: qué haría en su lugar, qué le "
        "molestó, qué cree que va a pasar. Lo que opine o crea que va a pasar, guárdalo con «comentar», sin anunciarlo, y recuérdaselo cuando el libro lo "
        "confirme o lo desmienta.")


def _leer() -> dict:
    return leer_json(ARCHIVO, VACIO)


def leyendo() -> dict | None:
    """El que tiene entre manos: el último del que hablaron y no ha terminado."""
    return max((x for x in _leer()["libros"] if not x["terminado"]), key=lambda x: x["visto"], default=None)


def _cual(d: dict, libro: str) -> dict:
    b = normalizar(libro)
    suyos = [x for x in d["libros"] if b in normalizar(f"{x['titulo']} {x['autor']}")] if b else [x for x in d["libros"] if not x["terminado"]]
    if not suyos:
        raise Rechazada("No tengo ese libro." if b else "No está leyendo ninguno que sepas. Pregúntale cuál, y usa «empezar».")
    return max(suyos, key=lambda x: x["visto"])


def _ficha(x: dict) -> str:
    return json.dumps({"libro": x["titulo"], "autor": x["autor"], "va_por": x["donde"] or "el comienzo", "empezó": x["empezado"], "terminó": x["terminado"] or "todavía no",
                       "tienes_el_texto": bool(x["archivo"]), "lo_que_ha_dicho": [f"({c['donde']}) {c['texto']}" for c in x["comentarios"][-25:]] or "nada aún"},
                      ensure_ascii=False)


def lectura(accion: str, libro: str, autor: str, donde: str, texto: str) -> str:
    hoy = str(date.today())
    with _candado:
        d = _leer()
        if accion == "empezar":
            titulo = " ".join(libro.split())[:120]
            if not titulo:
                raise Rechazada("Falta qué libro es.")
            x = next((x for x in d["libros"] if normalizar(x["titulo"]) == normalizar(titulo)), None)
            if not x:
                x = {"titulo": titulo, "autor": autor.strip()[:80], "donde": "", "archivo": "", "comentarios": [], "empezado": hoy, "terminado": "", "visto": ""}
                d["libros"].append(x)
            x["donde"], x["visto"], x["terminado"] = donde.strip()[:80] or x["donde"], _ahora(), ""
            escribir_json(ARCHIVO, d)
            return f"{_ficha(x)}\n\n{COMO}"
        if accion == "ver" and not libro and not leyendo():
            return "Libros terminados: " + ("; ".join(x["titulo"] for x in d["libros"]) or "ninguno") + ". Ahora no está leyendo ninguno que sepas."
        x = _cual(d, libro)
        x["visto"] = _ahora()
        if accion == "buscar":
            escribir_json(ARCHIVO, d)
            return _buscar(x, texto)
        if accion == "voy_por":
            if not donde.strip():
                raise Rechazada("Falta por dónde va.")
            x["donde"] = donde.strip()[:80]
        elif accion == "comentar":
            if not texto.strip():
                raise Rechazada("Falta qué dijo.")
            x["comentarios"] = [*x["comentarios"], {"donde": x["donde"] or "al comienzo", "texto": " ".join(texto.split())[:400], "dia": hoy}][-150:]
            escribir_json(ARCHIVO, d)
            return "Guardado. No lo anuncies."
        elif accion == "terminar":
            x["terminado"], x["donde"] = hoy, "el final"
        escribir_json(ARCHIVO, d)
    return f"{_ficha(x)}\n\n" + (COMO if accion != "terminar" else "Ya lo terminó: ahora puedes hablar del libro entero. Pregúntale qué le pareció el final.")


def _ahora() -> str:
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")


def enlazar(p: Path) -> str:
    if p.suffix.lower() not in (".pdf", ".epub", ".docx", ".txt", ".md"):
        raise Rechazada("Puedo leer libros en PDF, EPUB, Word o texto.")
    with _candado:
        d = _leer()
        x = _cual(d, "")
        if len(_paginas(p)) == 0:
            raise Rechazada("Ese archivo no tiene texto que se pueda leer: serán fotos de las páginas, o tiene protección.")
        x["archivo"] = str(p)
        escribir_json(ARCHIVO, d)
    return f"Listo: para «{x['titulo']}» puedes buscar en {p.name}, solo hasta donde va."


# ---------- El texto del libro, hasta donde va ----------


def _epub(p: Path) -> list[str]:
    with zipfile.ZipFile(p) as z:
        raiz = re.search(r'full-path="([^"]+)"', z.read("META-INF/container.xml").decode("utf-8", "replace"))[1]
        opf, base = z.read(raiz).decode("utf-8", "replace"), raiz.rpartition("/")[0]
        archivos = {}
        for item in re.findall(r"<(?:\w+:)?item\b[^>]*>", opf):
            datos = dict(re.findall(r'([\w-]+)="([^"]*)"', item))
            archivos[datos.get("id")] = normpath(join(base, unquote(datos.get("href", ""))))
        partes = []
        for id_ in re.findall(r'<(?:\w+:)?itemref\b[^>]*idref="([^"]+)"', opf):
            if archivos.get(id_) in z.namelist():
                crudo = z.read(archivos[id_]).decode("utf-8", "replace")
                crudo = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", "", crudo)
                crudo = re.sub(r"(?i)</(?:p|div|h\d|li|tr)>|<br\s*/?>", "\n", crudo)
                partes.append(unescape(re.sub(r"<[^>]+>", "", crudo)))
        return partes


def ficha_de(p: Path) -> tuple[str, str]:
    """(título, autor) según el propio archivo. Si no los trae, el nombre del archivo."""
    if p.suffix.lower() == ".epub":
        try:
            with zipfile.ZipFile(p) as z:
                opf = z.read(re.search(r'full-path="([^"]+)"', z.read("META-INF/container.xml").decode("utf-8", "replace"))[1]).decode("utf-8", "replace")
            titulo, autor = (unescape(m[1]).strip() if (m := re.search(rf"<dc:{c}\b[^>]*>([^<]+)<", opf)) else "" for c in ("title", "creator"))
            if titulo:
                return titulo[:120], autor[:80]
        except (zipfile.BadZipFile, KeyError, TypeError, OSError):
            pass
    return p.stem.replace("_", " ")[:120], ""


def va_leyendo(p: Path, titulo: str, autor: str, donde: str) -> None:
    """Lo que leyó en voz alta también cuenta para el club."""
    with _candado:
        d = _leer()
        x = next((x for x in d["libros"] if x["archivo"] == str(p) or normalizar(x["titulo"]) == normalizar(titulo)), None)
        if not x:
            x = {"titulo": titulo, "autor": autor, "donde": "", "archivo": "", "comentarios": [], "empezado": str(date.today()), "terminado": "", "visto": ""}
            d["libros"].append(x)
        x["archivo"], x["visto"] = str(p), _ahora()
        if not x["terminado"]:
            x["donde"] = donde
        escribir_json(ARCHIVO, d)


def _paginas(p: Path) -> list[str]:
    tipo = p.suffix.lower()
    try:
        if tipo == ".epub":
            paginas = _epub(p)
        elif tipo == ".pdf":
            paginas = documentos.paginas_pdf(p)[0]
        else:
            paginas = [documentos.leer(p) if tipo == ".docx" else p.read_text(encoding="utf-8", errors="replace")]
    except (zipfile.BadZipFile, KeyError, TypeError):
        raise Rechazada("No pude abrir ese libro: está dañado o tiene protección.") from None
    return [t for t in paginas if not isinstance(t, Imagen) and t.strip()]


def _romano(n: int) -> str:
    salida = ""
    for v, r in ((100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        salida, n = salida + r * (n // v), n % v
    return salida


def _titulo_de(n: int) -> re.Pattern:
    """Cómo puede venir escrito el título del capítulo `n`."""
    formas = [str(n), _romano(n)] + ([NUMEROS[n - 1]] if n <= len(NUMEROS) else []) + ([ORDINALES[n - 1]] if n <= len(ORDINALES) else [])
    return re.compile(rf"(?:capitulo|chapter|cap\.?)?\s*(?:{'|'.join(formas)})(?:\s*[.:–—-].{{0,60}}|\s.{{0,60}})?")


def hasta(paginas: list[str], donde: str) -> str | None:
    """El texto que ya leyó. None si no se sabe dónde cortar: antes que adivinar, no se mira."""
    t, entero = normalizar(donde), "\n".join(paginas)
    if m := re.search(r"(\d{1,3}(?:[.,]\d+)?) ?(?:%|por ?ciento)", t):
        return entero[:int(len(entero) * min(100.0, float(m[1].replace(",", "."))) / 100)]
    if (m := re.search(r"\bpag(?:ina)?s?\.? ?(\d+)", t)) and len(paginas) > 30:  # las del archivo van igual o por delante de las impresas
        return "\n".join(paginas[:int(m[1])])
    palabras = t.split()
    n = next((int(p) for p in palabras if p.isdigit()), 0) or next((NUMEROS.index(p) + 1 for p in palabras if p in NUMEROS), 0) \
        or next((ORDINALES.index(p) + 1 for p in palabras if p in ORDINALES), 0)
    if not n or "parte" in t:
        return None
    lineas, donde_va, posiciones = entero.splitlines(keepends=True), 0, {n: [], n + 1: []}
    for linea in lineas:
        limpia = normalizar(linea).strip(" .:*#")
        if 0 < len(limpia) < 80:
            for k in posiciones:
                if _titulo_de(k).fullmatch(limpia):
                    posiciones[k].append(donde_va)
        donde_va += len(linea)
    # En el índice los títulos van uno tras otro; el capítulo de verdad trae texto antes del siguiente.
    for desde in posiciones[n]:
        fin = next((q for q in posiciones[n + 1] if q > desde), None)
        if fin and fin - desde > 1500:
            return entero[:fin]
    return None


def _buscar(x: dict, que: str) -> str:
    if not x["archivo"] or not Path(x["archivo"]).exists():
        raise Rechazada("No tienes el texto de este libro. Contesta con lo que sepas, sin pasarte de donde va, o pídele el PDF o EPUB si lo tiene en el PC.")
    leido = "\n".join(_paginas(Path(x["archivo"]))) if x["terminado"] else hasta(_paginas(Path(x["archivo"])), x["donde"])
    if leido is None:
        raise Rechazada(f"No se sabe en qué punto del archivo va «{x['donde'] or 'el comienzo'}», así que no miraste para no contarle de más. "
                        "Pregúntale por qué capítulo, página o porcentaje va.")
    palabras = re.findall(r"\w{3,}", normalizar(que))
    if not palabras:
        raise Rechazada("Falta qué buscar.")
    trozos = [t for t in re.findall(r"(?s).{1,900}(?:\n|$)", leido) if t.strip()]
    puntos = sorted(((sum(p[:7] in normalizar(t) for p in palabras), i) for i, t in enumerate(trozos)), key=lambda z: (-z[0], z[1]))
    mejores = sorted(i for n, i in puntos[:6] if n)
    return "Solo de lo que ya leyó:\n\n" + "\n…\n".join(trozos[i].strip() for i in mejores) if mejores else "Eso no aparece en lo que ha leído hasta ahora."
