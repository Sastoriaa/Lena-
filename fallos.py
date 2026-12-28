"""Lo que sale mal, para poder corregirlo: qué oyó, qué hizo y qué quería él. Se queda en el PC, y nunca guarda audio.

Los últimos pedidos viven solo en memoria. Al disco va uno cuando él dice que salió mal, cuando lo repite enseguida o cuando
una herramienta falla. `python fallos.py` los muestra.
"""

import re
import threading
import time
from collections import Counter, deque
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from comun import DATOS, Rechazada, escribir_json, leer_json, normalizar

ARCHIVO = DATOS / "fallos.json"
MAXIMO, DIAS = 200, 90
REPITE = 40       # segundos en que decir casi lo mismo es que no salió
CORRIGE = 45      # y en que lo que diga después de quejarse es lo que quería
NO_OYO = 4 * 60   # hasta dónde se mira atrás cuando dice que no le hizo caso
# Lleva palabras de otros o para otros: de eso se apunta que se usó, y nada más.
CALLADAS = {"enviar_whatsapp", "escribir_texto", "gmail", "calendario", "drive", "leer_portapapeles", "leer_seleccion", "navegador", "ejecutar_comando",
            "guardar_contacto", "copiar_texto", "gastos"}
# Repetir esto es querer más, no que haya fallado.
_DE_NUEVO = re.compile(r"\b(?:siguiente|pasa|cambia|otra|sube|baja|subele|bajale|mas|menos|clic|cuenta|cuentame|dime|hola|gracias)\b")
activo = True  # se apaga en Ajustes
_turnos: deque = deque(maxlen=6)
_descartes: deque = deque(maxlen=60)  # (cuándo, segundos, decibeles, cuánto se pareció a su voz)
_espera = 0.0  # hasta cuándo lo próximo que diga aclara la última queja
_candado = threading.RLock()


def _leer() -> list[dict]:
    return leer_json(ARCHIVO, {"fallos": []})["fallos"]


def _guardar(fallos: list[dict]) -> None:
    desde = (datetime.now() - timedelta(days=DIAS)).isoformat()
    escribir_json(ARCHIVO, {"fallos": [f for f in fallos if f["cuando"] >= desde][-MAXIMO:]})


def _apuntar(motivo: str, turno: dict | None, **mas) -> None:
    if not activo:
        return
    limpio = {k: v for k, v in (turno or {}).items() if v and k not in ("reloj", "apuntado")}
    with _candado:
        _guardar([*_leer(), {"cuando": datetime.now().isoformat(timespec="seconds"), "motivo": motivo, **limpio, **{k: v for k, v in mas.items() if v}}])
    if turno:
        turno["apuntado"] = True


# ---------- Lo que va pasando ----------

def pidio(oyo: str, otras=()) -> None:
    """Empieza un pedido nuevo."""
    global _espera
    ahora, antes = time.monotonic(), _turnos[-1] if _turnos else None
    if ahora < _espera and not es_queja(oyo):
        _espera = 0.0
        with _candado:
            fallos = _leer()
            if fallos:
                fallos[-1]["queria"] = oyo[:300]
                _guardar(fallos)
    elif antes and not antes.get("apuntado") and ahora - antes["reloj"] < REPITE and not _DE_NUEVO.search(normalizar(oyo)) \
            and len(oyo.split()) > 1 and SequenceMatcher(None, normalizar(oyo), normalizar(antes["oyo"])).ratio() > 0.8:
        _apuntar("lo repitió", antes, queria=oyo[:300])
    _turnos.append({"oyo": oyo[:300], "otras": [o[:300] for o in otras][:3], "hizo": [], "contesto": "", "reloj": ahora})


def hizo(nombre: str, resumen: str, fallo: str = "") -> None:
    if not _turnos:
        return
    callada = nombre in CALLADAS
    _turnos[-1]["hizo"].append(nombre if callada or not resumen else f"{nombre}: {resumen[:80]}")
    if fallo and "¿" not in fallo:  # eso no es un fallo: le está preguntando
        _apuntar("no pudo", _turnos[-1], error="" if callada else fallo[:200])


def contesto(texto: str, privado: bool) -> None:
    if _turnos and not privado:
        _turnos[-1]["contesto"] = texto.strip()[:300]


def descarto(segundos: float, volumen: float, parecido: float) -> None:
    """Una frase que ni se transcribió, porque no sonó a su voz."""
    _descartes.append((time.monotonic(), round(segundos, 1), round(volumen), round(parecido, 2)))


# ---------- Lo que dice él ----------

_QUEJA = re.compile(r"(?:no )*(?:eso|esto|ahi|lo)? ?(?:te )?(?:(?:salio|estuvo|quedo|hiciste|esta) mal|no (?:era|es) (?:eso|asi)|no era lo que (?:te )?(?:pedi|dije|queria)|"
                    r"no (?:fue )?(?:eso )?(?:lo que )?te (?:pedi|dije)(?: eso)?|te equivocaste|me (?:entendiste|oiste|escuchaste) mal|(?:entendiste|oiste) mal|"
                    r"(?:anota|apunta|guarda) (?:ese|este|el|un) (?:fallo|error))(?: lena)?")
_SORDA = re.compile(r"(?:por ?que )?(?:no me (?:oiste|oyes|escuchaste|escuchas|hiciste caso|haces caso|respondiste|respondes|contestaste)|"
                    r"te (?:estaba|estoy|estuve) (?:hablando|llamando)|te (?:hable|llame)(?: y no .*)?)(?: antes| ahorita| hace rato)?")


def es_queja(texto: str) -> str:
    """«anotar» si dice que algo salió mal, «no_me_oiste» si dice que no le hizo caso, o vacío."""
    t = " ".join(re.sub(r"[^\w\s]", " ", normalizar(texto)).split())
    return "anotar" if _QUEJA.fullmatch(t) else "no_me_oiste" if _SORDA.fullmatch(t) else ""


def reciente() -> bool:
    """Si hace poco le pidió algo: de otro modo, «eso salió mal» habla de otra cosa."""
    return any(time.monotonic() - t["reloj"] < NO_OYO for t in _turnos if not es_queja(t["oyo"]))


def _anterior() -> dict | None:
    """Lo último que pidió antes de quejarse."""
    return next((t for t in reversed(_turnos) if not es_queja(t["oyo"])), None)


def _hablo_y_no() -> str:
    ahora = time.monotonic()
    recientes = [d for d in _descartes if ahora - d[0] < NO_OYO]
    _apuntar("no me oíste", None, descartes=[{"hace": round(ahora - t), "segundos": s, "volumen": v, "voz": p} for t, s, v, p in recientes])
    if not recientes:
        return "Anotado. En los últimos minutos no me llegó ninguna frase: puede ser el micrófono, o que hablaste muy bajito."
    mejor = max(p for *_, p in recientes)
    cuantas = "una frase" if len(recientes) == 1 else f"{len(recientes)} frases"
    return f"Anotado. En los últimos minutos oí {cuantas}, pero no me sonaron a tu voz: la que más se pareció llegó a {mejor:.2f}. " \
           "Si eras tú, enséñame tu voz otra vez en Ajustes."


def _frase(f: dict) -> str:
    partes = [f"{datetime.fromisoformat(f['cuando']):%d/%m %H:%M}", f["motivo"], f"oyó «{f['oyo']}»" if f.get("oyo") else "",
              f"hizo {', '.join(f['hizo'])}" if f.get("hizo") else "", f"contestó «{f['contesto']}»" if f.get("contesto") else "",
              f"error: {f['error']}" if f.get("error") else "", f"quería «{f['queria']}»" if f.get("queria") else "",
              f"descartó {len(f['descartes'])} frases, con voz de {min(d['voz'] for d in f['descartes'])} a {max(d['voz'] for d in f['descartes'])}"
              if f.get("descartes") else ""]
    return " · ".join(filter(None, partes))


def cuantos() -> int:
    return len(_leer())


def anotar_fallo(accion: str, que: str) -> str:
    global _espera
    if accion == "ver":
        fallos = _leer()
        if not fallos:
            return "No hay nada anotado."
        motivos = ", ".join(f"{n} de «{m}»" for m, n in Counter(f["motivo"] for f in fallos).most_common())
        return f"{len(fallos)} en total: {motivos}. Los últimos:\n" + "\n".join(map(_frase, fallos[-12:]))
    if accion == "borrar":
        ARCHIVO.unlink(missing_ok=True)
        return "Borré lo que tenía anotado."
    if not activo:
        raise Rechazada("Guardar los fallos está apagado en Ajustes.")
    if accion == "no_me_oiste":
        return _hablo_y_no()
    antes = _anterior()
    if antes and antes.get("apuntado"):  # ya quedó, porque lo repitió o porque la herramienta falló
        with _candado:
            fallos = _leer()
            if fallos:
                fallos[-1] |= {"motivo": "salió mal"} | ({"queria": que[:300]} if que.strip() else {})
                _guardar(fallos)
    else:
        _apuntar("salió mal", antes, queria=que.strip()[:300])
    if que.strip():
        return "Anotado."
    _espera = time.monotonic() + CORRIGE
    return "Anotado. ¿Qué querías que hiciera?"


if __name__ == "__main__":
    print(anotar_fallo("ver", ""))
