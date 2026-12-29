"""Lo que dice sin que le pregunten: lo que viene en el calendario, correos de personas y recordatorios.

La consulta a Google pasa por Claude, pero los datos se toman tal como los entrega la herramienta y las frases se
arman aquí. Así un correo no puede hacerle decir ni hacer otra cosa.
"""

import asyncio
import contextlib
import html
import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher

import claude_agent_sdk as sdk

import conexiones
import idiomas
import vuelta
import modos
from comun import CASA, DIAS, Rechazada, normalizar

ARCHIVO = CASA / ".lena" / "avisos.json"
CADA = timedelta(minutes=15)      # cada revisión gasta un poco del plan
TRAS_FALLO = timedelta(minutes=30)
PRESENTE = 120                    # segundos sin tocar el PC hasta suponer que no hay nadie
HUECO = 5                         # segundos sin tocar el PC que ya son una pausa: ahí no lo corta a media frase
ESPERA = {"pedido": 60, "hora": 120}  # lo que aguantan sin decirse; el resto, veinte minutos
MAX_RECORDATORIOS = 50
MAX_PENDIENTES = 20
CALENDARIO, GMAIL = (conexiones.PREFIJO + s for s in ("Google_Calendar__", "Gmail__"))
# Las que no se usan aquí se quitan: cargarlas costaría más que la propia consulta.
_SOBRAN = [CALENDARIO + n for n in """get_event list_calendars suggest_time create_event update_event delete_event
    respond_to_event search_events""".split()] + [GMAIL + n for n in """create_draft update_draft delete_draft send_message
    reply forward list_drafts get_draft get_thread get_message label_thread unlabel_thread apply_sensitive_thread_label
    trash_thread untrash_thread mark_thread_spam unmark_thread_spam list_labels label_message update_message_labels
    unlabel_message apply_sensitive_message_label trash_message untrash_message mark_message_spam unmark_message_spam
    create_label update_label delete_label download_gmail_attachment""".split()]
_candado = threading.Lock()


@dataclass
class Aviso:
    clave: str
    texto: str               # lo que dice en voz alta; en inglés, con lo español entre «»
    contexto: str = ""       # lo que Claude sabrá si después le preguntan; nunca lleva texto escrito por otros
    detalle: str = ""        # solo se ve en pantalla: el asunto de un correo no se dice delante de otros
    tipo: str = "calma"      # «pedido» (un recordatorio), «hora» (un evento que ya viene), «descanso» o «calma» (puede esperar)
    privado: bool = False    # nombra a quien le escribió o lo que tiene en su calendario: no se le manda a Fish Audio


# ---------- Lo guardado ----------


def _leer() -> dict:
    vacio = {"recordatorios": [], "pendientes": [], "contado": [], "dados": {}, "pausa": ""}
    try:
        return vacio | json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return vacio


@contextlib.contextmanager
def _cambiar():
    with _candado:
        d = _leer()
        yield d
        ARCHIVO.parent.mkdir(exist_ok=True)
        nuevo = ARCHIVO.with_suffix(".nuevo")
        nuevo.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        nuevo.replace(ARCHIVO)


def anotar_dado(clave: str, ahora: datetime) -> None:
    viejo = (ahora - timedelta(days=7)).isoformat()
    with _cambiar() as d:
        d["dados"] = {k: v for k, v in d["dados"].items() if v > viejo} | {clave: ahora.isoformat(timespec="minutes")}


def puede_dar(clave: str, ahora: datetime) -> bool:
    """Si ese aviso no se ha dado y no le han pedido que no moleste."""
    d = _leer()
    return clave not in d["dados"] and d["pausa"] <= ahora.isoformat()


# ---------- Cómo se dice ----------


def _limpio(texto: str, largo: int = 80) -> str:
    """Deja solo lo que se puede decir en voz alta."""
    texto = re.sub(r"https?://\S+|www\.\S+", "", html.unescape(str(texto or "")))
    texto = re.sub(r"(?:\s(?:c:|<3|[:;=xX][-']?[)(DdPp3]))+\s*$", "", texto.rstrip())  # caritas del final
    texto = " ".join(re.sub(r"[^\w\s.,:;¿?¡!()'’/&%+°-]|_", " ", texto).split()).strip(" .,:;-")
    return texto if len(texto) <= largo else texto[:largo].rsplit(" ", 1)[0]


# ---------- Recordatorios: herramientas de la asistente ----------


def _momento(cuando: str, ahora: datetime) -> datetime:
    if m := re.fullmatch(r"\+\s*(\d{1,6})", cuando.strip()):
        return ahora + timedelta(minutes=int(m[1]))
    try:
        t = datetime.fromisoformat(cuando.strip())
    except ValueError:
        raise Rechazada("No entendí la hora. Usa +20 para dentro de 20 minutos, o 2026-12-24T17:00.") from None
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


SEMANA = tuple(normalizar(d) for d in DIAS)
REPETIR = [*SEMANA, "cada_mes"]


def _siguiente(t: datetime, repetir: list[str], ahora: datetime, dia_del_mes: int) -> datetime:
    """La próxima vez después de `ahora`, a la misma hora."""
    if "cada_mes" in repetir:
        while t <= ahora:
            primero = (t.replace(day=1) + timedelta(days=32)).replace(day=1)
            ultimo = ((primero + timedelta(days=32)).replace(day=1) - timedelta(days=1)).day
            t = primero.replace(day=min(dia_del_mes, ultimo))  # el 31 se vuelve 30, y al otro mes otra vez 31
        return t
    t = max(t, datetime.combine(ahora.date(), t.time()))
    while t <= ahora or SEMANA[t.weekday()] not in repetir:
        t += timedelta(days=1)
    return t


def _cada(repetir: list[str]) -> str:
    dias = [DIAS[i] for i, d in enumerate(SEMANA) if d in repetir]
    return "cada mes" if "cada_mes" in repetir else "todos los días" if len(dias) == 7 else "cada " + ", ".join(dias)


def del_dia(dia: date) -> list[tuple[dict, str]]:
    """Los recordatorios de ese día y su hora, con los que se repiten."""
    salida = []
    for r in _leer()["recordatorios"]:
        t, repetir = datetime.fromisoformat(r["cuando"]), r.get("repetir") or []
        if t.date() != dia and (not repetir or t.date() > dia or _siguiente(t, repetir, datetime.combine(dia, datetime.min.time()) - timedelta(seconds=1),
                                                                          r.get("dia", t.day)).date() != dia):
            continue
        salida.append((r, f"{t:%H:%M}"))
    return salida


def poner_recordatorio(cuando: str, que: str, repetir: list[str] = ()) -> str:
    ahora = datetime.now()
    t, que = _momento(cuando, ahora), _limpio(que, 200)
    if not que:
        raise Rechazada("Falta qué hay que recordar.")
    repetir = [r for r in REPETIR if r in {normalizar(x) for x in repetir}]
    dia_del_mes = t.day
    if repetir and (t <= ahora or "cada_mes" not in repetir):  # la hora puede haber pasado ya hoy, y el día no ser uno de esos
        t = _siguiente(t, repetir, ahora, dia_del_mes)
    if not ahora - timedelta(minutes=1) < t < ahora + timedelta(days=366):
        raise Rechazada(f"Esa hora ya pasó o queda muy lejos. Ahora es {ahora:%Y-%m-%d %H:%M}.")
    with _cambiar() as d:
        if len(d["recordatorios"]) >= MAX_RECORDATORIOS:
            raise Rechazada("Ya hay demasiados recordatorios. Pídele que quite alguno.")
        nuevo = {"cuando": t.isoformat(timespec="seconds"), "que": que} | ({"repetir": repetir, "dia": dia_del_mes} if repetir else {})
        d["recordatorios"].append(nuevo)

    def volver() -> str:
        with _cambiar() as d:
            d["recordatorios"] = [r for r in d["recordatorios"] if r != nuevo]
        return "Quité ese recordatorio."
    vuelta.anotar("poner un recordatorio", volver)
    return f"Quedó {_cada(repetir)}; la próxima vez es {idiomas.cuando(t, ahora)}: {que}" if repetir else f"Quedó para {idiomas.cuando(t, ahora)}: {que}"


def ver_recordatorios() -> str:
    ahora = datetime.now()
    d = _leer()
    lista = [f"{idiomas.cuando(datetime.fromisoformat(r['cuando']), ahora)}: {r['que']}" + (f" ({_cada(r['repetir'])})" if r.get("repetir") else "")
             for r in sorted(d["recordatorios"], key=lambda r: r["cuando"])] or ["No hay recordatorios pendientes."]
    if d["pendientes"]:
        lista.append("Además, quieres preguntarle después por: " + "; ".join(p["que"] for p in d["pendientes"]))
    return "\n".join(lista)


def quitar_recordatorio(que: str) -> str:
    buscado = normalizar(que)
    with _cambiar() as d:
        puntos = [1.0 if buscado and buscado in normalizar(r["que"])
                  else SequenceMatcher(None, buscado, normalizar(r["que"])).ratio() for r in d["recordatorios"]]
        mejor = max(puntos, default=0)
        if mejor < 0.6 or puntos.count(mejor) > 1:
            raise Rechazada("No encontré ese recordatorio, o hay varios parecidos. Míralos con ver_recordatorios.")
        quitado = d["recordatorios"].pop(puntos.index(mejor))
    return f"Quité el recordatorio: {quitado['que']}"


# ---------- Temas que quedaron abiertos en una charla ----------


def _temas(texto: str) -> set[str]:
    return {p[:5] for p in re.findall(r"\w{4,}", normalizar(texto))}


def anotar_pendiente(que: str, desde: str) -> str:
    ahora = datetime.now()
    t, que = _momento(desde, ahora), _limpio(que, 120)
    if not (temas := _temas(que)):
        raise Rechazada("Di el tema en pocas palabras, como «parcial de pediatría».")
    if t.hour == t.minute == 0:  # solo dio el día
        t = t.replace(hour=18)
    if not ahora < t < ahora + timedelta(days=120):
        raise Rechazada(f"Esa fecha ya pasó o queda muy lejos. Ahora es {ahora:%Y-%m-%d %H:%M}.")
    with _cambiar() as d:
        otros = [p for p in d["pendientes"]
                 if len(temas & (suyos := _temas(p["que"]))) <= max(len(temas), len(suyos)) / 2]
        d["pendientes"] = [*otros, {"que": que, "desde": t.isoformat(timespec="minutes")}][-MAX_PENDIENTES:]
    return ("Hecho, y en silencio: responde solo a lo que te contó. No digas que lo anotaste ni que le preguntarás, "
            "ni le pidas que te cuente después.")


def retomar(texto: str, ahora: datetime, puede: bool) -> str:
    """El tema por el que ya puede preguntar. Los que esa persona trae primero dejan de estar pendientes."""
    if not (todos := _leer()["pendientes"]):
        return ""
    viejo, palabras = (ahora - timedelta(days=10)).isoformat(), _temas(texto)
    tocan = [p for p in todos if viejo < p["desde"] <= ahora.isoformat()]
    hablados = [p for p in tocan if 2 * len(_temas(p["que"]) & palabras) >= len(_temas(p["que"]))]
    if hablados or any(p["desde"] <= viejo for p in todos):
        with _cambiar() as d:
            d["pendientes"] = [p for p in d["pendientes"] if p not in hablados and p["desde"] > viejo]
    # Si ya está contando cómo le fue con algo, no es momento de sacar otro.
    return "" if hablados or not puede or not tocan else min(tocan, key=lambda p: p["desde"])["que"]


def contado() -> list[str]:
    """Los chistes y curiosidades que ya le contó, para no repetirlos en otra charla."""
    return _leer()["contado"]


def anotar_contado(texto: str) -> None:
    with _cambiar() as d:
        d["contado"] = [*d["contado"], " ".join(texto.split())[:90]][-25:]


_COMO_SALIO = re.compile(r"\bhow (?:did|was|were|is)\b|\bhow'd\b|\bany (?:news|word)\b|\bhear(?:d)?\b|\bcomo (?:te |les? )?(?:fue|salio|va|quedo)\b|"
                         r"\bnoticias\b|\b(?:supiste|respondieron)\b")


def pregunto_por(que: str, respuesta: str) -> bool:
    """Si en su respuesta preguntó por ese tema, y no por otra cosa."""
    preguntas = " ".join(re.findall(r"[^.!?…]*\?", respuesta))
    return bool(_temas(que) & _temas(preguntas) or _COMO_SALIO.search(normalizar(preguntas).replace("’", "'")))


def quitar_pendiente(que: str) -> bool:
    buscado = _temas(que)
    with _cambiar() as d:
        quedan = [p for p in d["pendientes"] if 2 * len(_temas(p["que"]) & buscado) < len(_temas(p["que"]))]
        quito, d["pendientes"] = len(quedan) < len(d["pendientes"]), quedan
    return quito


def pausar_avisos(minutos: int) -> str:
    ahora = datetime.now()
    hasta = ahora + timedelta(minutes=min(max(0, minutos), 7 * 24 * 60))
    with _cambiar() as d:
        d["pausa"] = hasta.isoformat(timespec="seconds") if minutos > 0 else ""
    return f"Sin avisos hasta {idiomas.cuando(hasta, ahora)}. Los recordatorios que pidió sí suenan." if minutos > 0 \
        else "Los avisos vuelven a sonar."


def en_pausa(ahora: datetime) -> bool:
    return _leer()["pausa"] > ahora.isoformat()


def _vencidos(ahora: datetime, idioma: str = "es") -> list[Aviso]:
    salida = []
    for r in sorted(_leer()["recordatorios"], key=lambda r: r["cuando"]):
        t = datetime.fromisoformat(r["cuando"])
        if t > ahora:
            break
        tarde = ahora - t > timedelta(minutes=10)  # estaba cerrada o el PC apagado
        if idioma == "en":
            que = idiomas.cita(r["que"])
            texto = f"I missed your reminder from {idiomas.cuando(t, ahora, 'en')}: {que}." if tarde \
                else f"Here's your reminder: {que}."
        else:
            texto = f"Se me pasó avisarte {idiomas.cuando(t, ahora).replace('hoy ', '')}: {r['que']}." if tarde \
                else f"Me pediste que te recordara: {r['que']}."
        salida.append(Aviso(f"recordatorio|{r['cuando']}|{r['que']}", texto, f"le recordé «{r['que']}»", tipo="pedido"))
    return salida


def _quitar_vencido(clave: str, ahora: datetime | None = None) -> None:
    """Ya sonó. Si se repite, queda para la próxima."""
    ahora = ahora or datetime.now()
    with _cambiar() as d:
        quedan = []
        for r in d["recordatorios"]:
            if f"recordatorio|{r['cuando']}|{r['que']}" == clave:
                if not r.get("repetir"):
                    continue
                r["cuando"] = _siguiente(datetime.fromisoformat(r["cuando"]), r["repetir"], ahora, r["dia"]).isoformat(timespec="seconds")
            quedan.append(r)
        d["recordatorios"] = quedan


# ---------- Calendario ----------


def _comienzo(evento: dict) -> datetime | date | None:
    for valor in map(str, (evento.get("start") or {}).values()):
        if re.match(r"\d{4}-\d\d-\d\dT", valor):
            t = datetime.fromisoformat(valor)
            return t.astimezone().replace(tzinfo=None) if t.tzinfo else t
        if re.fullmatch(r"\d{4}-\d\d-\d\d", valor):
            return date.fromisoformat(valor)
    return None


def _rechazado(evento: dict) -> bool:
    return evento.get("status") == "cancelled" or any(
        p.get("self") and str(p.get("responseStatus", "")).lower() == "declined" for p in evento.get("attendees") or [])


def de_eventos(eventos: list[dict], ahora: datetime, minutos: int, idioma: str = "es") -> list[Aviso]:
    salida, en = [], idioma == "en"
    for e in eventos:
        t, que = _comienzo(e), _limpio(e.get("summary")) or ("an untitled event" if en else "un evento sin título")
        if t is None or _rechazado(e):
            continue
        clave = f"evento|{e.get('id')}|{t.isoformat()}"
        if isinstance(t, datetime):
            falta = (t - ahora).total_seconds() / 60
            if not -2 < falta <= minutos:
                continue
            lugar = _limpio(e.get("location"), 50)
            if en:
                que = idiomas.cita(que)
                texto = (f"In {round(falta)} minutes you have {que}, at {idiomas.hora(t, 'en')}" if falta >= 1.5
                         else f"It's time for {que}") + (f", in {idiomas.cita(lugar)}." if lugar else ".")
            else:
                texto = (f"En {round(falta)} minutos tienes {que}, a {idiomas.hora(t)}" if falta >= 1.5 else f"Ya empieza {que}") \
                    + (f", en {lugar}." if lugar else ".")
            salida.append(Aviso(clave, texto, f"le avisé del evento de su calendario de las {t:%H:%M}", tipo="hora", privado=True))
        elif 0 <= (dias := (t - ahora.date()).days) <= 1:
            texto = f"{'Tomorrow' if dias else 'Today'} on your calendar: {idiomas.cita(que)}." if en \
                else f"{'Mañana' if dias else 'Hoy'} tienes en el calendario: {que}."
            salida.append(Aviso(f"{clave}|{dias}", texto, f"le avisé de lo que tiene en su calendario el {t}", privado=True))
    return salida


# ---------- Correo ----------

_ROBOT = re.compile(r"^(no[._-]?reply|do[._-]?not[._-]?reply|notif|alert|news|info|mailer|support|soporte|marketing|promo|hello|"
                    r"team|accounts?\b|billing|service|servicio|security|bounce|updates?\b|ventas|contacto?\b)")
_ENVIOS = re.compile(r"(^|\.)(mkt|marketing|news\w*|e?mail(ing|er)?|notif\w*|accounts?|promo\w*|em?\d*|info)\.")
_CODIGO = re.compile(r"\b(?:codigo|code|clave|pin|otp|token)\b.{0,40}?\b\d[\d -]{2,8}\d\b|\b\d[\d -]{2,8}\d\b.{0,30}\b(?:codigo|code)\b|"
                     r"verif(?:y|ica) (?:your|tu)|contrasena|password")


def _es_codigo(m: dict) -> bool:
    """Un código para entrar o cambiar una clave: ni se dice ni se muestra."""
    return _CODIGO.search(normalizar(f"{m.get('subject') or ''} {str(m.get('snippet') or '')[:300]}")) is not None


def _remitente(m: dict) -> tuple[str, str]:
    direccion = str(m.get("sender") or "").lower()
    if hallada := re.search(r"[^\s<>\"]+@[^\s<>\"]+", direccion):
        direccion = hallada[0]
    nombre = next((n.get("displayName") for n in m.get("addressDisplayNames") or []
                   if str(n.get("emailAddress")).lower() == direccion), "")
    nombre = " ".join(re.findall(r"[^\W\d_]+\.?", _limpio(nombre, 60) or re.sub(r"[._-]", " ", direccion.split("@")[0]).title()))
    return direccion, nombre[:40].strip() or "alguien"


def importa(m: dict, siempre: list[str]) -> bool:
    """Lo escribió una persona, o alguien de quien pidió enterarse siempre."""
    direccion, nombre = _remitente(m)
    usuario, _, dominio = direccion.partition("@")
    if not dominio:
        return False
    for s in siempre:
        s = s.lower().lstrip("@")
        if direccion == s or dominio == s or dominio.endswith("." + s):
            return True
    etiquetas = {str(e) for e in m.get("labelIds") or []}
    if "SENT" in etiquetas or any(e.startswith("CATEGORY_") and e != "CATEGORY_PERSONAL" for e in etiquetas):
        return False
    # «Riot Games» desde riotgames.com es la empresa, no alguien.
    marca, empresa = re.sub(r"\W", "", normalizar(nombre)), re.sub(r"\W", "", dominio)
    return not (_ROBOT.search(usuario) or _ENVIOS.search(dominio) or (len(marca) > 3 and marca in empresa)
                or (len(usuario) > 3 and usuario in empresa) or _es_codigo(m))


def _quienes_escribieron(nombres: list[str], idioma: str, outlook: bool = False) -> str:
    unicos = list(dict.fromkeys(nombres))
    if idioma == "en":
        unicos, por = ["someone" if u == "alguien" else idiomas.cita(u) for u in unicos], " on Outlook" if outlook else ""
        if len(unicos) == 1:
            return f"You have {len(nombres)} emails from {unicos[0]}{por}." if len(nombres) > 1 \
                else f"You have an email from {unicos[0]}{por}."
        varios = [*unicos[:3], f"{len(unicos) - 3} more"] if len(unicos) > 3 else unicos
        return f"You have emails from {', '.join(varios[:-1])} and {varios[-1]}{por}."
    por = " por Outlook" if outlook else ""
    if len(unicos) == 1:
        return f"Te escribió {unicos[0]}{por}." if len(nombres) == 1 else f"Tienes {len(nombres)} correos de {unicos[0]}{por}."
    varios = [*unicos[:3], f"{len(unicos) - 3} más"] if len(unicos) > 3 else unicos
    return f"Te escribieron {', '.join(varios[:-1])} y {varios[-1]}{por}."


def de_correos(hilos: list[dict], siempre: list[str], dados: dict, idioma: str = "es") -> tuple[list[str], Aviso | None]:
    """Las claves de los mensajes nuevos y un solo aviso para todos."""
    nuevos = [m for h in hilos for m in (h.get("messages") or [])[-1:]
              if importa(m, siempre) and f"correo|{m.get('id')}" not in dados]
    if not nuevos:
        return [], None
    texto = _quienes_escribieron([_remitente(m)[1] for m in nuevos], idioma)
    asuntos = [_limpio(m.get("subject"), 100) for m in nuevos if not _es_codigo(m)]
    ids = ", ".join(re.sub(r"\W", "", str(m.get("threadId") or m.get("id"))) for m in nuevos[:5])
    claves = [f"correo|{m.get('id')}" for m in nuevos]
    return claves, Aviso(claves[0], texto, f"le avisé de {len(nuevos)} correo(s) sin leer en Gmail, hilos {ids}",
                         "\n".join(a for a in asuntos[:5] if a), privado=True)


_AUTOMATICO = re.compile(r"no.?reply|no.?respond|newsletter|boletin|noticias|comunicaciones|marketing|publicidad|notificacion")


def de_outlook(notificaciones: list[dict], ahora: datetime, dados: dict,
               idioma: str = "es") -> tuple[list[str], Aviso | None]:
    """Cada notificación trae quién escribe, el asunto y el comienzo del correo. Se quedan en el PC: a Claude no le llegan."""
    desde, claves, quienes, asuntos = (ahora - timedelta(hours=12)).isoformat(), [], [], []
    for n in notificaciones:
        clave, textos = f"outlook|{n['id']}|{n['hora']}", [str(t) for t in n["textos"] if str(t).strip()]
        if not textos or n["hora"] < desde or clave in dados or _AUTOMATICO.search(normalizar(textos[0])):
            continue
        asunto = {"subject": textos[1] if len(textos) > 1 else "", "snippet": " ".join(textos[2:])}
        claves.append(clave)
        quienes.append(_limpio(textos[0], 40) or "alguien")
        if not _es_codigo(asunto):
            asuntos.append(_limpio(asunto["subject"], 100))
    if not claves:
        return [], None
    return claves, Aviso(claves[0], _quienes_escribieron(quienes, idioma, outlook=True),
                         f"le avisé de {len(claves)} correo(s) de Outlook; esos no los puedes leer, solo abrirle Outlook",
                         "\n".join(a for a in asuntos[:5] if a), privado=True)


# ---------- Consulta a Google ----------


async def traer(cli=None) -> dict:
    """{"eventos": [...], "correos": [...]}. Lanza ConnectionError si Google no respondió."""
    llegado: dict[str, dict] = {}

    async def guardar(dato, _id, _contexto):
        with contextlib.suppress(ValueError, TypeError):
            r = dato["tool_response"]
            if isinstance(r, list):
                r = "".join(b.get("text", "") for b in r)
            llegado[dato["tool_name"]] = json.loads(r) if isinstance(r, str) else r
        return {"continue_": False, "stopReason": "listo"} if len(llegado) == 2 else {}

    opciones = sdk.ClaudeAgentOptions(
        system_prompt="Llama a las herramientas indicadas, todas a la vez, con esos argumentos exactos. No escribas nada.",
        tools=[], allowed_tools=[CALENDARIO + "list_events", GMAIL + "search_threads"],
        disallowed_tools=[*conexiones.AJENAS, conexiones.PREFIJO + "Google_Drive", *_SOBRAN],
        hooks={"PostToolUse": [sdk.HookMatcher(matcher=conexiones.PREFIJO + ".*", hooks=[guardar])]},
        permission_mode="dontAsk", strict_mcp_config=False, setting_sources=[], model="haiku", effort="low", max_turns=2,
        env={"ENABLE_TOOL_SEARCH": "false"}, extra_args={"no-session-persistence": None}, cwd=ARCHIVO.parent, cli_path=cli)
    hoy = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    pedido = {"list_events": {"startTime": hoy.isoformat(), "endTime": (hoy + timedelta(days=3)).isoformat(),
                              "orderBy": "startTime", "pageSize": 50},
              "search_threads": {"query": "in:inbox is:unread newer_than:2d -category:promotions -category:social -category:forums",
                                 "pageSize": 20, "view": "THREAD_VIEW_SUMMARY"}}
    async with asyncio.timeout(90), sdk.ClaudeSDKClient(opciones) as cliente:
        for _ in range(40):  # las conexiones de la cuenta tardan un momento en aparecer
            estados = {s["name"]: s["status"] for s in (await cliente.get_mcp_status())["mcpServers"]}
            if all(estados.get(f"claude.ai {n}", "pending") != "pending" for n in ("Gmail", "Google Calendar")):
                break
            await asyncio.sleep(0.5)
        await cliente.query(json.dumps(pedido))
        async for _ in cliente.receive_response():
            pass
    if not llegado:
        raise ConnectionError("Google no respondió")
    salida = {}
    if (r := llegado.get(CALENDARIO + "list_events")) is not None:
        salida["eventos"] = r.get("events") or []
    if (r := llegado.get(GMAIL + "search_threads")) is not None:
        salida["correos"] = r.get("threads") or []
    return salida


# ---------- Cuándo hablar ----------

def _en_uno(varios: list[Aviso]) -> Aviso:
    """Lo que se juntó mientras esperaba una pausa se dice de una vez."""
    if len(varios) == 1:
        return varios[0]
    junta = lambda campo, con: con.join(x for a in varios if (x := getattr(a, campo)))
    return Aviso(varios[0].clave, junta("texto", " "), junta("contexto", "; "), junta("detalle", "\n"),
                 next((a.tipo for a in varios if a.tipo != "descanso"), "descanso"), any(a.privado for a in varios))


class Avisador:
    def __init__(self, ajustes: dict, decir, libre, conectada, situacion, al_revisar, outlook):
        self.ajustes = ajustes
        self.decir = decir              # corrutina (aviso, en_voz)
        self.libre = libre              # si no está hablando ni ocupada
        self.conectada = conectada
        self.situacion = situacion      # escritorio.situacion
        self.al_revisar = al_revisar    # corrutina: Ajustes muestra cuándo fue la última revisión
        self.outlook = outlook          # las notificaciones que ya muestra el PC
        self.eventos: list[dict] = []
        self.correos: list[dict] = []
        self.proxima = datetime.min     # cuándo volver a consultar Google
        self.revisado = ""              # para Ajustes
        self._consulta: asyncio.Task | None = None
        from descanso import Descanso  # necesita Aviso
        self.descanso = Descanso()
        self.quieto = lambda: 0.0       # segundos sin tocar el PC, para no perderse la pausa entre una vuelta y otra
        self.espera_correo = lambda: False  # si le pidió avisar cuando llegue alguno
        self.asomar = None              # corrutina (texto): lo escribe en pequeño mientras llega la pausa
        self.esperando: dict[str, float] = {}  # lo que ya tocaba decir, y desde cuándo aguarda
        self.propios = []               # funciones (ahora, idioma) con avisos de otros módulos: su horario, sus gastos

    def revisar_pronto(self) -> None:
        self.proxima = datetime.min

    async def trabajar(self) -> None:
        while True:
            try:
                await self.vuelta(datetime.now())
            except Exception:
                logging.exception("Avisos")
            for _ in range(20):
                await asyncio.sleep(0.5)
                if self.esperando and self.quieto() >= HUECO:
                    break

    def en_silencio(self, ahora: datetime) -> bool:
        desde, hasta = self.ajustes["silencio_desde"], self.ajustes["silencio_hasta"]
        return desde <= ahora.hour < hasta if desde < hasta else desde != hasta and not hasta <= ahora.hour < desde

    def modo(self, aviso: Aviso, ahora: datetime, s: dict, pausa: bool) -> str:
        """«voz», «callada» (solo en pantalla) o «esperar»."""
        estorba = s["en_llamada"] or s["presentando"]
        if aviso.tipo == "pedido":
            return "callada" if estorba else "voz"
        if estorba or pausa or self.en_silencio(ahora):
            if aviso.tipo == "descanso":
                return "esperar"
            return "callada" if aviso.tipo == "hora" else "esperar"
        return "voz" if aviso.tipo == "hora" or s["sin_tocar"] < PRESENTE else "esperar"

    def hay_hueco(self, s: dict) -> bool:
        """Si no está escribiendo, moviendo el mouse, jugando ni viendo algo a pantalla completa."""
        return not self.ajustes.get("discreta") or s["sin_tocar"] >= HUECO and not s.get("inmerso")

    def _cuales_ya(self, por_decir: list, s: dict) -> list:
        """Todos si hay una pausa. Si no, los que ya esperaron lo suyo."""
        reloj = time.monotonic()
        antes, claves = self.esperando, [f"{a.tipo} {a.clave}" for _, a in por_decir]
        if self.hay_hueco(s):
            self.esperando = {}
            return por_decir
        self.esperando = {c: antes.get(c, reloj) for c in claves}
        return [p for c, p in zip(claves, por_decir)
                if reloj - self.esperando[c] >= (ESPERA.get(p[1].tipo) or (float("inf") if s.get("inmerso") else 1200))]

    async def vuelta(self, ahora: datetime) -> None:
        guardado, idioma = await asyncio.to_thread(_leer), self.ajustes["idioma"]
        s = await asyncio.to_thread(self.situacion)
        pendientes = [([], a) for a in await asyncio.to_thread(_vencidos, ahora, idioma)]
        for traer_propios in self.propios:
            pendientes += [([a.clave], a) for a in await asyncio.to_thread(traer_propios, ahora, idioma) if a.clave not in guardado["dados"]]
        if self.ajustes["avisos"] or await asyncio.to_thread(self.espera_correo):
            self._consultar_si_toca(ahora, s)
        if self.ajustes["avisos"]:
            dados = guardado["dados"]
            pendientes += [([a.clave], a) for a in de_eventos(self.eventos, ahora, self.ajustes["avisos_minutos"], idioma)
                           if a.clave not in dados]
            claves, correo = de_correos(self.correos, self.ajustes["correos_de"], dados, idioma)
            if correo:
                pendientes.append((claves, correo))
            claves, correo = de_outlook(await asyncio.to_thread(self.outlook), ahora, dados, idioma)
            if correo:
                pendientes.append((claves, correo))
        cada = modos.activo["descanso"] if modos.activo and modos.activo["descanso"] >= 0 else self.ajustes["descanso_minutos"]
        if aviso := self.descanso.mirar(ahora, s["sin_tocar"], cada, idioma):
            pendientes.append(([], aviso))
        pausa = guardado["pausa"] > ahora.isoformat()
        por_decir = []
        for claves, aviso in pendientes:
            modo = self.modo(aviso, ahora, s, pausa or modos.sin_avisos() and aviso.tipo != "descanso")
            if modo == "voz":
                por_decir.append((claves, aviso))
            elif modo == "callada":
                await self._anotar(claves, aviso, ahora)
                await self.decir(aviso, False)
        if not por_decir:
            self.esperando = {}
        elif self.libre():
            ya_esperaban = set(self.esperando)
            if juntos := self._cuales_ya(por_decir, s)[:3]:
                for claves, aviso in juntos:
                    await self._anotar(claves, aviso, ahora)
                await self.decir(_en_uno([a for _, a in juntos]), True)
            for _, aviso in por_decir:
                if self.asomar and aviso.tipo in ESPERA and (c := f"{aviso.tipo} {aviso.clave}") in self.esperando and c not in ya_esperaban:
                    await self.asomar(aviso.texto)

    async def _anotar(self, claves: list[str], aviso: Aviso, ahora: datetime) -> None:
        """Antes de decirlo: es mejor perder un aviso que repetirlo sin parar."""
        if aviso.tipo == "pedido":
            await asyncio.to_thread(_quitar_vencido, aviso.clave, ahora)
        elif aviso.tipo == "descanso":
            self.descanso.dado(ahora)
        for clave in claves:
            await asyncio.to_thread(anotar_dado, clave, ahora)

    def _consultar_si_toca(self, ahora: datetime, s: dict) -> None:
        if (ahora < self.proxima or not self.conectada() or self.en_silencio(ahora) or s["sin_tocar"] > 600
                or (self._consulta and not self._consulta.done())):
            return
        self.proxima = ahora + CADA
        self._consulta = asyncio.create_task(self._consultar())

    async def _consultar(self) -> None:
        try:
            r = await traer()
        except Exception as e:  # sin internet, sin cupo del plan o sin Google: se intenta más tarde
            logging.warning("No pude revisar Google: %s %s", type(e).__name__, e)
            self.proxima = datetime.now() + TRAS_FALLO
            self.revisado = "No pude revisar tu Google. Lo intento otra vez en un rato."
            await self.al_revisar()
            return
        self.eventos, self.correos = r.get("eventos", self.eventos), r.get("correos", self.correos)
        faltan = [n for n, k in (("el calendario", "eventos"), ("el correo", "correos")) if k not in r]
        self.revisado = f"Última revisión: {datetime.now():%H:%M}." + (f" No pude leer {faltan[0]}." if faltan else "")
        logging.info("Google revisado: %d eventos, %d correos sin leer", len(self.eventos), len(self.correos))
        await self.al_revisar()
