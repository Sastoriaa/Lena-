"""Los apuntes de estudio del usuario: una copia de cada documento y un buscador que da el apartado y la página."""

import json
import math
import re
import shutil
import threading
from collections import Counter
from datetime import date
from difflib import SequenceMatcher, get_close_matches
from functools import lru_cache
from pathlib import Path

import documentos
import sentido
from comun import CASA, Imagen, Rechazada, normalizar

CARPETA = CASA / ".lena" / "apuntes"
TIPOS = {".pdf", ".docx", ".pptx", ".md", ".txt"}
LARGO, MAX_RESPUESTA, MAX_MB = 1100, 9000, 60
CERCA = 0.84  # medido: lo que no tiene nada que ver con los apuntes no pasa de 0.83
VACIAS = set("""a al ante con como cual cuales cuando de del desde donde e el ella en entre es esa ese eso esta este esto
hay la las le lo los mas me mi mis muy no o para pero por porque que se segun ser si sin sobre son su sus te tu un una uno y
ya tengo dime explicame hablame apuntes compendio""".split())
# «1.4 bis. Clínica base», «I · Parte 2. Shock», «BLOQUE 2 · Infecciones»
_APARTADO = re.compile(r"\d{1,2}(?:\.\d{1,2}){1,2}\.?(?: (?:bis|ter|qu[aá]ter)\.?)? +[¿A-ZÁÉÍÓÚÑ]")
_PARTE = re.compile(r"(?:BLOQUE|PARTE|Bloque|Parte) [IVX\d]+\b|[IVX]+ · Parte \d+|(?i:glosario|bibliograf[ií]a|referencias)\b")
_PEGADO = re.compile(r"\s#+ (?=(?:[IVX]+ · )?(?:parte|bloque) )", re.I)  # un título que quedó al final de un párrafo
_candado = threading.Lock()


def _palabras(texto: str) -> list[str]:
    """Raíces de siete letras, para que «deshidratado» encuentre «deshidratación»; y «plan_b» junto."""
    todas = re.findall(r"[^\W_]+", normalizar(texto))
    juntas = [f"{a}_{b}" for a, b in zip(todas, todas[1:]) if len(b) == 1 and len(a) > 2 and a not in VACIAS]
    return [p[:7] for p in todas if p not in VACIAS and (len(p) > 1 or p.isdigit())] + juntas


def _paginas(p: Path) -> tuple[list[str], set[str]]:
    """El texto de cada página y los títulos que trae marcados el documento."""
    if p.suffix.lower() == ".pdf":
        return documentos.paginas_pdf(p)
    if p.suffix.lower() in (".md", ".txt"):
        texto = p.read_text(encoding="utf-8", errors="replace")
        titulos = {t.strip() for t in re.findall(r"^#+ +(.+)$", texto, re.M)}
        return [re.sub(r"^#+ +|\*\*", "", texto, flags=re.M)], titulos
    texto = documentos.leer(p)
    laminas = re.split(r"\[Diapositiva \d+\]\n", texto)
    return (laminas[1:] if len(laminas) > 1 else [texto]), documentos.titulos_word(p) if p.suffix.lower() == ".docx" else set()


def _trozos(paginas: list[str], titulos: set[str]) -> list[dict]:
    marcados = {normalizar(t) for t in titulos}
    trozos, lineas, parte, apartado, pagina = [], [], "", "", 1

    def cerrar():
        cuerpo = "\n".join(lineas).strip()
        if len(cuerpo) > 60 and not re.match(r"(?i)bibliograf|referencias", parte):  # las líneas de un índice no traen nada debajo
            trozos.append({"pagina": pagina, "apartado": " › ".join(x for x in (parte, apartado) if x), "texto": cuerpo})
        lineas.clear()

    for n, texto in enumerate(paginas, 1):
        for linea in map(str.strip, _PEGADO.sub("\n", texto).splitlines()):
            if not linea:
                continue
            es_parte = len(linea) < 110 and _PARTE.match(linea)
            if es_parte or (len(linea) < 140 and (_APARTADO.match(linea) or normalizar(linea) in marcados)):
                cerrar()
                titulo = re.sub(r"[ .]{3,}\d*$", "", linea)
                parte, apartado = (titulo, "") if es_parte else (parte, titulo)
                pagina = n
                continue
            if sum(map(len, lineas)) > LARGO:
                cerrar()
            if not lineas:
                pagina = n
            lineas.append(linea)
    cerrar()
    return trozos


def agregar(p: Path) -> str:
    if p.suffix.lower() not in TIPOS:
        raise Rechazada("Puedo estudiar PDF, Word, PowerPoint y texto.")
    if p.stat().st_size > MAX_MB * 1_000_000:
        raise Rechazada(f"Ese archivo pesa más de {MAX_MB} MB; saca solo los capítulos que necesites.")
    paginas, titulos = _paginas(p)
    trozos = [] if isinstance(paginas[0], Imagen) else _trozos(paginas, titulos)
    if not trozos:
        raise Rechazada("Ese documento no tiene texto que se pueda leer; quizá son fotos de las páginas.")
    with _candado:
        CARPETA.mkdir(parents=True, exist_ok=True)
        if p.parent != CARPETA:
            shutil.copy2(p, CARPETA / p.name)
        ficha = {"archivo": p.name, "fecha": date.fromtimestamp(p.stat().st_mtime).isoformat(),
                 "paginas": len(paginas), "trozos": trozos}
        (CARPETA / f"{p.name}.json").write_text(json.dumps(ficha, ensure_ascii=False), encoding="utf-8")
    return f"Agregué {_titulo(p.name)}, de {len(paginas)} páginas, a los apuntes."


def _titulo(archivo: str) -> str:
    return re.sub(r"[_\s]+", " ", Path(archivo).stem).strip()


def _huella() -> tuple:
    return tuple(sorted((f.name, f.stat().st_mtime_ns) for f in CARPETA.glob("*.json"))) if CARPETA.exists() else ()


@lru_cache(maxsize=1)
def _indice(huella: tuple) -> tuple[list[dict], list[Counter], Counter, float]:
    fichas = [json.loads((CARPETA / nombre).read_text(encoding="utf-8")) for nombre, _ in huella]
    trozos = [{**t, "archivo": f["archivo"], "fecha": f["fecha"], "orden": n}
              for f in fichas for n, t in enumerate(f["trozos"])]
    # El título del apartado pesa más: ahí está el tema, que el texto a menudo solo nombra con siglas.
    bolsas = [Counter(_palabras(t["texto"]) + 3 * _palabras(t["apartado"]) + _palabras(_titulo(t["archivo"])))
              for t in trozos]
    en_cuantos = Counter(p for b in bolsas for p in b)
    return trozos, bolsas, en_cuantos, sum(b.total() for b in bolsas) / max(1, len(bolsas))


def lista() -> list[str]:
    fichas = [json.loads((CARPETA / n).read_text(encoding="utf-8")) for n, _ in _huella()]
    return [f"{_titulo(f['archivo'])} ({f['paginas']} páginas, {f['fecha']})" for f in fichas]


def textos() -> list[str]:
    """Lo que se compara por significado: cada trozo con el nombre de su apartado."""
    return [f"{t['apartado']}\n{t['texto']}" for t in _indice(_huella())[0]]


def _juntar(por_palabras: list[tuple[float, int]], cerca) -> list[int]:
    """Los siete mejores entre lo que coincide en palabras y lo que quiere decir lo mismo. Suma puestos, porque sus puntos no se comparan."""
    puestos: Counter = Counter()
    for lugar, (x, n) in enumerate(por_palabras[:20]):
        if x > 0.45 * por_palabras[0][0]:
            puestos[n] += 1 / (10 + lugar)
    if cerca is not None:
        for lugar, n in enumerate((-cerca).argsort()[:20].tolist()):
            if cerca[n] >= CERCA:
                puestos[n] += 1 / (10 + lugar)
    return [n for n, _ in puestos.most_common(7)]


def consultar_apuntes(busqueda: str) -> str:
    trozos, bolsas, en_cuantos, media = _indice(_huella())
    if not trozos:
        raise Rechazada("Todavía no hay apuntes. Pídele un documento y agrégalo con agregar_apunte.")
    pedidas = set()
    for p in _palabras(busqueda):
        # Una palabra mal oída se cambia por la más parecida que sí está en los apuntes.
        pedidas |= {p} if p in en_cuantos else set(get_close_matches(p, en_cuantos, 1, 0.8))
    puntos = []
    for n, bolsa in enumerate(bolsas):
        total = 0.0
        for p in pedidas:
            if veces := bolsa[p]:
                rareza = math.log(1 + (len(bolsas) - en_cuantos[p] + 0.5) / (en_cuantos[p] + 0.5))
                total += rareza * veces * 2.2 / (veces + 1.2 * (0.3 + 0.7 * bolsa.total() / media))
        puntos.append((total, n))
    mejores = _juntar([(x, n) for x, n in sorted(puntos, reverse=True) if x > 0], sentido.cercania("apuntes", textos(), busqueda))
    if not mejores:
        return "Eso no aparece en los apuntes."
    elegidos: dict[int, None] = {}
    for n in mejores:
        elegidos[n] = None
        # Una tabla o un tratamiento suele seguir en el trozo de al lado.
        if n + 1 < len(trozos) and trozos[n + 1]["archivo"] == trozos[n]["archivo"] \
                and trozos[n + 1]["apartado"] == trozos[n]["apartado"]:
            elegidos[n + 1] = None
    partes, largo = [], 0
    for n in elegidos:
        t = trozos[n]
        parte = f"[{_titulo(t['archivo'])}, página {t['pagina']} — {t['apartado'] or 'sin título'}]\n{t['texto']}"
        if largo + len(parte) > MAX_RESPUESTA:
            break
        partes.append(parte)
        largo += len(parte)
    return "\n\n".join(partes)


def cual(documento: str) -> Path:
    """La copia guardada del documento que más se parece a ese nombre."""
    buscado, fichas = normalizar(documento), [n.removesuffix(".json") for n, _ in _huella()]
    puntos = {f: SequenceMatcher(None, buscado, normalizar(_titulo(f))).ratio() + (buscado in normalizar(_titulo(f)))
              for f in fichas}
    mejor = max(puntos, key=puntos.get, default=None)
    if not mejor or puntos[mejor] < 0.45:
        raise Rechazada(f"No tengo ese apunte. Hay: {'; '.join(map(_titulo, fichas)) or 'ninguno'}.")
    return CARPETA / mejor


def quitar_apunte(documento: str) -> str:
    p = cual(documento)
    with _candado:
        for f in (p, p.with_name(p.name + ".json")):
            f.unlink(missing_ok=True)
    sentido.olvidar("apuntes", textos())
    return f"Quité {_titulo(p.name)} de los apuntes. El archivo original sigue donde estaba."
