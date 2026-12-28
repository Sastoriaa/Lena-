"""Juegos por voz: trivia, adivinanzas, casos clínicos, un paciente que hay que interrogar y la ronda con el profesor.

Las preguntas las hace Claude; aquí se lleva la cuenta y se guarda la ficha secreta del paciente."""

import json
import threading
import time

from comun import DATOS, Rechazada

ARCHIVO = DATOS / "juegos.json"
RONDAS = 5
DEJADO = 10 * 60   # segundos sin jugar, y se da por terminado
RECUERDA = 80      # preguntas de cada juego, para no repetirlas
NOMBRES = {"trivia": "Trivia", "adivinanzas": "Adivinanzas", "caso_clinico": "Caso clínico", "paciente": "Paciente simulado",
           "profesor": "Ronda con el profesor"}
_REGLAS = {
    "trivia": f"Son {RONDAS} preguntas, de una en una, sobre {{tema}}. Que la respuesta sea una sola, corta y comprobable, y que no vaya "
              "escondida en la pregunta. Que se pongan más difíciles si acierta.",
    "adivinanzas": f"Son {RONDAS} adivinanzas, de una en una, sobre {{tema}}: que se resuelvan pensando y no sean las de siempre. Si pide una "
                   "pista, dásela, y si acierta con ella es «con_pista».",
    "caso_clinico": "Es un solo caso, inventado: nunca de un paciente real, ni con nombre. Tema: {tema}. Si hay apuntes de eso, míralos antes con "
                    "consultar_apuntes. Preséntalo en dos o tres frases, con edad, motivo de consulta y lo que salta a la vista, y pregúntale "
                    "qué quiere saber. Dale solo lo que pida, del interrogatorio, el examen o los laboratorios, sin adelantar el diagnóstico. "
                    "Cuando dé diagnóstico y manejo, corrígelo con sus apuntes, dile qué se le pasó, y usa «anotar» una vez. Lo que no supo, "
                    "guárdalo también con anotar_repaso.",
    "paciente": "Vas a actuar de paciente, inventado: nunca uno real. Tema: {tema}. Primero, sin decirle nada, busca el tema en sus apuntes o con "
                "consultar_medicina y guarda la ficha completa con jugar y «ficha», en el campo pregunta: quién es (nombre, edad, oficio, cómo habla, qué "
                "le preocupa), qué dice de entrada, qué contesta solo si se lo preguntan bien, qué oculta o confunde, antecedentes, signos vitales y "
                "examen, laboratorios e imágenes, el diagnóstico y su diferencial, y qué no se puede olvidar de preguntar. Si es un niño pequeño, "
                "quien habla es la mamá o el papá.",
    "profesor": "Ahora eres un profesor de ronda, exigente y justo, que quiere que salga sabiendo. Son tres preguntas de entrada sobre {tema}. A cada "
                "respuesta buena, sigue «¿y por qué?», «¿cómo lo sabes?», «¿y si fuera un niño de dos años?», cada vez más hondo, hasta que llegue a algo "
                "que no sepa o toque fondo. Una pregunta a la vez y sin dar pistas de más. Ahí para, explícale eso en dos frases con sus apuntes o con "
                "consultar_medicina, guarda lo que no supo con anotar_repaso, usa «anotar» y pasa a la siguiente. Antes de corregir una cifra o una dosis, "
                "compruébala. Exiges, pero no humillas.",
}
_EN_EL_PAPEL = ("Guardada; él no la ve. Desde ahora eres esa persona y no tú, hasta que diga que terminó o pida salir. Hablas como ella: con sus palabras, sin "
                "términos médicos, con el miedo, el dolor o el afán que tenga, y si es hombre, en masculino. Contesta solo lo que te pregunte, corto; si la "
                "pregunta es vaga, contesta vago; si usa una palabra técnica, dile que no la entiendes. No le des el diagnóstico ni pistas. Si dice que te "
                "examina o pide un laboratorio, dale entre comas el hallazgo de la ficha, y nada más. Preséntate ahora con lo que dices de entrada.")
_EVALUA = ("Fin de la consulta: sal del papel y vuelve a ser tú. Esta era la ficha:\n{ficha}\n\nCon lo que hablaron, dile en este orden y hablando, sin leer una lista: "
           "si llegó al diagnóstico; las dos o tres preguntas o exámenes importantes que le faltaron y por qué importaban; cómo trató a la persona "
           "(si se presentó, si explicó, si oyó su preocupación); y algo que hizo bien. Si no ha dicho qué cree que tiene o qué haría, pregúntaselo antes de "
           "contarle. Lo que no supo, guárdalo con anotar_repaso.")
activo: dict | None = None  # {"juego", "bien", "van", "de", "visto"}
_candado = threading.Lock()


def al_cambiar() -> None:  # el servidor lo reemplaza: lo muestra en la ventana y deja más tiempo para pensar
    pass


def _leer() -> dict:
    try:
        d = json.loads(ARCHIVO.read_text(encoding="utf-8"))
        return {"hechas": dict(d["hechas"]), "marcas": dict(d["marcas"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"hechas": {}, "marcas": {}}


def _escribir(d: dict) -> None:
    nuevo = ARCHIVO.with_suffix(".nuevo")
    nuevo.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    nuevo.replace(ARCHIVO)


def _cuenta(n: float) -> str:
    return f"{n:g}".replace(".", ",")


def _final() -> str:
    """Cierra el juego y dice cómo quedó. Solo cuenta como marca si lo jugó completo."""
    global activo
    j, activo = activo, None
    if j["juego"] in ("caso_clinico", "paciente"):
        return "Fin del caso." if j["van"] else "Caso cerrado sin terminar."
    if j["juego"] == "profesor":  # no es un concurso: no hay marca que superar
        return f"Fin de la ronda: llegó al fondo en {_cuenta(j['bien'])} de {j['van']}. Dile en qué está fuerte y qué repasar."
    dice = f"Fin del juego: {_cuenta(j['bien'])} de {j['van']}."
    if j["van"] == j["de"]:
        d = _leer()
        marca = d["marcas"].get(j["juego"])
        if marca is not None:
            dice += f" Su mejor marca era {_cuenta(marca)}" + (": la superó." if j["bien"] > marca else ".")
        if marca is None or j["bien"] > marca:
            d["marcas"][j["juego"]] = j["bien"]
            _escribir(d)
    return dice


def jugar(accion: str, juego: str, tema: str, pregunta: str, resultado: str) -> str:
    global activo
    with _candado:
        if accion == "empezar":
            if juego not in NOMBRES:
                raise Rechazada(f"Los juegos son: {', '.join(NOMBRES)}.")
            activo = {"juego": juego, "bien": 0, "van": 0, "de": {"caso_clinico": 1, "paciente": 1, "profesor": 3}.get(juego, RONDAS),
                      "ficha": "", "visto": time.monotonic()}
            hechas = _leer()["hechas"].get(juego, [])[-30:]
            dice = _REGLAS[juego].format(tema=" ".join(tema.split())[:80] or "lo que quieras, variado") + \
                ("" if juego == "paciente" else " Di las reglas en una frase corta y empieza de una vez.") + \
                ("" if juego in ("caso_clinico", "paciente", "profesor") else " Después de cada respuesta usa jugar con «anotar», di si acertó y cuál era, y en esa misma "
                 "respuesta haz la siguiente: mientras jueguen, terminas siempre en una pregunta.") + \
                (f" Ya salieron, no las repitas: {' / '.join(hechas)}." if hechas else "")
        elif not activo:
            raise Rechazada("No hay ningún juego en marcha.")
        elif accion == "ficha":
            if activo["juego"] != "paciente" or len(pregunta.strip()) < 80:
                raise Rechazada("La ficha es del paciente simulado, y va completa en el campo pregunta.")
            activo["ficha"], activo["visto"] = pregunta.strip()[:6000], time.monotonic()
            dice = _EN_EL_PAPEL
        elif activo["juego"] == "paciente" and activo["ficha"]:  # con «terminar» o con «anotar», lo que sigue es decirle cómo le fue
            dice = _EVALUA.format(ficha=activo["ficha"])
            d = _leer()
            d["hechas"]["paciente"] = [*d["hechas"].get("paciente", []), " ".join((tema or activo["ficha"]).split())[:90]][-RECUERDA:]
            _escribir(d)
            activo = None
        elif accion == "terminar":
            dice = _final() + " No empieces otro si no lo pide."
        else:
            if resultado not in ("bien", "con_pista", "mal"):
                raise Rechazada("El resultado es bien, con_pista o mal.")
            activo["van"] += 1
            activo["bien"] += {"bien": 1, "con_pista": 0.5, "mal": 0}[resultado]
            activo["visto"] = time.monotonic()
            if pregunta := " ".join(pregunta.split())[:90]:
                d = _leer()
                d["hechas"][activo["juego"]] = [*d["hechas"].get(activo["juego"], []), pregunta][-RECUERDA:]
                _escribir(d)
            if activo["van"] >= activo["de"]:
                dice = _final() + " Díselo con gracia y no empieces otro si no lo pide."
            else:
                dice = f"Lleva {_cuenta(activo['bien'])} de {activo['van']}. {'Explícale lo que le faltó y haz' if activo['juego'] == 'profesor' else 'Haz'} ahora la {activo['van'] + 1} de {activo['de']}."
    al_cambiar()
    return dice


def sigue_jugando() -> None:
    """Contestó algo: en un caso clínico pasan varios turnos sin que se anote nada."""
    if j := activo:
        j["visto"] = time.monotonic()


def dejado() -> bool:
    j = activo
    return j is not None and time.monotonic() - j["visto"] > DEJADO


def dejar() -> None:
    """Lo cerró con la equis, o se fue a otra cosa: sin marca y sin decir nada."""
    global activo
    with _candado:
        activo = None
    al_cambiar()


def ficha() -> str:
    j = activo
    return "" if not j else NOMBRES[j["juego"]] + (f" · {_cuenta(j['bien'])} de {j['van']}" if j["van"] else "")
