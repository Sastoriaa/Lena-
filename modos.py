"""«Modo estudio», «modo juego» y los que invente: varias cosas a la vez con dos palabras.

Un modo no cambia los ajustes: los tapa mientras dura. Si Lena se cierra, al volver a abrir todo está como siempre.
"""

import json
import logging
import re
import threading
import time
from difflib import SequenceMatcher

from comun import DATOS, Rechazada, normalizar

ARCHIVO = DATOS / "modos.json"
VACIO = {"avisos": True, "musica": "", "abrir": [], "cerrar": [], "volumen": -1, "esconderse": False, "descanso": -1}
DE_FABRICA = {
    "estudio": VACIO | {"avisos": False, "musica": "concentración", "descanso": 50},
    "juego": VACIO | {"avisos": False, "esconderse": True, "descanso": 0},
}
NORMAL = {"normal", "ninguno", "de siempre", ""}
MAXIMO = 20
activo: dict | None = None  # {"nombre", "hasta" (0 si no acaba solo), "puso_musica", "volumen_antes", "se_escondio", **el modo}
_candado = threading.RLock()


def hacer(orden: str, /, **argumentos) -> str:  # herramientas.py lo reemplaza
    raise NotImplementedError


def al_cambiar() -> None:  # y el servidor, este: lo muestra en la ventana
    pass


def leer() -> dict[str, dict]:
    try:
        suyos = {str(n): VACIO | dict(m) for n, m in json.loads(ARCHIVO.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, TypeError, AttributeError):
        suyos = {}
    return DE_FABRICA | suyos


def _escribir(suyos: dict) -> None:
    nuevo = ARCHIVO.with_suffix(".nuevo")
    nuevo.write_text(json.dumps(suyos, ensure_ascii=False, indent=1), encoding="utf-8")
    nuevo.replace(ARCHIVO)


def _suyos() -> dict:
    return {n: m for n, m in leer().items() if DE_FABRICA.get(n) != m}


def _limpio(nombre: str) -> str:
    return re.sub(r"^(?:el )?modo (?:de )?", "", " ".join(re.sub(r"[^\w\s]", " ", nombre.lower()).split()))[:30].strip()


def es_normal(nombre: str) -> bool:
    return normalizar(_limpio(nombre)) in NORMAL


def cual(nombre: str) -> str | None:
    """El que se llama así: «estudiar» es «estudio»."""
    buscado, todos = normalizar(_limpio(nombre)), leer()
    puntos = {n: SequenceMatcher(None, buscado, normalizar(n)).ratio() for n in todos}
    mejor = max(puntos, key=puntos.get)
    return mejor if puntos[mejor] >= 0.75 or len(buscado) > 3 and normalizar(mejor).startswith(buscado[:5]) else None


# ---------- Entrar y salir ----------

def _abrir(que: str) -> None:
    if "://" in que or re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", que) and not re.search(r"\.(?:pdf|docx?|xlsx?|pptx?|txt|md)$", que, re.I):
        hacer("abrir_web", url=que, mostrar=True)
    elif re.search(r"[\\/]", que):
        hacer("abrir_archivo", ruta=que, mostrar=True)
    else:
        hacer("abrir_aplicacion", nombre=que)


def entrar(nombre: str, minutos: int = 0) -> str:
    """Lo pone todo como lo pide el modo. Devuelve lo que no salió bien; vacío si todo salió."""
    global activo
    elegido = cual(nombre)
    if not elegido:
        raise Rechazada(f"No hay un modo que se llame así. Hay: {', '.join(leer())}. Si quiere uno nuevo, pregúntale qué debe hacer y créalo con guardar_modo.")
    if activo and activo["nombre"] == elegido:  # ya estaba: a lo sumo, cambia cuánto dura
        activo["hasta"] = time.time() + minutos * 60 if minutos > 0 else activo["hasta"]
        al_cambiar()
        return ""
    salir()
    m, fallos = leer()[elegido], []

    def probar(que: str, accion) -> bool:
        try:
            accion()
            return True
        except (Rechazada, OSError) as e:
            logging.warning("Modo %s: %s: %s", elegido, que, e)
            fallos.append(que)
            return False

    with _candado:
        activo = {**m, "nombre": elegido, "hasta": time.time() + minutos * 60 if minutos > 0 else 0.0, "puso_musica": False,
                  "volumen_antes": None, "se_escondio": False}
        estado = activo
    al_cambiar()
    for que in m["cerrar"]:
        try:
            hacer("controlar_ventana", accion="cerrar", nombre=que)
        except Rechazada as e:
            if "sigue abierta" in str(e):  # si no estaba abierta, ya está como se quería
                fallos.append(f"cerrar {que}")
    for que in m["abrir"]:
        probar(f"abrir {que}", lambda: _abrir(que))
    if m["volumen"] >= 0:
        def poner_volumen() -> None:
            antes = int(hacer("volumen_actual"))
            hacer("ajustar_volumen", porcentaje=m["volumen"])
            estado["volumen_antes"] = antes
        probar("poner el volumen", poner_volumen)
    if m["musica"]:
        def poner_musica() -> None:
            if hacer("mi_musica", que="sonando").startswith("{"):
                return  # ya tenía algo puesto: eso no se le cambia
            hacer("poner_musica", busqueda=m["musica"], tipo="ambiente")
            estado["puso_musica"] = True
        probar("poner la música", poner_musica)
    if m["esconderse"]:
        estado["se_escondio"] = probar("esconderme", lambda: hacer("arreglarse", accion="esconderse"))
    return f"Quedó el modo {elegido}, pero no pude {' ni '.join(fallos)}." if fallos else ""


def salir() -> str:
    """Vuelve a lo de siempre. Devuelve el modo del que salió, o vacío si no había."""
    global activo
    with _candado:
        antes, activo = activo, None
    if not antes:
        return ""
    for hay, orden, argumentos in ((antes["puso_musica"], "controlar_sonido", {"accion": "pausar"}),
                                   (antes["volumen_antes"] is not None, "ajustar_volumen", {"porcentaje": antes["volumen_antes"]}),
                                   (antes["se_escondio"], "arreglarse", {"accion": "aparecer"})):
        if hay:
            try:
                hacer(orden, **argumentos)
            except (Rechazada, OSError) as e:
                logging.warning("Al salir del modo %s: %s", antes["nombre"], e)
    al_cambiar()
    return antes["nombre"]


def vencido(ahora: float) -> bool:
    return bool(activo and activo["hasta"] and ahora >= activo["hasta"])


def sin_avisos() -> bool:
    return bool(activo and not activo["avisos"])


# ---------- Los que inventa ----------

def guardar(nombre: str, m: dict) -> str:
    nombre = _limpio(nombre)
    if not nombre or es_normal(nombre):
        raise Rechazada("Falta el nombre del modo. «Normal» es volver a lo de siempre.")
    existe = next((n for n in leer() if normalizar(n) == normalizar(nombre)), None)
    suyos = _suyos()
    if not existe and len(suyos) >= MAXIMO:
        raise Rechazada("Ya hay demasiados modos. Pídele que quite alguno.")
    suyos[existe or nombre] = {**VACIO, **m, "volumen": max(-1, min(100, m["volumen"])), "descanso": max(-1, min(240, m["descanso"]))}
    _escribir(suyos)
    return existe or nombre


def olvidar(nombre: str) -> str:
    elegido, suyos = cual(nombre), _suyos()
    if elegido not in suyos:
        raise Rechazada("Ese modo viene de fábrica y no lo ha cambiado." if elegido else "No hay un modo que se llame así.")
    del suyos[elegido]
    _escribir(suyos)
    return f"El modo {elegido} volvió a ser el de fábrica." if elegido in DE_FABRICA else f"Quité el modo {elegido}."


def describir(m: dict) -> str:
    partes = ["sin avisos míos" * (not m["avisos"]), f"música de {m['musica']}" if m["musica"] else "", f"abre {', '.join(m['abrir'])}" if m["abrir"] else "",
              f"cierra {', '.join(m['cerrar'])}" if m["cerrar"] else "", f"volumen al {m['volumen']} %" if m["volumen"] >= 0 else "",
              "me escondo" * m["esconderse"], f"descanso cada {m['descanso']} minutos" if m["descanso"] > 0 else "sin avisos de descanso" * (m["descanso"] == 0)]
    return "; ".join(filter(None, partes)) or "nada todavía"
