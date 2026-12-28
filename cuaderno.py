"""El cuaderno de sus historias: personajes, lugares, ideas y el texto que va escribiendo, que es un Word suyo."""

import json
import re
import threading
import time
from datetime import date
from pathlib import Path

import documentos
from comun import DATOS, Rechazada, escribir_json, leer_json, normalizar

ARCHIVO = DATOS / "historias.json"
VACIO = {"activa": "", "historias": []}
TIPOS = ("personaje", "lugar", "trama", "idea", "regla del mundo", "pendiente")
MAX_NOTA, FINAL = 1500, 2500  # letras: lo más que guarda de cada cosa, y cuánto del final del texto lee para saber en qué va
_candado = threading.Lock()
CERCA = 20 * 60  # segundos desde que se usó el cuaderno, y siguen con eso
_usado = -CERCA

COMO = ("Cómo trabajas con quien escribe: es su historia y su voz, no la tuya. Si te dice una frase o un párrafo para mejorarlo, di primero en pocas palabras "
        "qué es lo que no funciona (ritmo, repetición, algo explicado que se podría mostrar, un diálogo que nadie diría), y dale una o dos versiones completas, "
        "con sus palabras y su tono, no más adornadas. Si ya está bien, díselo y no la toques. Cuando escoja una, pregúntale o entiende dónde va: donde tiene el "
        "cursor, con escribir_texto; al final de su texto, con historia y «escribir». Escribe solo lo que aprobó. Si pide ideas, dale dos o tres que se "
        "distingan de verdad, que salgan de lo que ya hay en el cuaderno y tengan consecuencias para algún personaje; nada de lo primero que se le ocurriría "
        "a cualquiera. Propón tú también cuando veas un hueco, una contradicción con lo anotado o un personaje olvidado. Opina con franqueza: si algo no "
        "convence, dilo y di por qué. Lo que decida sobre un personaje, un lugar o la trama, anótalo con «anotar» sin anunciarlo; lo que solo propusiste tú, no.")


def en_eso() -> bool:
    """Si están con una historia: ahí piensa en voz alta, y hay que darle tiempo."""
    return time.monotonic() - _usado < CERCA


def _leer() -> dict:
    return leer_json(ARCHIVO, VACIO)


def _activa(d: dict, titulo: str = "") -> dict:
    buscada = normalizar(titulo) or normalizar(d["activa"])
    h = next((h for h in d["historias"] if normalizar(h["titulo"]) == buscada), None) \
        or next((h for h in d["historias"] if buscada and buscada in normalizar(h["titulo"])), None)
    if not h:
        hay = ", ".join(h["titulo"] for h in d["historias"])
        raise Rechazada(f"No hay una historia con ese nombre. Hay: {hay}." if hay else "Todavía no hay ninguna historia. Pregúntale cómo se llama y usa «empezar».")
    global _usado
    d["activa"], _usado = h["titulo"], time.monotonic()
    return h


def archivo() -> Path:
    return Path(_activa(_leer())["archivo"])


def _texto(p: Path) -> str:
    if not p.exists():
        return ""
    if p.suffix.lower() in (".txt", ".md"):
        return p.read_text(encoding="utf-8", errors="replace")
    leido = documentos.leer(p)
    return leido if isinstance(leido, str) else ""


def _nota(n: dict) -> str:
    return f"{n['nombre']}: {n['texto']}" if n["nombre"] else n["texto"]


def _resumen(h: dict) -> str:
    texto = _texto(Path(h["archivo"]))
    r = {"historia": h["titulo"], "de_qué_va": h["de"], "archivo": h["archivo"], "palabras": len(texto.split())}
    for t in TIPOS:
        if suyas := [_nota(n) for n in h["notas"] if n["tipo"] == t]:
            r[t] = suyas[-40:]
    if texto.strip():
        r["así_termina_por_ahora"] = texto.strip()[-FINAL:]
    return json.dumps(r, ensure_ascii=False)


def historia(accion: str, titulo: str, tipo: str, nombre: str, texto: str, carpeta: Path | None = None) -> str:
    with _candado:
        d = _leer()
        if accion == "empezar":
            titulo = " ".join(re.sub(r'[\\/:*?"<>|]', " ", titulo).split())[:80]
            if not titulo:
                raise Rechazada("Falta el título, aunque sea provisional.")
            if any(normalizar(h["titulo"]) == normalizar(titulo) for h in d["historias"]):
                return f"Esa ya existe. {_resumen(_activa(d, titulo))}\n\n{COMO}"
            h = {"titulo": titulo, "de": texto[:MAX_NOTA], "archivo": str((carpeta or Path.home()) / f"{titulo}.docx"), "notas": []}
            d["historias"].append(h)
            d["activa"] = titulo
            escribir_json(ARCHIVO, d)
            _activa(d)
            return f"Listo el cuaderno de «{titulo}». El texto quedará en {h['archivo']}; si ya lo tiene empezado en un archivo, usa «enlazar».\n\n{COMO}"
        h = _activa(d, titulo)
        if accion == "ver":
            escribir_json(ARCHIVO, d)
            return f"{_resumen(h)}\n\n{COMO}"
        if accion == "buscar":
            return _buscar(h, texto or nombre)
        nombre, texto = " ".join(nombre.split())[:80], " ".join(texto.split())[:MAX_NOTA]
        misma = next((n for n in h["notas"] if nombre and normalizar(n["nombre"]) == normalizar(nombre) and (n["tipo"] == tipo or accion == "borrar")), None)
        if accion == "anotar":
            if not texto:
                raise Rechazada("Falta qué anotar.")
            if misma:
                misma["texto"] = f"{misma['texto']} {texto}"[-MAX_NOTA:]
            else:
                h["notas"].append({"tipo": tipo if tipo in TIPOS else "idea", "nombre": nombre, "texto": texto, "dia": str(date.today())})
            dice = "Anotado en el cuaderno."
        else:  # borrar
            misma = misma or next((n for n in reversed(h["notas"]) if normalizar(texto or nombre) in normalizar(_nota(n))), None)
            if not misma:
                raise Rechazada("Eso no está en el cuaderno.")
            h["notas"].remove(misma)
            dice = f"Borré del cuaderno: {_nota(misma)[:120]}"
        escribir_json(ARCHIVO, d)
    return dice


def _buscar(h: dict, que: str) -> str:
    """Para «¿de qué color eran sus ojos?»: en las notas y en lo que ya escribió."""
    palabras = [p for p in re.findall(r"\w{3,}", normalizar(que))]
    if not palabras:
        raise Rechazada("Falta qué buscar.")

    def puntos(t: str) -> int:
        t = normalizar(t)
        return sum(p[:6] in t for p in palabras)
    parrafos = [p.strip() for p in _texto(Path(h["archivo"])).splitlines() if p.strip()]
    notas = sorted(((puntos(_nota(n)), i, f"[{n['tipo']}] {_nota(n)}") for i, n in enumerate(h["notas"])), key=lambda x: (-x[0], -x[1]))
    hallados = sorted(((puntos(p), i) for i, p in enumerate(parrafos)), key=lambda x: (-x[0], x[1]))
    salida = [t for n, _, t in notas[:6] if n] + [f"[en el texto] {parrafos[i][:900]}" for n, i in hallados[:6] if n]
    return "\n\n".join(salida)[:9000] or "Eso no aparece ni en el cuaderno ni en el texto."


def enlazar(p: Path) -> str:
    if p.suffix.lower() not in (".docx", ".txt", ".md"):
        raise Rechazada("El texto de una historia puede ser Word, .txt o .md.")
    with _candado:
        d = _leer()
        h = _activa(d)
        h["archivo"] = str(p)
        escribir_json(ARCHIVO, d)
        return f"«{h['titulo']}» ahora es ese archivo. {_resumen(h)}"


def agregar_texto(p: Path, texto: str) -> str:
    """Al final de su texto, con la misma letra y sangría de lo que ya hay."""
    parrafos = [x.strip() for x in texto.splitlines() if x.strip()]
    if not parrafos:
        raise Rechazada("Falta el texto.")
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        if p.suffix.lower() != ".docx":
            antes = p.read_text(encoding="utf-8") if p.exists() else ""
            p.write_text((antes.rstrip() + "\n\n" if antes.strip() else "") + "\n\n".join(parrafos) + "\n", encoding="utf-8")
        elif p.exists():
            documentos.agregar_a_word(p, parrafos)
        else:
            documentos.escribir_word("\n".join([f"# {p.stem}", *parrafos]), p)
    except PermissionError:
        raise Rechazada("Ese Word está abierto y no deja guardar. Si tiene el cursor donde va, escríbelo con escribir_texto.") from None
    return f"Quedó al final de {p.name}."
