"""En qué idioma está cada frase y cómo se dice en inglés lo que no escribe Claude.

A ella se le habla en español; `idioma` es en el que contesta. La voz pronuncia cada frase en el suyo, así que una
frase que se quede sin traducir se oye en buen español. En inglés, lo que va entre «» se pronuncia en español.
"""

import re
from datetime import datetime

from comun import DIAS, MESES

_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
           "December")
# Solo palabras que no existen en el otro idioma: «no», «me» o «a» no sirven de pista.
_ES = set("""el la los las un una unos unas de del al y o que qué en por para con sin se te lo le su sus tu tus mi mis es está están
    estoy son hay ya muy más pero como cómo cuando cuándo donde dónde quien quién si sí hoy mañana ayer tienes tengo tiene
    puedo puedes quieres eres soy fue hola listo gracias bueno claro dime aquí ahí esto esta este eso esa ese todo nada
    cuál hace hacer voy vas va""".split())
_EN = set("""the an of to and or in on at for with from by your you i my we our it its is are was were be been have has had do does did
    done not this that these those there here what when where who how why which can could will would should let yes hi hey
    hello okay sure thanks thank sorry just now today tomorrow tonight got get need want about up out all right so if but
    they them their he she his her one two three four five some any more then than good great nice everything""".split())

FRASES = {
    "Hola, ahora hablo con esta voz.": "Hey, this is how I sound now.",
    "Hola, con esta voz te leo los correos y los documentos.": "Hey, this is the voice I use to read your emails and documents.",
    "Estoy esperando que confirmes algo en mi ventana.": "I'm waiting for you to confirm something in my window.",
    "Algo falló por dentro.": "Something went wrong on my end.",
    "Se cortó la conexión con Claude. Inténtalo otra vez.": "I lost my connection to Claude. Try again.",
    "Claude no pudo responder. Inténtalo otra vez.": "Claude couldn't answer. Try again.",
    "Me detuve porque la tarea necesitó demasiados pasos.": "I stopped because that took too many steps.",
    "Se cerró tu sesión de Claude. Vuelve a conectarla en Ajustes.":
        "Your Claude session was closed. Connect it again in Settings.",
    "Tu cuenta de Claude tiene un problema con el plan.": "There's a problem with your Claude plan.",
    "Llegaste al límite de uso de tu plan de Claude. Se renueva en unas horas.":
        "You've reached your Claude plan's limit. It resets in a few hours.",
    "Tu cuenta de API de Claude no tiene saldo.": "Your Claude API account is out of credit.",
    "Llegaste al límite de tu cuenta de API de Claude. Prueba en un rato.": "You've reached your Claude API limit. Try again in a while.",
}


def decir(frase: str, idioma: str) -> str:
    return FRASES.get(frase, frase) if idioma == "en" else frase


def detectar(texto: str, si_no_se_sabe: str = "es") -> str:
    fuera = re.sub(r"«[^»]*»", " ", texto)
    if re.search(r"[^\W\d_]", fuera):  # manda la frase, no lo que cita
        texto = fuera
    texto = texto.lower().replace("’", "'")
    palabras = re.findall(r"[^\W\d_]+(?:'[a-z]+)?", texto)
    es = sum(p in _ES for p in palabras) + 3 * len(re.findall("[¿¡]", texto)) + texto.count("ñ")
    en = sum(p in _EN or "'" in p for p in palabras)
    return si_no_se_sabe if es == en else "es" if es > en else "en"


def sin_marcas(texto: str) -> str:
    """Lo que se ve en pantalla: las «» son para la voz."""
    return re.sub("[«»]", "", texto)


def cita(texto: str) -> str:
    """Un nombre o algo que escribió una persona, dentro de una frase en inglés."""
    return texto if detectar(texto) == "en" else f"«{texto}»"


def hora(t: datetime, idioma: str = "es") -> str:
    h = t.hour % 12 or 12
    if idioma == "en":
        if t.minute == 0 and t.hour in (0, 12):
            return "noon" if t.hour else "midnight"
        return f"{h}{f':{t.minute:02d}' if t.minute else ''} {'AM' if t.hour < 12 else 'PM'}"
    minutos = {0: "", 15: " y cuarto", 30: " y media"}.get(t.minute, f" y {t.minute}")
    parte = ("de la madrugada" if 0 < t.hour < 6 else "de la mañana" if 6 <= t.hour < 12 else "del mediodía" if t.hour == 12
             else "de la tarde" if 12 < t.hour < 19 else "de la noche")
    return f"{'la' if h == 1 else 'las'} {h}{minutos} {parte}"


def fecha(t: datetime, idioma: str = "es") -> str:
    if idioma == "en":
        return f"{_DAYS[t.weekday()]}, {_MONTHS[t.month - 1]} {t.day}"
    return f"{DIAS[t.weekday()]} {t.day} de {MESES[t.month - 1]}"


def cuando(t: datetime, ahora: datetime, idioma: str = "es") -> str:
    dias = (t.date() - ahora.date()).days
    if idioma == "en":
        return f"{ {0: 'today', 1: 'tomorrow'}.get(dias, fecha(t, 'en')) } at {hora(t, 'en')}"
    return f"{ {0: 'hoy', 1: 'mañana'}.get(dias, 'el ' + fecha(t)) } a {hora(t)}"
