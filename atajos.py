"""Órdenes simples que se resuelven en el PC, al instante y sin gastar el plan de Claude.

Solo se aceptan frases que coinciden enteras. Ante la mínima duda devuelve None y lo piensa Claude.
"""

import re

import aparte
import conectores
import en_mano
import fallos
import mesas
import modos
import trucos
from comun import normalizar

_CORTESIA = re.compile(r"^(?:oye|hey|ey|bueno|a ver|por favor|porfa|puedes|podrias|quiero que|necesito que)\s+"
                       r"|\s+(?:por favor|porfa|porfavor|gracias|ya|ahora|ahi)$")
_CLIC = r"(?:haz|has|da|dale|pon)?(?: ?un)? ?"
_MOUSE = {"accion": "clic", "donde": "", "x": -1, "y": -1, "hasta_x": -1, "hasta_y": -1}
_NUMEROS = {"cero": 0, "diez": 10, "quince": 15, "veinte": 20, "veinticinco": 25, "treinta": 30, "cuarenta": 40,
            "cincuenta": 50, "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100}
_FIJAS = [
    (r"(?:sube|subele|sube un poco|mas)(?: al| el)? ?(?:volumen)?|subele un poco|(?:pon(?:lo|la|le)? )?mas (?:fuerte|duro|alto|volumen)(?: a la musica)?", "controlar_sonido", {"accion": "subir_volumen"}),
    (r"(?:baja|bajale|baja un poco|menos)(?: al| el)? ?(?:volumen)?|bajale un poco|(?:pon(?:lo|la|le)? )?(?:mas (?:bajo|bajito|suave|pasito)|menos volumen)(?: a la musica)?", "controlar_sonido", {"accion": "bajar_volumen"}),
    (r"silencia(?:te|r)?(?: el (?:pc|sonido|volumen))?|quita el sonido|mute", "controlar_sonido", {"accion": "silenciar"}),
    (r"(?:pausa|pausar|pausame|deten|para|pon en pausa|ponle pausa a)l?(?: el)? video", "controlar_sonido", {"accion": "pausar_video"}),
    (r"(?:reanuda|continua|sigue|dale play a|quitale la pausa a|quita la pausa de)l?(?: con)?(?: el)? video", "controlar_sonido", {"accion": "seguir_video"}),
    (r"(?:pausa|pausar|deten|para|quita)(?: la)?(?: (?:musica|cancion))?|pausala", "controlar_sonido", {"accion": "pausar"}),
    (r"(?:reanuda|continua|sigue con|dale play a|play)(?: la)?(?: (?:musica|cancion))?|play", "controlar_sonido", {"accion": "reanudar"}),
    (r"(?:pon |pasa a |pasa )?(?:la )?(?:siguiente|proxima)(?: cancion)?|(?:cambia|salta|pasa)(?: de| la| esta)? cancion|"
     r"(?:pon )?otra cancion", "controlar_sonido", {"accion": "siguiente"}),
    (r"(?:(?:dime |sabes )?(?:que|cual|como se llama)(?: es)? (?:la |esta |esa )?(?:cancion|musica|tema)(?: (?:es|es la que suena|suena|que suena|esta sonando|es esta|es esa|esta))?|"
     r"(?:dime )?que (?:esta sonando|suena)(?: ahora)?|(?:reconoce|identifica|escucha) (?:esta|esa|la) cancion)", "reconocer_cancion", {}),
    (r"(?:pon |vuelve a )?la (?:cancion )?anterior|cancion anterior", "controlar_sonido", {"accion": "anterior"}),
    (r"(?:repite|pon en bucle|deja en bucle|pon a repetir) (?:esta|la|esa)(?: cancion)?|ponla en bucle", "cola_de_musica", {"accion": "repetir_cancion", "cuales": []}),
    (r"(?:muestra|muestrame|ensename|pon|ponme|abre)(?: aqui)? la letra(?: de (?:esta|la|esa)(?: cancion)?)?", "cola_de_musica", {"accion": "letra", "cuales": []}),
    (r"(?:pon|ponme)(?: algo de| un poco de)? musica(?: para mi)?|"
     r"(?:pon|ponme) (?:mi (?:mezcla|mix|musica|supermezcla|supermix)|algo que me guste|lo que me gusta|lo mio)",
     "poner_musica", {"busqueda": "", "tipo": "mi_mezcla"}),
    (r"(?:pon|ponme) (?:mis (?:me gusta|likes|favoritas|canciones favoritas)|las (?:canciones )?que me gustan)", "poner_musica",
     {"busqueda": "", "tipo": "mis_me_gusta"}),
    (r"minimiza todo|minimiza todas las ventanas|(?:muestra|muestrame|ve al|ensena)(?: el)? escritorio",
     "controlar_ventana", {"accion": "mostrar_escritorio", "nombre": ""}),
    (r"(?:minimiza|minimizar)(?: (?:esto|esta ventana|la ventana))?", "controlar_ventana", {"accion": "minimizar", "nombre": ""}),
    (r"(?:maximiza|maximizar)(?: (?:esto|esta ventana|la ventana))?", "controlar_ventana", {"accion": "maximizar", "nombre": ""}),
    (r"(?:ponte a )?baila(?:r|me)?(?: (?:un poco|algo|conmigo|para mi))?", "arreglarse", {"accion": "bailar"}),
    (r"(?:deja de|para de|no) bail(?:ar|es)(?: mas)?|quedate quieta", "arreglarse", {"accion": "no_bailar"}),
    (r"quitate (?:el|ese) (?:gorr(?:o|ito)|sombrero)", "arreglarse", {"accion": "quitarse_gorro"}),
    (r"(?:vuelve a ponerte|ponte) (?:el|tu) (?:gorr(?:o|ito)|sombrero)", "arreglarse", {"accion": "ponerse_gorro"}),
    (r"(?:vuelve a ponerte|ponte) (?:l[oa]s |un[oa]s |tus )?(?:gafas|lentes|anteojos)", "arreglarse", {"accion": "ponerse_gafas"}),
    (r"(?:vuelve a ponerte|ponte) (?:las |unas |tus )?vendas(?: en las manos)?", "arreglarse", {"accion": "ponerse_vendas"}),
    (r"quitate (?:l[oa]s |es[oa]s |tus )?(?:gafas|lentes|anteojos|vendas)|(?:guarda|suelta|cierra) (?:ese|tu) libro", "arreglarse", {"accion": "quitarse_accesorio"}),
    (r"(?:aprende(?:te)?|conoce|reconoce|memoriza) mi voz|(?:te )?(?:voy a |quiero )?ensenar(?:te)? mi voz", "reconocer_voz", {"accion": "aprender"}),
    (r"(?:aprende(?:te)?|conoce) (?:a )?como (?:hablo|pronuncio)(?: yo)?|(?:te )?(?:voy a |quiero )?ensenar(?:te)? como (?:hablo|pronuncio)|aprende mi (?:pronunciacion|acento)",
     "reconocer_voz", {"accion": "como_pronuncio"}),
    (r"(?:abre |pon |activa )?(?:el )?modo lectura|(?:te (?:voy a|quiero) leer|(?:quiero|voy a) leerte)(?: (?:un|el|mi) (?:libro|capitulo|cuento|historia|novela)| algo)?(?: en voz alta)?"
     r"|(?:sigo|sigamos|quiero seguir|voy a seguir) leyendote", "lectura", {"accion": "en_voz_alta", "libro": "", "autor": "", "donde": "", "texto": ""}),
    (r"(?:hazme caso|escuchame|respondeme|oyeme)(?: solo)? (?:solo )?a mi", "reconocer_voz", {"accion": "solo_a_mi"}),
    (r"(?:hazle caso|escucha|respondele|oye) a (?:todos|todo el mundo|cualquiera)", "reconocer_voz", {"accion": "a_todos"}),
    (rf"{_CLIC}cli(?:c|ck|k)(?: aqui)?", "usar_raton", _MOUSE),
    (rf"{_CLIC}doble cli(?:c|ck|k)(?: aqui)?", "usar_raton", {**_MOUSE, "accion": "doble_clic"}),
    (rf"{_CLIC}cli(?:c|ck|k) derecho(?: aqui)?", "usar_raton", {**_MOUSE, "accion": "clic_derecho"}),
    (r"baja(?:le)?(?: mas| un poco)?(?: en| a)? la pagina|(?:desplazate|scroll)(?: (?:hacia |para )?abajo)?", "usar_raton",
     {**_MOUSE, "accion": "rueda_abajo"}),
    (r"sube(?:le)?(?: mas| un poco)?(?: en| a)? la pagina|(?:desplazate|scroll) (?:hacia |para )?arriba", "usar_raton",
     {**_MOUSE, "accion": "rueda_arriba"}),
    (r"cierra (?:la|esta) pestana", "atajo_teclado", {"atajo": "pestaña_cerrar"}),
    (r"(?:abre |pon )?(?:una )?(?:nueva pestana|pestana nueva)", "atajo_teclado", {"atajo": "pestaña_nueva"}),
    (r"(?:pasa a |ve a )?(?:la )?(?:(?:siguiente|proxima) pestana|pestana siguiente)", "atajo_teclado", {"atajo": "pestaña_siguiente"}),
    (r"(?:vuelve a |ve a |pasa a )?(?:la )?(?:pestana anterior|anterior pestana)", "atajo_teclado", {"atajo": "pestaña_anterior"}),
    (r"(?:recupera|reabre|vuelve a abrir) la (?:ultima )?pestana(?: que cerre)?", "atajo_teclado", {"atajo": "pestaña_recuperar"}),
    (r"(?:recarga|actualiza|refresca) (?:la|esta) pagina", "atajo_teclado", {"atajo": "recargar"}),
    (r"(?:vuelve |ve )(?:atras|a la pagina anterior)", "atajo_teclado", {"atajo": "atras"}),
    (r"(?:quitate|correte|muevete|apartate)(?: (?:de(?: ahi)?|del medio|de en medio|un poco|al otro lado))?", "arreglarse", {"accion": "ir_al_otro_lado"}),
    (r"(?:quitate|correte|muevete|vete|ve|ponte)(?: un poco)? (?:a|para|hacia) la izquierda", "arreglarse", {"accion": "ir_a_la_izquierda"}),
    (r"(?:quitate|correte|muevete|vete|ve|ponte)(?: un poco)? (?:a|para|hacia) la derecha", "arreglarse", {"accion": "ir_a_la_derecha"}),
    (r"(?:escondete|ocultate)(?: un (?:rato|momento))?", "arreglarse", {"accion": "esconderse"}),
    (r"(?:aparece|vuelve a aparecer|muestrate|deja de esconderte)", "arreglarse", {"accion": "aparecer"}),
    (r"deshaz(?:lo| (?:eso|esto|lo ultimo|lo que hiciste))?|deshacer|(?:vuelve a )?(?:dejalo|dejarlo|ponlo) (?:todo )?como estaba(?: antes)?", "deshacer", {}),
    (r"(?:vuelve|volvamos) (?:a lo normal|al modo normal)", "activar_modo", {"nombre": "normal", "minutos": 0}),
    (r"(?:termina|acaba|para|deten|finaliza)(?: de grabar)? (?:la |esta )?(?:clase|grabacion)|(?:deja|para|termina) de grabar|(?:ya )?(?:termino|acabo) la clase",
     "grabar_clase", {"accion": "terminar", "tema": "", "fuente": "automatica"}),
    (r"pausa la (?:clase|grabacion)", "grabar_clase", {"accion": "pausar", "tema": "", "fuente": "automatica"}),
    (r"sigue grabando(?: la clase)?|(?:sigue|continua|reanuda)(?: con)? la (?:clase|grabacion)", "grabar_clase",
     {"accion": "seguir", "tema": "", "fuente": "automatica"}),
    (r"bloquea(?: (?:el|la))? (?:pc|computador|computadora|pantalla|equipo)", "energia", {"accion": "bloquear", "minutos": 0}),
]
_SITIOS = {"youtube": "https://www.youtube.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
           "netflix": "https://www.netflix.com", "whatsapp web": "https://web.whatsapp.com",
           "youtube music": "https://music.youtube.com"}
# Dos órdenes en una frase, o algo que depende de la conversación.
_COMPUESTA = re.compile(r"\b(?:y|luego|despues|cuando|si|para que|mientras|pero)\b (?:\w+ )?(?:pon|abre|cierra|sube|baja|dime|"
                        r"busca|manda|escribe|minimiza|apaga|que|se|me|lo|la)\b")
_VAGA = re.compile(r"\b(?:esa|ese|eso|esta|este|esto|misma?|mismo|algo|alguna?|cualquiera|ayer|antes|tu|recomiend\w*|gust\w*|"
                   r"relajante|triste|alegre|animada|quieras)\b")
# Para esto hay que mirar la pantalla.
_SENALA = re.compile(r"\b(?:primer[oa]?|segund[oa]|tercer[oa]?|ultim[oa]|siguiente|boton|icono|imagen|foto|video|abajo|arriba|izquierda|"
                     r"derecha|esquina|medio|centro|roj[oa]|azul|verde|amarill[oa]|negr[oa]|blanc[oa]|grande|pequen[oa]|donde)\b")
_NO_MUSICA = re.compile(r"^(?:el |la |los |las |un |una |mi )?(?:caso clinico|trivia|adivinanza|juego|volumen|brillo|alarma|temporizador|cronometro|recordatorio|video|"
                        r"videos|pelicula|serie|pantalla|ventana|modo|nota|evento|timer|despertador|fondo|microfono|wifi|bluetooth|"
                        r"radio|podcast|mapa|playlist|lista|album|disco|musica|cancion|play|pausa)\b|^a \w+[aei]r\b")
_NO_APP = re.compile(r"\b(?:archivo|carpeta|documento|correo|mensaje|pdf|foto|imagen|enlace|link|pagina|pestana|sesion|chat|"
                     r"descargas|documentos|imagenes|todo|todas|ultimo|ultima|ventana)\b")


def _duracion(texto: str) -> int | None:
    """En minutos: «una hora», «hora y media», «45 minutos»."""
    if m := re.fullmatch(r"(?:(\w+) )?(horas?|minutos?)( y media)?", texto):
        cuantas = {"": 1, "una": 1, "un": 1, "media": 0.5, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5}.get(m[1] or "", _NUMEROS.get(m[1]))
        cuantas = int(m[1]) if (m[1] or "").isdigit() else cuantas
        return None if cuantas is None else round((cuantas + 0.5 * bool(m[3])) * (60 if m[2].startswith("h") else 1))
    return None


def buscar(texto: str) -> tuple[str, dict] | None:
    """(herramienta, argumentos), «hora» o «fecha» para contestar, o None."""
    t = re.sub(r"[^\w\s]", " ", normalizar(texto))
    t = re.sub(r"\s+", " ", t).strip()
    while (corto := _CORTESIA.sub("", t).strip()) != t:
        t = corto
    if not t or len(t) > 80:
        return None
    if re.fullmatch(r"(?:dime )?(?:que hora es|la hora|que horas son)", t):
        return "hora", {}
    if re.fullmatch(r"(?:dime )?(?:que (?:dia|fecha) es(?: hoy)?|la fecha)", t):
        return "fecha", {}
    if m := re.fullmatch(r"(?:(?:pon|sube|baja|deja)(?:le)? )?(?:el )?volumen (?:al? |en )?(\w+)(?: por ciento)?", t):
        numero = int(m[1]) if m[1].isdigit() else _NUMEROS.get(m[1])
        return ("ajustar_volumen", {"porcentaje": numero}) if numero is not None and numero <= 100 else None
    if re.fullmatch(r"muestra(?:me)?lo(?: ya)?|muestrame(?: eso| lo que abriste)?|(?:traelo|ponlo|pasalo)(?: al frente| adelante| en pantalla)?|dejame verlo|quiero verlo", t):
        return ("controlar_ventana", {"accion": "mostrar_lo_abierto", "nombre": ""}) if aparte.hay() else None
    if (m := re.fullmatch(r"abre(?:me)?l[oa](?: ya)?|(?:abre|abreme|muestrame) (?:(?:lo|la|el|eso|ese) que (?:se )?(?:baj|descarg)\w+|la descarga|lo descargado)", t)) \
            and (bajo := en_mano.lo_bajado(90 if len(t) < 13 else en_mano.DURA)):
        return "abrir_archivo", {"ruta": str(bajo), "mostrar": True}
    if queja := fallos.es_queja(t):
        return "anotar_fallo", {"accion": queja, "que": ""}
    if m := re.fullmatch(r"(?:guarda|guardame|deja guardado) (?:todo )?(?:lo que (?:tengo abierto|estoy haciendo|tengo)|donde (?:voy|quede|quedamos)|mis ventanas) (?:como|con el nombre(?: de)?) (.{2,40})", t):
        return "mesa", {"accion": "guardar", "nombre": m[1]}
    if (m := re.fullmatch(r"(?:abre|abreme|retoma|retomemos|sigamos con|volvamos a|vuelve a abrir|ponme) (?:lo|el trabajo) (?:que tenia )?(?:de|del|para)(?: la| el| mi)? (.{2,40})", t)) and mesas.cual(m[1]):
        return "mesa", {"accion": "abrir", "nombre": m[1]}
    if re.fullmatch(r"(?:como|en que) va (?:el|ese|mi) encargo|(?:ya )?(?:terminaste|acabaste) (?:el|ese|mi) encargo", t):
        return "encargo", {"accion": "ver", "que": ""}
    if re.fullmatch(r"(?:cancela|deja|para|olvida) (?:el|ese|mi) encargo", t):
        return "encargo", {"accion": "cancelar", "que": ""}
    for patron, herramienta, argumentos in _FIJAS:
        if re.fullmatch(patron, t):
            return herramienta, dict(argumentos)
    if hecho := conectores.frase(t) or trucos.frase(t, texto):  # las de los programas conectados, y lo que aprendió a hacer
        return hecho
    if m := re.fullmatch(r"(?:quita|quitale|apaga|termina|desactiva|sal|salte|salgamos)(?: del?| el)? modo(?: (?:de )?(\w+(?: \w+)?))?", t):
        return ("activar_modo", {"nombre": "normal", "minutos": 0}) if not m[1] or modos.cual(m[1]) else None
    if m := re.fullmatch(r"(?:(?:pon|ponme|ponte|activa|activame|entra|inicia|empieza|pasa|quiero|vamos)(?: (?:en|a|al|el|con))? )?(?:el )?modo (?:de )?(\w+(?: \w+)??)"
                         r"(?: (?:por|durante) (?:los proximos |unas? )?(.+))?", t):
        minutos = _duracion(m[2]) if m[2] else 0
        if minutos is not None and (modos.es_normal(m[1]) or modos.cual(m[1])):
            return "activar_modo", {"nombre": m[1], "minutos": minutos}
        return None
    if m := re.fullmatch(r"(?:mueve|lleva|pon|pasa)(?:me)? el (?:mouse|maus|raton|cursor)(?: un poco)?(?: mas)? (?:al?|hacia|para)(?: la| el)? "
                         r"(izquierda|derecha|arriba|abajo|centro)(?: de la pantalla)?", t):
        return "usar_raton", {**_MOUSE, "accion": "mover", "donde": m[1]}
    if _COMPUESTA.search(t):
        return None
    if m := re.fullmatch(r"(?:haz|has|da|dale)(?: un)? cli(?:c|ck|k) (?:en|a|sobre) (?:(?:el|la|los|las) )?(?:(?:boton|enlace|link) )?(?:de(?:l)? )?(.+)", t):
        que = m[1]
        return ("usar_raton", {**_MOUSE, "donde": que}) if len(que.split()) <= 4 and not _VAGA.search(que) and not _SENALA.search(que) else None
    if m := re.fullmatch(r"(?:pon|ponme|reproduce|reproduceme|toca|ponte(?= (?:algo de|musica|canciones|una cancion|la cancion)\b))(?: (?:la cancion|una cancion|musica|canciones)(?: de| del)?)? (.+)", t):
        que = m[1]
        return None if _NO_MUSICA.match(que) or _VAGA.search(que) or len(que) < 3 else ("poner_musica", {"busqueda": que})
    if (m := re.fullmatch(r"(?:muestrame|ensename) (?:(?:el|la) )?(.+)", t)) and m[1] in _SITIOS:
        return "abrir_web", {"url": _SITIOS[m[1]], "mostrar": True}
    if m := re.fullmatch(r"(?:abre|abreme|abrir|inicia) (?:(?:el|la|los|las) )?(.+)", t):
        que = m[1]
        if que in _SITIOS:
            return "abrir_web", {"url": _SITIOS[que], "mostrar": False}
        if len(que.split()) <= 3 and not _NO_APP.search(que) and not _VAGA.search(que):
            return "abrir_aplicacion", {"nombre": que}
    if m := re.fullmatch(r"(cierra|minimiza|maximiza) (?:(?:el|la) )?(.+)", t):
        que = m[2]
        if len(que.split()) <= 2 and not _NO_APP.search(que) and not _VAGA.search(que):
            return "controlar_ventana", {"accion": {"cierra": "cerrar", "minimiza": "minimizar", "maximiza": "maximizar"}[m[1]],
                                         "nombre": que}
    return None


# Después de estas no sigue nada: «pausa», «siguiente canción», «¿qué hora es?». «Pon música…» sí puede seguir: «de Feid».
_COMPLETAS = {"hora", "fecha", "deshacer", "atajo_teclado", "reconocer_cancion"}


def completa(texto: str) -> bool:
    """Si es una orden simple que ya quedó dicha entera."""
    orden = buscar(texto)
    return bool(orden) and (orden[0] in _COMPLETAS or orden[0] == "controlar_sonido" and "volumen" not in orden[1]["accion"])


_PENSAR = re.compile(r"\b(?:por ?que|como (?:puedo|hago|funciona)|explica\w*|analiza\w*|compara\w*|resum\w*|redact\w*|corrig\w*|"
                     r"corrije|piensa|opinas?|ayuda\w*|idea\w*|plan\w*|estudi\w*|error|codigo|programa|ensayo|investiga\w*|"
                     r"jug(?:uemos|amos|ar)|trivia|adivinanzas?|caso clinico|calcula\w*|traduc\w*|organiza\w*|diferencia|conviene|recomiend\w*|modifica\w*|cambia\w*|edita\w*|cli(?:c|ck|k)|mouse|raton|cursor|arrastra\w*|"
                     r"histori\w*|personajes?|capitulos?|escenas?|parrafos?|dialogos?|novela|libro|"
                     r"vgc|champions|pokemon|showdown|protect|combate|dosis|tratamiento|diagnostic\w*|sintomas?|medicamentos?)\b")


_ORDEN = re.compile(r"(?:(?:por favor|oye|bueno|ahora|listo|ya|eh|y|entonces|lena) )*(?:me |te |se )?(?:paus\w+|para\w{0,2}|deten\w*|quita\w{0,4}|sigue|continua|reanuda\w*|"
                    r"siguiente|anterior|salta\w*|pasa\w{0,4}|sub[ei]\w{0,5}|baj[ae]\w{0,4}|silencia\w*|abre\w{0,4}|cierra\w{0,4}|minimiza\w*|maximiza\w*|muestra\w{0,4}|esconde\w*|apaga\w{0,4}|prende\w{0,4}|"
                    r"enciende\w*|bloquea|callate|que (?:hora|dia|cancion|suena))\b")
_TAREA = re.compile(r"\b(?:playlist\w*|listas?|puedes|podrias?|quiero|quisiera|necesito|hag\w+|haz\w*|crea\w*|crees|arma\w*|busca\w*|encuentra\w*|manda\w*|envia\w*|avis\w+|recuerd\w+|lo (?:de|que)|es[eao]s?|"
                    r"no|pero|dij[eo]|pedi|dices|otra vez|mal|falt\w+|despues|luego|archivos?|correos?|documentos?|que|cual\w*|cuant\w+|cuando|donde|quien\w*|como|sabes|tienes|eres|crees)\b")


def hay_que_pensar(texto: str) -> bool:
    """Si por el tema necesita el modelo grande, aunque suene a orden corta."""
    return len(texto) > 180 or _PENSAR.search(normalizar(texto)) is not None


def sencillo(texto: str) -> bool:
    """Una orden de un paso que no sea poner música: si una canción llegó hasta Claude es porque no se entendió bien cuál. Para eso el modelo pequeño contesta antes y gasta menos; con lo demás se enreda."""
    t = " ".join(re.findall(r"\w+", normalizar(texto)))
    atajo, orden = buscar(texto), _ORDEN.match(t)
    return not hay_que_pensar(texto) and len(t.split()) <= 12 and (atajo is not None and atajo[0] != "poner_musica" or orden is not None and not re.search(r"\b(?:playlist|listas?|y (?:luego|despues)|lo (?:de|que)|me refiero|digo|no)\b", t))


def de_pasada(texto: str) -> bool:
    """Un comentario o un saludo cortos, que no piden ni preguntan nada."""
    t = " ".join(re.findall(r"\w+", normalizar(texto)))
    return not hay_que_pensar(texto) and len(t.split()) <= 12 and "?" not in texto and _TAREA.search(t) is None
