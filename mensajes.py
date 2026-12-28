"""WhatsApp: mensajes y archivos desde la aplicación instalada, sin traerla al frente, y a quién se refiere cada nombre.

Un nombre mal oído se reconoce por cómo suena, contra la lista de sus contactos, que se lee de WhatsApp una vez por semana y
no sale del PC: a Claude solo le llegan los pocos nombres parecidos cuando hay que preguntar.
"""

import contextlib
import json
import logging
import re
import threading
import time
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

import detras
import trabajos
from comun import CASA, Rechazada, escribir_json, leer_json, normalizar
from cosas import BOTON, CAMPO, CELDA, TITULO, Cosa

AGENDA = CASA / ".lena" / "contactos.json"
LISTA = CASA / ".lena" / "whatsapp.json"
recientes: dict[str, float] = {}  # a quién le escribió hace poco, y cuándo


def _agenda() -> dict[str, str]:
    try:
        return json.loads(AGENDA.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError:
        raise Rechazada("La agenda de contactos está dañada.")


def ver_contactos() -> str:
    return json.dumps(_agenda(), ensure_ascii=False) if _agenda() else "La agenda está vacía."


def guardar_contacto(nombre: str, telefono: str) -> str:
    numero = telefono.strip()  # también vale el nombre que tiene en WhatsApp: «mamá» puede ser «Mami Linda»
    if not re.search(r"[^\W\d_]", numero):
        numero = re.sub(r"\D", "", numero)
        if not 10 < len(numero) < 16:
            raise Rechazada("Falta el código de país en el número.")
    if not nombre.strip():
        raise Rechazada("Falta el nombre.")
    AGENDA.write_text(json.dumps(_agenda() | {nombre.strip(): numero}, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    return f"Guardé a {nombre} como {numero}."


def buscar_contacto(contacto: str) -> tuple[str, str]:
    """(nombre, número o nombre en WhatsApp). Si no está en la agenda se busca en WhatsApp tal como lo dijo."""
    if re.fullmatch(r"[+\d\s()-]+", contacto):
        numero = re.sub(r"\D", "", contacto)
        if not 10 < len(numero) < 16:
            raise Rechazada("Falta el código de país en el número.")
        return contacto, numero
    buscado, agenda = normalizar(contacto), _agenda()
    exactos = [n for n in agenda if normalizar(n) == buscado]
    parecidos = exactos or [n for n in agenda if buscado in normalizar(n).split()
                            or SequenceMatcher(None, buscado, normalizar(n)).ratio() > 0.85]
    if len(parecidos) > 1:
        raise Rechazada(f"Hay varios contactos parecidos: {', '.join(parecidos)}. Pregunta cuál.")
    return (parecidos[0], agenda[parecidos[0]]) if parecidos else (contacto, contacto)


def es_el_mismo(contacto: str) -> bool:
    """Su propio chat: «mándame esto al WhatsApp»."""
    return _YO.fullmatch(normalizar(contacto)) is not None


# ---------- A quién se refiere ----------

_YO = re.compile(r"(?:a )?(?:yo|mi|tu|conmigo|mi mismo|mi (?:propio )?(?:chat|celular|numero|whatsapp))")
_SOBRA = re.compile(r"^(?:a |al |el |la |mi |los |las |del? |grupo |chat )+")
_SONIDOS = [(re.compile(a), b) for a, b in (
    (r"[^\w ]|_", " "), (r"ph", "f"), (r"ch", "C"), (r"\bs(?=[ptkmnlc])", "es"), (r"ll", "Y"), (r"y(?![aeiou])|(?<=[^aeiou ])y", "i"),
    (r"jh?|y|g(?=[ei])", "Y"), (r"h", ""), (r"v", "b"), (r"c(?=[ei])|[zx]", "s"), (r"qu(?=[ei])|[cq]", "k"), (r"gu(?=[ei])", "g"),
    (r"w", "u"), (r"m\b", "n"), (r"(.)\1+", r"\1"), (r"(?<=\w\w\w)[sd]\b", ""))]


def _como_suena(texto: str) -> str:
    """«Yesica» y «Jessica» quedan iguales. Sin eses finales, que en la costa casi no se oyen."""
    texto = normalizar(texto)
    for patron, cambio in _SONIDOS:
        texto = patron.sub(cambio, texto)
    return " ".join(texto.split())


def _sin_adornos(texto: str) -> str:
    return " ".join(re.findall(r"\w+", normalizar(texto)))


def reconocer(dicho: str, nombres: list[str]) -> tuple[list[str], list[str]]:
    """(los que se llaman así, los que solo se parecen). Van juntos los que valen lo mismo: con dos, no se elige."""
    buscado = _sin_adornos(dicho)
    buscado = _SOBRA.sub("", buscado) or buscado
    for forma in (_sin_adornos, _como_suena):
        clave = forma(buscado)
        iguales = [n for n in nombres if forma(n) == clave]
        if iguales or not clave:
            return iguales, []
        if len(clave) > 2 and (todas := [n for n in nombres if set(clave.split()) <= set(forma(n).split())]):
            return todas, []
    palabras = _como_suena(buscado).split()

    def parecido(n: str) -> float:
        suyas = _como_suena(n).split() or [""]
        return sum(max(SequenceMatcher(None, p, s).ratio() for s in suyas) for p in palabras) / len(palabras)

    notas = sorted(((parecido(n), n) for n in nombres), key=lambda x: -x[0])[:4]
    return [], [n for nota, n in notas if nota >= 0.62 and nota >= notas[0][0] - 0.15]


class _Duda:
    """Preguntó a quién. Lo que conteste completa la misma orden: no hay que volver a pedirle permiso."""
    dijo, texto, nombres, hasta = "", "", (), 0.0


def _dudar(dijo: str, texto: str, nombres: list[str]) -> None:
    _Duda.dijo, _Duda.texto, _Duda.nombres, _Duda.hasta = dijo, texto, tuple(nombres), time.monotonic() + 300


def sigue_la_duda(texto: str) -> bool:
    """El mismo mensaje que él ya ordenó enviar, y que quedó esperando a que dijera a quién."""
    return time.monotonic() < _Duda.hasta and SequenceMatcher(None, normalizar(texto), normalizar(_Duda.texto)).ratio() > 0.6


def fue_ofrecido(contacto: str) -> bool:
    return time.monotonic() < _Duda.hasta and _sin_adornos(contacto) in map(_sin_adornos, _Duda.nombres)


# ---------- La ventana de WhatsApp ----------

MENSAJE, COMENTARIO = "Escribir un mensaje", "Añade un comentario"  # cómo llama WhatsApp a cada campo
BUSCAR, NUEVO = "Buscar un chat", "Buscar nombre"
LIMPIAR = ("End icon button", "Cancelar búsqueda", "Borrar búsqueda")
CUENTALO = " Cuéntaselo en una frase corta."
# Lo que WhatsApp lee junto al nombre en cada fila: «2 mensajes no leídos Ana 3:05 p. m. Chat silenciado»
_ANTES = re.compile(r"^(?:\d+ (?:mensajes?|menciones?) (?:no leíd[oa]s?|sin leer) )?(?:Ver estado (?:de )?)?", re.I)
_DESPUES = re.compile(r"(?:\s+(?:Chat (?:silenciado|fijado)|\d{1,2}:\d\d(?:\s*[ap]\.?\s*m\.?)?|hoy|ayer|lunes|martes|miércoles|jueves|viernes|sábado|domingo|"
                      r"\d{1,2}/\d{1,2}/\d{2,4}))+$", re.I)
_turno, _apuro = threading.Lock(), threading.Event()


def _esperar(w, condicion, segundos: float = 6):
    """Vuelve a mirar la ventana hasta que se cumpla."""
    limite = time.monotonic() + segundos
    while True:
        if hallado := condicion(w.cosas()):
            return hallado
        if time.monotonic() > limite:
            return None
        time.sleep(0.1)


def _hay(tipo: int, *comienzos: str):
    return lambda cosas: next((c for c in cosas if c.tipo == tipo and c.nombre.startswith(comienzos)), None)


def _filas(cosas: list[Cosa], completas: bool = False) -> list[tuple[str, Cosa]]:
    """(nombre, dónde) de cada persona o grupo. Cada fila trae varias celdas: la entera, y dentro el nombre con la hora.

    Sin la de adentro, la entera es el nombre solo si no trae nada más: si no, serían palabras de un mensaje. `completas` deja por fuera
    las que no la traen: en la lista de chats son las que todavía se están dibujando, con el nombre pegado a la fecha y al mensaje.
    """
    filas: list[list[Cosa]] = []
    for c in cosas:
        if c.tipo == CELDA:
            if filas and abs(filas[-1][0].y - c.y) < 30:
                filas[-1].append(c)
            else:
                filas.append([c])
    titulos = {(c.nombre, c.y // 12) for c in cosas if c.tipo == TITULO}
    personas = []
    for f in filas:
        dentro = next((c.nombre for c in f if c.nombre != f[0].nombre), "")
        if not dentro and (completas or _ANTES.match(f[0].nombre)[0]):
            continue
        nombre = _DESPUES.sub("", _ANTES.sub("", dentro or f[0].nombre))
        if nombre and not any((nombre, f[0].y // 12 + k) in titulos for k in (-1, 0, 1)):  # «Chats» y «Mensajes» separan, no son nadie
            personas.append((nombre, f[0]))
    return personas


def _de_la_busqueda(cosas: list[Cosa]) -> list[tuple[str, Cosa]]:
    """Personas y grupos hallados, sin los mensajes que contienen esa palabra, que van después."""
    fin = next((i for i, c in enumerate(cosas) if c.tipo in (TITULO, CELDA) and c.nombre == "Mensajes"), len(cosas))
    return _filas(cosas[:fin])


def _del_panel(cosas: list[Cosa]) -> list[tuple[str, Cosa]]:
    """Las personas de «Nuevo chat», sin los chats que quedan debajo."""
    titulos = [i for i, c in enumerate(cosas) if c.tipo == TITULO and c.nombre in ("Nuevo chat", "Chats")]
    inicio = next((i for i in titulos if cosas[i].nombre == "Nuevo chat"), None)
    if inicio is None:
        return []
    return _filas(cosas[inicio:next((i for i in titulos if i > inicio), len(cosas))])


def _al_comienzo(w) -> Cosa:
    """La lista de chats con el buscador vacío, venga de donde venga. Devuelve el buscador."""
    listo = _esperar(w, lambda cosas: _hay(BOTON, "Nuevo chat", "Iniciar sesión", "Chats", "Atrás")(cosas), detras.ESPERA)
    if not listo:
        raise Rechazada("WhatsApp no terminó de cargar. No envié nada.")
    if listo.nombre == "Iniciar sesión":
        w.mostrar()
        raise Rechazada("No envié nada: WhatsApp no tiene la sesión iniciada en este computador. Se la dejé abierta; hay que darle a "
                        "Iniciar sesión y escanear el código desde el celular, en Dispositivos vinculados.")
    for _ in range(4):
        cosas = w.cosas()
        panel = any(c.tipo == TITULO and c.nombre == "Nuevo chat" for c in cosas)
        if not panel and (campo := _hay(CAMPO, BUSCAR)(cosas)):
            return campo
        salida = panel and _hay(BOTON, "Atrás")(cosas) or _hay(BOTON, *LIMPIAR)(cosas) or _hay(BOTON, "Chats")(cosas)
        if salida:
            w.pulsar(salida)
        _esperar(w, lambda cosas: _hay(CAMPO, BUSCAR)(cosas), 0.8)
    raise Rechazada("No pude llegar a la lista de chats de WhatsApp. No envié nada.")


def _escribir_en(w, campo: Cosa, texto: str) -> None:
    w.pulsar(campo)
    time.sleep(0.1)
    w.escribir(texto)


def _buscar(w, quien: str, panel: bool, vale) -> list[tuple[str, Cosa]]:
    """Las filas que le valen a `vale`, cuando la lista ya se quedó quieta: antes, el clic caería en otra."""
    campo = _al_comienzo(w)
    mirar = _de_la_busqueda
    if panel:
        w.pulsar(_hay(BOTON, "Nuevo chat")(w.cosas()))
        campo, mirar = _esperar(w, _hay(CAMPO, NUEVO)), _del_panel
        if not campo:
            raise Rechazada("WhatsApp no abrió la lista de contactos. No envié nada.")
    if quien:
        _escribir_en(w, campo, quien)
        _esperar(w, lambda cosas: campo not in cosas, 1)  # con letras, el campo pierde su nombre
    antes: list = []

    def quieta(cosas):
        nonlocal antes
        ahora = [f for f in mirar(cosas) if vale(f[0])]
        igual, antes = bool(ahora) and ahora == antes, ahora
        return igual and ahora
    return _esperar(w, quieta, 1.6 if quien else 3) or []


def _es_su_chat(cosas: list[Cosa], nombre: str) -> bool:
    """El encabezado y el campo dicen de quién es el chat abierto."""
    if not _hay(CAMPO, MENSAJE)(cosas):
        return False
    if nombre.endswith("(Tú)"):
        return any(c.tipo == BOTON and c.nombre.startswith("Información") and c.nombre.endswith("(Tú)") for c in cosas)
    limpio = re.escape(_sin_adornos(nombre))
    return any(re.fullmatch(rf"(?:informacion (?:de contacto|del grupo|de la empresa|de la comunidad)|escribir un mensaje (?:para|a|al grupo)) {limpio}",
                            _sin_adornos(c.nombre)) for c in cosas if c.tipo in (BOTON, CAMPO))


def _escoger(contacto: str, texto: str) -> tuple[str, list[str]]:
    """El nombre exacto con que lo tiene guardado, o vacío y los que se parecen. Si hay que preguntar, no sigue."""
    lista = leer_json(LISTA, {"contactos": [], "grupos": []})
    grupo = re.search(r"\bgrupo\b", normalizar(contacto))
    primero, luego = (lista["grupos"], lista["contactos"]) if grupo else (lista["contactos"], lista["grupos"])
    seguros, quizas = reconocer(contacto, primero)
    if not seguros:
        # A un grupo lo lee mucha gente: sin que diga «grupo», solo vale con su nombre completo.
        otros = reconocer(contacto, luego)
        seguros = otros[0] if grupo else [n for n in otros[0] if _sin_adornos(n) == _sin_adornos(contacto)]
        quizas = (quizas + [n for n in (otros[0] or otros[1]) if n not in seguros])[:4]
    seguros = list(dict.fromkeys(seguros))
    if len(seguros) > 1:
        _dudar(contacto, texto, seguros[:6])
        raise Rechazada(f"Tiene varios: {', '.join(seguros[:6])}. Pregunta cuál; cuando lo diga, envíalo de una vez con ese nombre.")
    return (seguros[0], []) if seguros else ("", quizas)


def _abrir_chat(w, contacto: str, texto: str) -> str:
    """Lo busca como lo haría a mano y comprueba que quedó abierto ese chat y no otro."""
    quizas: list[str] = []
    if es_el_mismo(contacto):
        intentos = [("", True, lambda n: n.endswith("(Tú)"))]
    elif re.fullmatch(r"[+\d\s()-]+", contacto):
        intentos = [(contacto, True, lambda n: not n.endswith("(Tú)"))]
    else:
        nombre, quizas = _escoger(contacto, texto)
        ese = (lambda n: _sin_adornos(n) == _sin_adornos(nombre)) if nombre else (lambda n: bool(reconocer(contacto, [n])[0]))
        intentos = [(nombre or contacto, False, ese), (nombre or contacto, True, ese)]
    for quien, panel, vale in intentos:
        if filas := _buscar(w, quien, panel, vale):
            if quien:  # el que se llama justo así gana al que además tiene apellido
                mejores = reconocer(quien, [n for n, _ in filas])[0]
                filas = [f for f in filas if f[0] in mejores] or filas
            break
    else:
        _al_comienzo(w)
        _dudar(contacto, texto, quizas)
        if quizas:
            raise Rechazada(f"No tiene a nadie que se llame {contacto}. Lo más parecido: {', '.join(quizas)}. Pregúntale si es "
                            f"{'esa persona' if len(quizas) == 1 else 'alguno de ellos'}; si dice que sí, envíalo de una vez con ese nombre.")
        raise Rechazada(f"No encontré a {contacto} en WhatsApp. Pregunta cómo lo tiene guardado, envíalo con ese nombre y anótalo con guardar_contacto.")
    if len(distintos := list(dict.fromkeys(n for n, _ in filas))) > 1 or len(filas) > 1:
        _al_comienzo(w)
        _dudar(contacto, texto, distintos[:6])
        raise Rechazada(f"En WhatsApp hay varios: {', '.join(distintos[:6])}. Pregunta cuál." if len(distintos) > 1 else
                        f"En WhatsApp hay {len(filas)} chats que se llaman {distintos[0]}. No envié nada: que lo mande a mano, o que cambie uno de nombre.")
    nombre, fila = filas[0]
    for _ in range(2):
        w.pulsar(fila)
        if cosas := _esperar(w, lambda cosas: _es_su_chat(cosas, nombre) and cosas, 2.5):
            if _hay(BOTON, "Información del grupo")(cosas) and not re.search(r"\bgrupo\b", normalizar(contacto)) \
                    and _sin_adornos(nombre) != _sin_adornos(contacto) and not fue_ofrecido(nombre):
                _al_comienzo(w)
                _dudar(contacto, texto, [nombre])
                raise Rechazada(f"Lo más parecido: el grupo {nombre}. Pregúntale si es ese; si dice que sí, envíalo de una vez con ese nombre.")
            return nombre
    raise Rechazada(f"No pude comprobar que se abriera el chat de {nombre}. No envié nada.")


# ---------- La lista de contactos ----------

class _Interrumpida(Exception):
    pass


def _subir(w) -> None:
    """La lista de chats, hasta arriba. Un solo giro grande a veces se queda a medio camino."""
    lugar, antes, quieta = _al_comienzo(w)._replace(y=600), None, 0
    for _ in range(40):
        w.rueda(lugar, 100)
        time.sleep(0.25)
        filas = _filas(w.cosas())
        quieta = quieta + 1 if filas and filas == antes else 0
        antes = filas
        if quieta == 3:
            return


def _recorrer(w, mirar) -> list[str]:
    """Todos los nombres de una lista, bajando por ella."""
    nombres: dict[str, None] = {}
    antes: list = []
    quieta = 0
    for _ in range(3000):
        if _apuro.is_set() or w.delante():
            raise _Interrumpida
        filas = mirar(w.cosas())
        nombres.update(dict.fromkeys(n for n, _ in filas))
        if filas and filas != antes:
            quieta, antes = 0, filas
            w.rueda(filas[len(filas) // 2][1], -3)  # de a media pantalla: más rápido se salta nombres
        else:
            quieta += 1
            if quieta == 8:  # llegó al final
                break
            if quieta == 4 and filas:  # o se perdió ese giro
                w.rueda(filas[len(filas) // 2][1], -3)
        time.sleep(0.1)
    return list(nombres)


def leer_lista() -> bool:
    """Lee cómo tiene guardadas a sus personas y sus grupos. No abre ningún chat. Falso si hubo que dejarlo para después."""
    if not _turno.acquire(blocking=False):
        return False
    try:
        with detras.abierta() as w:
            _al_comienzo(w)
            w.pulsar(_hay(BOTON, "Nuevo chat")(w.cosas()))
            if not _esperar(w, _hay(CAMPO, NUEVO)):
                return False
            contactos = [n for n in _recorrer(w, _del_panel) if not n.startswith(("Nuevo ", "Nueva ")) and re.search(r"[^\W\d_]", n)]
            _subir(w)
            chats = _recorrer(w, lambda cosas: _filas(cosas, completas=True))
            _subir(w)
        if len(contactos) < 3:
            return False
        suyos = set(map(_sin_adornos, contactos))
        grupos = [n for n in chats if re.search(r"[^\W\d_]", n) and _sin_adornos(n) not in suyos and not n.endswith("(Tú)")]
        escribir_json(LISTA, {"fecha": str(date.today()), "contactos": contactos, "grupos": grupos})
        logging.info("Lista de WhatsApp: %d contactos y %d grupos", len(contactos), len(grupos))
        return True
    except (_Interrumpida, Rechazada):
        return False
    finally:
        _turno.release()


def toca_leer_la_lista() -> bool:
    if not detras.POR_DETRAS or not detras.corriendo():
        return False
    fecha = leer_json(LISTA, {"fecha": ""})["fecha"]
    return not fecha or (date.today() - date.fromisoformat(fecha)).days >= 7


# ---------- Enviar ----------

_ADJUNTO = re.compile(r"Abrir [^,]+, (.+), elemento \d+ de \d+")


def _adjuntos(cosas: list[Cosa]) -> list[str]:
    """Los archivos que se ven en la vista previa, antes de enviarlos."""
    return sorted(m[1] for c in cosas if c.tipo == BOTON and (m := _ADJUNTO.fullmatch(c.nombre)))


def _boton_enviar(cosas: list[Cosa]):
    return next((c for c in cosas if c.tipo == BOTON and re.fullmatch(r"Enviar(?: \d+ seleccionados?)?", c.nombre)), None)


def _descartar(w) -> None:
    """Quita lo que no se va a enviar: los archivos, y el comentario, que WhatsApp deja escrito en el chat."""
    w.escape()
    if boton := _esperar(w, _hay(BOTON, "Descartar"), 2):
        w.pulsar(boton)
    if _esperar(w, lambda cosas: not _adjuntos(cosas) and _hay(CAMPO, MENSAJE)(cosas), 3):
        _borrar(w)


def _borrar(w) -> None:
    if (campo := _hay(CAMPO, MENSAJE)(w.cosas())) and (w.escrito(MENSAJE) or "").strip():
        w.pulsar(campo)
        time.sleep(0.1)
        w.vaciar()


def _teclear(w, texto: str, campo: str) -> bool:
    """Escribe y comprueba que en ese campo quedó todo, y solo eso."""
    if not (donde := _esperar(w, _hay(CAMPO, campo))):
        return False
    _escribir_en(w, donde, re.sub(r"\s+", " ", texto))  # un salto de línea lo enviaría a medias
    limpio = re.sub(r"\s", "", texto)
    return bool(_esperar(w, lambda _: re.sub(r"\s", "", w.escrito(campo) or "") == limpio, 4))


def enviar_whatsapp(contacto: str, texto: str, archivos: list[Path] = ()) -> str:
    quien, destino = buscar_contacto(contacto)
    texto = texto.strip()
    if not texto and not archivos:
        raise Rechazada("El mensaje está vacío.")
    comienzo, bien = time.monotonic(), False
    _apuro.set()  # si estaba leyendo la lista, la suelta
    with _turno:
        _apuro.clear()
        try:
            with detras.abierta() as w:
                nombre = _enviar(w, destino, texto, archivos)
            bien = True
        finally:
            logging.info("WhatsApp: %s en %.1f s", "enviado" if bien else "no se envió", time.monotonic() - comienzo)
    if fue_ofrecido(nombre) and sigue_la_duda(texto) and _sin_adornos(_Duda.dijo) != _sin_adornos(nombre):
        AGENDA.write_text(json.dumps(_agenda() | {_Duda.dijo.strip(): nombre}, ensure_ascii=False, indent=2), encoding="utf-8")  # la próxima no pregunta
    _Duda.hasta = 0.0
    recientes[nombre] = time.monotonic()
    que = ", ".join(p.name for p in archivos) or "el mensaje"
    a_quien = "su propio chat" if es_el_mismo(contacto) else nombre
    # Con archivos, o si el contacto se llama distinto a como lo dijo, que sepa qué salió y a quién.
    return f"Envié {que} a {a_quien} por WhatsApp." + (CUENTALO if archivos or normalizar(nombre) != normalizar(quien) else "")


def _enviar(w, destino: str, texto: str, archivos: list[Path]) -> str:
    nombre = _abrir_chat(w, destino, texto)
    if (previo := w.escrito(MENSAJE)) is None or previo.strip():
        raise Rechazada(f"No envié nada: en el chat de {nombre} ya hay algo escrito sin enviar. Pregúntale qué hace con eso.")
    if archivos:
        w.pulsar(_esperar(w, _hay(CAMPO, MENSAJE)))
        with trabajos.en_el_portapapeles(archivos):
            w.pegar()
            esperados = sorted(p.name for p in archivos)
            segundos = 10 + 2 * len(archivos) + sum(p.stat().st_size for p in archivos) / 20_000_000
            listos = _esperar(w, lambda cosas: _adjuntos(cosas) == esperados and _boton_enviar(cosas), segundos)
        if not listos:
            _descartar(w)
            raise Rechazada("No envié nada: WhatsApp no aceptó los archivos tal como eran.")
        if texto and not _teclear(w, texto, COMENTARIO):
            _descartar(w)
            raise Rechazada("No envié nada: no pude escribir el mensaje que acompaña a los archivos.")
    elif not _teclear(w, texto, MENSAJE):
        _borrar(w)
        raise Rechazada("No envié nada: no pude comprobar que el mensaje quedara bien escrito. Lo borré.")
    # Todo a la vez, justo antes: si entretanto tocó WhatsApp, puede haber otro chat abierto.
    boton = _esperar(w, lambda cosas: _boton_enviar(cosas) and (archivos or _es_su_chat(cosas, nombre)) and _boton_enviar(cosas), 3)
    if not boton:
        raise Rechazada(f"No envié nada: algo cambió en WhatsApp mientras lo preparaba. Quedó escrito para {nombre}, sin enviar.")
    w.pulsar(boton)
    if not _esperar(w, lambda cosas: not _boton_enviar(cosas) and not _adjuntos(cosas), 10):
        raise Rechazada("Le di a enviar, pero no pude comprobar que saliera. No lo repitas; que el usuario mire WhatsApp.")
    with contextlib.suppress(Rechazada):
        _al_comienzo(w)  # deja vacío el buscador
    return nombre
