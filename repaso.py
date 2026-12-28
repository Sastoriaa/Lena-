"""En qué falla cuando estudia: guarda lo que no se supo y lo vuelve a preguntar otro día, cada vez más espaciado.

Cuándo toca lo calcula FSRS, el método que usa Anki: estima qué tan firme tiene cada cosa y la trae justo antes de que se le olvide.
"""

import json
import threading
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher

from fsrs import Card, Rating, Scheduler, State

from comun import DATOS, Rechazada, normalizar

ARCHIVO = DATOS / "repaso.json"
CUENTA = Scheduler(learning_steps=(), relearning_steps=(), maximum_interval=365, enable_fuzzing=False)
FIRME = 150  # días: si aguanta más que esto sin repasarla, ya se la sabe
COMO = {"bien": Rating.Good, "a medias": Rating.Hard}
_VIEJOS = (1, 3, 7, 16, 35)  # los pasos fijos de antes, para lo que ya estaba guardado
MAXIMO, DE_UNA_VEZ = 500, 8
_candado = threading.Lock()


def _leer() -> dict:
    try:
        d = json.loads(ARCHIVO.read_text(encoding="utf-8"))
        return {"preguntas": list(d["preguntas"]), "temas": dict(d["temas"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"preguntas": [], "temas": {}}


def _escribir(d: dict) -> None:
    nuevo = ARCHIVO.with_suffix(".nuevo")
    nuevo.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    nuevo.replace(ARCHIVO)


def _parecido(a: str, b: str) -> float:
    return SequenceMatcher(None, normalizar(a), normalizar(b)).ratio()


def _tema(tema: str, temas: dict) -> str:
    tema = " ".join(tema.split())[:60] or "varios"
    return next((t for t in temas if normalizar(t) == normalizar(tema)), tema)


def _repasar(p: dict, resultado: str, hoy: date) -> None:
    """Deja en `p` qué tan firme la tiene y cuándo vuelve."""
    ahora = datetime(hoy.year, hoy.month, hoy.day, 12, tzinfo=timezone.utc)
    if not (m := p.get("memoria")) and "paso" in p:
        dias = _VIEJOS[p.pop("paso")]
        m = {"firme": dias, "cuesta": 6.4, "ultima": str(date.fromisoformat(p["vence"]) - timedelta(days=dias))}
    carta = Card()
    if m:
        ultima = datetime.fromisoformat(m["ultima"]).replace(hour=12, tzinfo=timezone.utc)
        carta = Card(state=State.Review, stability=m["firme"], difficulty=m["cuesta"], due=ultima, last_review=ultima)
    carta, _ = CUENTA.review_card(carta, COMO.get(resultado, Rating.Again), ahora)
    p["memoria"] = {"firme": round(carta.stability, 2), "cuesta": round(carta.difficulty, 2), "ultima": str(hoy)}
    p["vence"] = str(hoy + timedelta(days=max(1, (carta.due - ahora).days)))


def anotar_repaso(numero: int, pregunta: str, respuesta: str, tema: str, resultado: str, hoy: date | None = None) -> str:
    """`numero`: el que da `que_repasar`, porque la pregunta se dice cada vez con otras palabras. 0 si es nueva."""
    hoy = hoy or date.today()
    pregunta, respuesta = " ".join(pregunta.split())[:400], " ".join(respuesta.split())[:600]
    if not pregunta:
        raise Rechazada("Falta la pregunta.")
    with _candado:
        d = _leer()
        tema = _tema(tema, d["temas"])
        cuenta = d["temas"].setdefault(tema, {"bien": 0, "mal": 0})
        cuenta["bien" if resultado == "bien" else "mal"] += 1
        parecidas = [(_parecido(pregunta, p["pregunta"]), i) for i, p in enumerate(d["preguntas"])]
        cerca, cual = max(parecidas, default=(0, -1))
        guardada = next((p for p in d["preguntas"] if numero and p["n"] == numero), d["preguntas"][cual] if cerca >= 0.8 else None)
        if resultado == "bien":
            if guardada is None:
                dicho = "Anotado: se la sabía."
            elif guardada["vence"] > str(hoy):  # la acertó antes de tiempo: todavía no prueba que la recuerde
                dicho = f"Anotado. Vuelve a salir el {guardada['vence']}."
            else:
                _repasar(guardada, resultado, hoy)
                if guardada["memoria"]["firme"] >= FIRME:
                    d["preguntas"].remove(guardada)
                    dicho = "Anotado: ya se la sabe, y no vuelve a salir."
                else:
                    dicho = f"Anotado. Vuelve a salir el {guardada['vence']}."
        else:
            if guardada is None:
                guardada = {"n": 1 + max((p["n"] for p in d["preguntas"]), default=0), "pregunta": pregunta, "tema": tema, "fallos": 0}
                d["preguntas"] = [*d["preguntas"][-MAXIMO + 1:], guardada]
            _repasar(guardada, resultado, hoy)
            guardada |= {"respuesta": respuesta or guardada.get("respuesta", ""), "fallos": guardada["fallos"] + 1}
            manana = guardada["vence"] == str(hoy + timedelta(days=1))
            dicho = f"Anotado: se la vuelves a preguntar {'desde mañana' if manana else 'el ' + guardada['vence']}."
        _escribir(d)
    return dicho


def pendientes(hoy: date | None = None) -> list[dict]:
    """Las que ya toca volver a preguntar, primero las que más le cuestan."""
    hoy = str(hoy or date.today())
    return sorted((p for p in _leer()["preguntas"] if p["vence"] <= hoy), key=lambda p: (-p["fallos"], p["vence"]))


def que_repasar(tema: str, hoy: date | None = None) -> str:
    d, toca = _leer(), pendientes(hoy)
    if tema.strip():
        toca = [p for p in toca if _parecido(tema, p["tema"]) > 0.6 or normalizar(tema) in normalizar(f"{p['tema']} {p['pregunta']}")]
    flojos = sorted(((c["mal"] / (c["bien"] + c["mal"]), t, c) for t, c in d["temas"].items() if c["mal"]), reverse=True)[:6]
    if not d["temas"]:
        return "Todavía no le has preguntado nada, así que no sabes en qué falla. Ofrécele empezar."
    return json.dumps({
        "toca_hoy": [{"numero": p["n"]} | {k: p[k] for k in ("pregunta", "respuesta", "tema", "fallos")} for p in toca[:DE_UNA_VEZ]] or "nada",
        "quedan_para_otro_día": len(d["preguntas"]) - len(toca),
        "temas_que_más_falla": [f"{t}: {c['mal']} mal y {c['bien']} bien" for _, t, c in flojos] or "ninguno"}, ensure_ascii=False)
