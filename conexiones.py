"""Gmail, Calendar y Drive (con las conexiones de la cuenta de Claude) y qué necesita permiso al enviar.

Un mensaje sale sin preguntar cuando el usuario lo ordenó y el destinatario está en sus propias
palabras. Si no coincide se pregunta: un correo leído podría traer instrucciones escondidas.
"""

import re
from pathlib import Path

import trabajos
from comun import Rechazada, normalizar

SERVICIOS = {"Gmail": "gmail", "Google_Calendar": "calendario", "Google_Drive": "drive"}
PREFIJO = "mcp__claude_ai_"
# El resto de conexiones de la cuenta no se cargan.
AJENAS = [PREFIJO + n for n in (
    "Canva", "Figma", "Asana", "PubMed", "Claude_Docs", "HyperFrames_by_HeyGen", "Google_Slides",
    "Google_Sheets", "Google_Docs", "Microsoft_365")]

_CONSULTAS = ("list_", "get_", "search_", "read_", "suggest_", "download_")
# Cambios que se pueden deshacer y no salen de la cuenta.
_LIBRES = {"create_draft", "update_draft", "label_thread", "unlabel_thread", "label_message", "unlabel_message",
           "update_message_labels", "create_label", "update_label", "untrash_thread", "untrash_message",
           "unmark_thread_spam", "unmark_message_spam", "respond_to_event", "copy_file", "create_file", "update_file"}
_TITULOS = {
    "send_message": "Enviar un correo", "reply": "Responder un correo", "forward": "Reenviar un correo",
    "create_event": "Crear un evento con invitados", "update_event": "Cambiar un evento con invitados",
    "delete_event": "Borrar un evento", "share_file": "Compartir un archivo de Drive",
    "trash_file": "Enviar un archivo de Drive a la papelera", "trash_thread": "Enviar correos a la papelera",
    "trash_message": "Enviar un correo a la papelera", "delete_draft": "Borrar un borrador",
}
_ENVIAR = re.compile(r"\b(mand|envi|respond|respuest|contest|reenvi|escrib|dile|diles|avis|invit|agend|publi|pas[ae](?:me|le|se|nos))")
SI = re.compile(r"^\W*(si|dale|ok|okey|vale|claro|hazlo|adelante|perfecto|correcto|eso)\b")


def partes(nombre: str) -> tuple[str, str]:
    """«mcp__claude_ai_Gmail__reply» → («Gmail», «reply»)."""
    servicio, _, accion = nombre.removeprefix(PREFIJO).partition("__")
    return servicio, accion


def es_consulta(accion: str) -> bool:
    return accion.startswith(_CONSULTAS)


def ordeno_enviar(dicho: list[str]) -> bool:
    """`dicho` son las últimas frases del usuario, la más reciente al final."""
    frases = [normalizar(f) for f in dicho]
    if not frases:
        return False
    if _ENVIAR.search(frases[-1]):
        return True
    return bool(SI.match(frases[-1]) and any(_ENVIAR.search(f) for f in frases[:-1]))


def menciono(destinatario: str, dicho: list[str]) -> bool:
    """El usuario nombró a esta persona, o dictó su dirección o número."""
    hablado = normalizar(" ".join(dicho))
    buscado = normalizar(destinatario)
    if "@" in buscado:
        if buscado in hablado.replace(" arroba ", "@").replace(" punto ", "."):
            return True
        # «Juan Pérez» sirve para juan.perez@…, pero no cuenta el dominio, que puede ser de cualquiera.
        trozos = [t for t in re.findall(r"[a-zñ]+", buscado.split("@")[0]) if len(t) > 2]
        dichas = set(re.findall(r"[a-zñ]{3,}", hablado))
        return any(t in dichas for t in trozos)
    if re.fullmatch(r"[+\d\s()-]+", buscado):
        numero = re.sub(r"\D", "", buscado)
        return len(numero) >= 7 and numero in re.sub(r"\D", "", hablado)
    return bool(buscado) and re.search(rf"\b{re.escape(buscado)}\b", hablado) is not None


def _correos(*listas) -> list[str]:
    salida = []
    for lista in listas:
        for x in [lista] if isinstance(lista, (str, dict)) else lista or []:
            salida.append(str(x.get("email", x)) if isinstance(x, dict) else str(x))
    return salida


ADJUNTO = "archivo:"  # Claude pone la ruta, y aquí se cambia por el archivo


def adjuntos(a: dict) -> list[str]:
    """Las rutas que quiere adjuntar a un correo."""
    contenidos = [str(x.get("content", "")) for x in a.get("attachments") or [] if isinstance(x, dict)]
    if any(not c.startswith(ADJUNTO) for c in contenidos):
        raise Rechazada(f"Para adjuntar, pon en content la ruta del archivo así: {ADJUNTO}C:\\Users\\...\\informe.pdf")
    return [c.removeprefix(ADJUNTO).strip() for c in contenidos]


def evaluar(accion: str, a: dict, dicho: list[str], archivos: list[Path] = ()) -> dict | None:
    """None: puede hacerse sin preguntar. Lo que no se conoce, se pregunta."""
    if es_consulta(accion) or accion in _LIBRES:
        return None
    para = _correos(a.get("to"), a.get("cc"), a.get("bcc"), a.get("attendees"), a.get("attendeeEmails"),
                    a.get("addedAttendees"), a.get("addedAttendeeEmails"))
    if accion in ("create_event", "update_event") and not para:
        return None
    # Un borrador ya escrito no dice aquí a quién va, así que se enseña antes.
    if accion in ("send_message", "reply", "forward", "create_event", "update_event") and not a.get("draftId"):
        if ordeno_enviar(dicho) and (para or accion == "reply") and all(menciono(p, dicho) for p in para) \
                and all(trabajos.es_el_que_pidio(p, dicho) for p in archivos):
            return None
    detalle = [f"Para: {', '.join(para)}" if para else ""]
    if a.get("draftId"):
        detalle.append("Es un borrador que ya está en tu Gmail.")
    detalle += [str(a.get(c) or "") for c in ("subject", "summary", "body", "forwardText", "emailAddress")]
    if archivos:
        detalle.append("Adjuntos:\n" + trabajos.describir(archivos))
    if a.get("permissionId") == "anyoneWithLink":
        detalle.append("Lo podrá ver cualquiera que tenga el enlace.")
    if a.get("htmlBody") and not a.get("body"):
        detalle.append(re.sub(r"<[^>]+>", " ", a["htmlBody"]))
    texto = "\n".join(d for d in detalle if d)
    return {"titulo": _TITULOS.get(accion, "Hacer un cambio en tu cuenta de Google"), "motivo": "",
            "detalle": texto or f"Acción: {accion.replace('_', ' ')}"}


def resumen(a: dict) -> str:
    for clave in ("subject", "summary", "title", "query", "fullText", "body"):
        if a.get(clave):
            return str(a[clave])[:120]
    return ", ".join(_correos(a.get("to")))[:120]
