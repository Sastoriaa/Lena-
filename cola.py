"""La cola de lo que suena en Nuclear: verla, cambiarla y guardarla como una lista."""

import canciones
import catalogo
import vuelta
from comun import Rechazada, normalizar
from mensajes import CUENTALO
from nuclear import NUCLEAR, nombre, pista

ACCIONES = ["ver", "agregar", "poner_a_continuacion", "quitar", "saltar_a", "repetir_cancion", "repetir_todo", "no_repetir", "revolver", "en_orden",
            "guardar_como_lista", "letra", "mostrar"]
SE_VEN = 15
_REPETIR = {"repetir_cancion": "one", "repetir_todo": "all", "no_repetir": "off"}


def _hallar(que: str, items: list[dict], va: int) -> int:
    """Por su número, como salen en «ver», o por su nombre. Si está dos veces, la que viene."""
    if que.strip().isdigit():
        if not va < (n := va + int(que)) < len(items):
            raise Rechazada("No hay tantas canciones en la cola.")
        return n
    notas = [(normalizar(i["track"]["title"]) == normalizar(que) or catalogo.coincide(que, i["track"]), n > va, -n) for n, i in enumerate(items)]
    if not notas or max(notas)[0] < 0.6:
        raise Rechazada(f"«{que}» no está en la cola.")
    return -max(notas)[2]


def _buscadas(cuales: list[str]) -> list[dict]:
    if not cuales:
        raise Rechazada("Falta decir qué canción.")
    halladas = [canciones.buscar(q, la_que_sea=True)[0] for q in dict.fromkeys(cuales)][:30]
    return [pista(c.id, c.titulo, [c.artista]) for c in halladas]


def cola_de_musica(accion: str, cuales: list[str]) -> str:
    if accion in ("letra", "mostrar"):
        if accion == "letra" and not NUCLEAR.leer():
            raise Rechazada("La letra solo la puedes mostrar de lo que pusiste tú y está sonando.")
        NUCLEAR.mostrar("/lyrics" if accion == "letra" else "")
        return "La tiene en pantalla." if accion == "letra" else "Le abrí el reproductor."
    items, va = NUCLEAR.orden() if NUCLEAR.abierto() else ([], 0)
    if not items:
        raise Rechazada("No hay una cola: en Nuclear no hay nada puesto. Para poner una lista suya o sus me gusta en aleatorio usa poner_musica, que ya los revuelve.")
    if accion == "ver":
        siguen = [f"{n}. {nombre(i['track'])}" for n, i in enumerate(items[va + 1:], 1)]
        return "\n".join([f"Va en {nombre(items[va]['track'])}.", f"Siguen {len(siguen)}:" if siguen else "No sigue ninguna.", *siguen[:SE_VEN]]) + CUENTALO
    if accion in ("agregar", "poner_a_continuacion"):
        temas = _buscadas(cuales)
        NUCLEAR.agregar(temas, ya=accion != "agregar")
        vuelta.anotar("agregar eso a la cola", lambda: _quitar_ids([t["source"]["id"] for t in temas]))
        return f"{'Va después de esta' if accion != 'agregar' else 'En la cola'}: {'; '.join(map(nombre, temas))}." + CUENTALO
    if accion == "quitar":
        if not cuales:
            raise Rechazada("Falta decir cuál.")
        fuera = sorted({_hallar(q, items, va) for q in cuales})
        NUCLEAR.pedir("Queue.removeByIds", ids=[items[n]["id"] for n in fuera])
        return f"Quité {'; '.join(nombre(items[n]['track']) for n in fuera)}." + CUENTALO
    if accion == "saltar_a":
        NUCLEAR.pedir("Queue.goToId", id=items[_hallar(cuales[0] if cuales else "", items, va)]["id"])
        NUCLEAR.pedir("Playback.play")
    elif accion in _REPETIR:
        NUCLEAR.pedir("Playback.setRepeatMode", mode=_REPETIR[accion])
    elif accion in ("revolver", "en_orden"):
        NUCLEAR.pedir("Playback.setShuffleEnabled", enabled=accion == "revolver")
    else:  # guardar_como_lista
        lista = (cuales[0] if cuales else "").strip()[:80]
        if not lista:
            raise Rechazada("Falta cómo se va a llamar la lista.")
        if (hay := catalogo.copiada(lista)) and normalizar(hay["nombre"]) == normalizar(lista):
            raise Rechazada(f"Ya tiene una lista que se llama «{hay['nombre']}». Que diga otro nombre.")
        catalogo.cambiar_copia("", lista, [i["track"] for i in items])
        return f"Guardé la lista «{lista}», con {len(items)} canciones." + CUENTALO
    return "Hecho."


def _quitar_ids(ids: list[str]) -> str:
    items, va = NUCLEAR.orden()
    NUCLEAR.pedir("Queue.removeByIds", ids=[i["id"] for n, i in enumerate(items) if n > va and i["track"]["source"]["id"] in ids])
    return "Las quité de la cola."
