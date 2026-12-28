"""Empezar ella la conversación: pocas veces, en buen momento y solo cuando tiene algo que decir."""

import json
import logging
import threading
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import avisos
import catalogo
import gustos
import repaso
from comun import DATOS, Rechazada

ARCHIVO = DATOS / "iniciativa.json"
AL_DIA, ENTRE = 2, timedelta(hours=3)
LLEVA = 10 * 60         # segundos frente al PC antes de decirle algo: recién sentado viene a otra cosa
CALLADOS = 20 * 60      # segundos desde lo último que hablaron
PAUSA = (3, 60)         # segundos sin tocar nada: ni en plena escritura, ni cuando ya se fue
ARTISTAS = 12           # cuántos de sus artistas mira cada día
FRESCA = timedelta(days=10)  # una canción nueva deja de ser noticia
DE_REPASO = 3           # con menos preguntas pendientes no vale la pena interrumpir
NADIE = "[Nadie te ha hablado: la conversación la empiezas tú, porque te acordaste de algo.]"
_candado = threading.Lock()


@dataclass
class Tema:
    clave: str  # «pendiente|…», «musica|…», «repaso», «vgc» o «lectura»
    nota: str   # lo que lee Claude; la frase la arma él
    piensa: bool = False  # si hace falta el modelo grande


def _leer() -> dict:
    vacio = {"veces": [], "artistas": {}, "noticias": [], "miro": "", "repaso": ""}
    try:
        return vacio | json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return vacio


def _escribir(d: dict) -> None:
    nuevo = ARCHIVO.with_suffix(".nuevo")
    nuevo.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    nuevo.replace(ARCHIVO)


def puede(ahora: datetime) -> bool:
    veces = [datetime.fromisoformat(v) for v in _leer()["veces"]]
    return 8 <= ahora.hour < 22 and sum(v.date() == ahora.date() for v in veces) < AL_DIA and all(ahora - v >= ENTRE for v in veces)


def tema(ahora: datetime) -> Tema | None:
    """Lo más suyo primero: algo que quedó pendiente, música nueva de quien oye mucho, y el repaso."""
    if que := avisos.retomar("", ahora, True):
        return Tema(f"pendiente|{que}", f"{NADIE} Te contó otro día esto, que ya habrá pasado: «{que}». Pregúntale cómo salió, en una sola frase corta y "
                    "natural. Si no quiere hablar de eso, déjalo ahí.")
    d = _leer()
    for n in d["noticias"]:
        if ahora.date() - date.fromisoformat(n["dia"]) <= FRESCA:
            return Tema(f"musica|{n['artista']}|{n['titulo']}", f"{NADIE} Salió música nueva de {n['artista']}, a quien oye mucho: «{n['titulo']}», "
                        f"{n['es']}. Cuéntaselo en una frase y pregúntale si se la pones. Si dice que sí, usa poner_musica.")
    toca = repaso.pendientes(ahora.date())
    if len(toca) >= DE_REPASO and d["repaso"] != str(ahora.date()):
        temas = " y ".join(t for t, _ in Counter(p["tema"] for p in toca).most_common(2))
        return Tema("repaso", f"{NADIE} Ya toca repetirle {len(toca)} preguntas de estudio que había fallado, de {temas}. Propónselo en una frase, sin "
                    "regañar ni sonar a profesora. Si dice que sí, usa que_repasar; si dice que no, déjalo ahí.")
    return None


def anotar(t: Tema, ahora: datetime) -> None:
    """Antes de decirlo: es mejor perder una ocasión que insistir."""
    with _candado:
        d = _leer()
        d["veces"] = [*d["veces"], ahora.isoformat(timespec="minutes")][-10:]
        clase, _, resto = t.clave.partition("|")
        if clase == "musica":
            d["noticias"] = [n for n in d["noticias"] if f"{n['artista']}|{n['titulo']}" != resto]
        elif clase == "repaso":
            d["repaso"] = str(ahora.date())
        _escribir(d)


def se_dijo(t: Tema) -> None:
    if t.clave.startswith("pendiente|"):
        avisos.quitar_pendiente(t.clave.partition("|")[2])


def mirar_lanzamientos(hoy: date, espera: float = 1.0) -> None:
    """Una vez al día. De un artista que mira por primera vez solo apunta lo que ya tiene: eso no es nuevo."""
    d = _leer()
    if d["miro"] == str(hoy):
        return
    conocidos, noticias, pudo = d["artistas"], [], False
    quienes = gustos.favoritos(ARTISTAS)[0]
    for q in quienes:
        antes = conocidos.get(q)
        try:
            id_, salidos = catalogo.salidos(q, antes["id"] if antes else "")
        except Rechazada as e:
            logging.info("Lanzamientos: %s", e)
            continue
        pudo = True
        vistos = antes["titulos"] if antes else []
        # Un disco viejo que reaparece en su página no es noticia; en enero, lo de diciembre sí.
        nuevos = [s for s in salidos if antes and s["titulo"] not in vistos and s["año"] >= hoy.year - (hoy.month == 1)]
        if nuevos:
            n = next((s for s in nuevos if s["es"] == "un álbum"), nuevos[0])  # del disco y sus sencillos, el disco
            noticias.append({"artista": q, "titulo": n["titulo"], "es": n["es"], "dia": str(hoy)})
        conocidos[q] = {"id": id_, "titulos": list(dict.fromkeys([*vistos, *(s["titulo"] for s in salidos)]))[-80:]}
        time.sleep(espera)
    if not pudo and quienes:
        return  # sin internet: se intenta más tarde
    with _candado:
        ahora = _leer()  # pudo hablar mientras tanto
        ahora["artistas"] = dict(list(conocidos.items())[-60:])
        ahora["noticias"] = [n for n in [*noticias, *ahora["noticias"]] if hoy - date.fromisoformat(n["dia"]) <= FRESCA][:10]
        ahora["miro"] = str(hoy)
        _escribir(ahora)
