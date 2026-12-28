"""Lo que la asistente sabe de quien la usa: un archivo de texto, un dato por línea, que se ve y edita en Ajustes."""

import re
import threading
from difflib import SequenceMatcher

import vuelta
from comun import CASA, Rechazada, normalizar

ARCHIVO = CASA / ".lena" / "sobre_ti.txt"
MAX_DATOS, MAX_LARGO = 150, 300
SECRETOS = re.compile(r"contrasen|password|\bclaves?\b|\bpin\b|\bcvv\b|\btoken|\d(?:[ -]?\d){11,}")
_candado = threading.Lock()


def leer() -> list[str]:
    try:
        return [d for linea in ARCHIVO.read_text(encoding="utf-8-sig").splitlines() if (d := linea.strip())]
    except FileNotFoundError:
        return []


def nombre() -> str:
    """Cómo se llama, si está entre lo que sabe."""
    return next((m[1].strip() for d in leer() if (m := re.match(r"Se llama ([\w ]+)", d))), "")


def _escribir(datos: list[str]) -> None:
    ARCHIVO.parent.mkdir(exist_ok=True)
    if ARCHIVO.exists():  # por si se borra algo sin querer
        ARCHIVO.replace(ARCHIVO.with_suffix(".anterior.txt"))
    ARCHIVO.write_text("\n".join(datos) + "\n", encoding="utf-8")


def _volver_a(antes: list[str], despues: list[str]):
    def volver() -> str:
        with _candado:
            if leer() != despues:
                raise Rechazada("Lo que sé cambió después, así que mejor lo revisas en Ajustes.")
            _escribir(antes)
        return "Lo que sé de ti quedó como estaba."
    return volver


def reemplazar_todo(texto: str) -> bool:
    """Lo que se escribió en Ajustes. Devuelve si cambió algo."""
    datos = [d[:MAX_LARGO] for linea in texto.splitlines() if (d := " ".join(linea.split()))][:MAX_DATOS]
    with _candado:
        if datos == leer():
            return False
        _escribir(datos)
        return True


def _cual(dato: str, datos: list[str]) -> int:
    """La posición del dato guardado que más se parece."""
    buscado = normalizar(dato)
    puntos = [1.0 if buscado and buscado in normalizar(d) else SequenceMatcher(None, buscado, normalizar(d)).ratio()
              for d in datos]
    mejor = max(puntos, default=0)
    if mejor < 0.6 or puntos.count(mejor) > 1:
        raise Rechazada("No encontré ese dato, o hay varios parecidos. Cópialo entero, tal como lo sabes.")
    return puntos.index(mejor)


def recordar(dato: str, reemplaza: str) -> str:
    dato = " ".join(dato.split())
    if not dato or len(dato) > MAX_LARGO:
        raise Rechazada("Resume el dato en una frase corta.")
    if SECRETOS.search(normalizar(dato)):
        raise Rechazada("No guardo claves, contraseñas ni números de tarjeta. Dile que use un gestor de contraseñas.")
    with _candado:
        datos = leer()
        antes = list(datos)
        if reemplaza.strip():
            datos[_cual(reemplaza, datos)] = dato
        elif any(SequenceMatcher(None, normalizar(dato), normalizar(d)).ratio() > 0.95 for d in datos):
            return "Ya lo sabías."
        elif len(datos) >= MAX_DATOS:
            raise Rechazada("Ya no caben más datos. Pídele que borre alguno en Ajustes.")
        else:
            datos.append(dato)
        _escribir(datos)
    vuelta.anotar("guardar un dato tuyo", _volver_a(antes, datos))
    return f"Guardado: {dato}"


def olvidar(dato: str) -> str:
    with _candado:
        datos = leer()
        antes = list(datos)
        quitado = datos.pop(_cual(dato, datos))
        _escribir(datos)
    vuelta.anotar("olvidar un dato tuyo", _volver_a(antes, datos))
    return f"Olvidado: {quitado}"


def lo_dijo(dato: str, dicho: list[str]) -> bool:
    """La mayoría de las palabras del dato salieron de la boca del usuario, y no de un correo o una página."""
    suyas = [p[:4] for p in re.findall(r"\w{4,}|\d+", normalizar(" ".join(dicho)))]
    palabras = [p[:4] for p in re.findall(r"\w{4,}|\d+", normalizar(dato))]
    return bool(palabras) and sum(p in suyas for p in palabras) >= 0.6 * len(palabras)
