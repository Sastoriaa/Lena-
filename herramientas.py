"""Lo que el asistente puede hacer en el PC, y qué necesita tu permiso.

`evaluar` decide antes de cada acción: devuelve None si puede hacerse sola, o
el texto que verás en pantalla para aprobarla. `ejecutar` la lleva a cabo.
"""

import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import urlsplit

import psutil

import comun  # noqa: F401  (primero: elige la carpeta de este sistema)
import aparte
import apuntes
import avisos
import dia
import canciones
import cuidado
import catalogo
import clases
import club
import cola
import conectores
import cuaderno
import dinero
import documentos
import en_archivo
import en_mano
import escritorio
import fallos
import gustos
import memoria
import medicina
import mensajes
import mesas
import oidas
import modos
import juegos
import pronuncia
import ram
import raton
import reglas
import sistema
import sonando
import trabajos
import trucos
import ventanas
import vgc
import vocabulario
import vuelta
from agenda import horario, tareas
from apuntes import consultar_apuntes, quitar_apunte
from avisos import (anotar_pendiente, pausar_avisos, poner_recordatorio, quitar_pendiente, quitar_recordatorio,
                    ver_recordatorios)
from conectores import programas, usar_programa
from comun import (CASA, DATOS, LINUX, Imagen, Rechazada, detener_procesos, frente, normalizar, procesos, programa,  # noqa: F401
                   traer_al_frente)
from charlas import olvidar_charlas, recordar_charlas
from clima import clima
from cola import cola_de_musica
from conexiones import menciono, ordeno, ordeno_enviar
import quiso
from dia import cierre_del_dia, resumen_del_dia
from dinero import gastos
from fallos import anotar_fallo
from escritorio import (CONFIGURACION, MOSTRAR, abrir_configuracion, ajustar_volumen, controlar_ventana, copiar_texto,
                        energia, escribir_texto, leer_portapapeles, ventanas_abiertas, ver_pantalla)
from memoria import lo_dijo, recordar
from mensajes import CUENTALO, buscar_contacto, es_el_mismo, guardar_contacto, ver_contactos
from en_zen import navegador
from ram import memoria_ram
from raton import atajo_teclado, leer_seleccion, usar_raton
from juegos import jugar
from nuclear import pista
from reproductor import MUSICA
from repaso import anotar_repaso, que_repasar
from cuidado import EJECUTABLES
from sistema import ZEN, abrir, multimedia as _multimedia
from tocadiscos import TOCADISCOS
from trucos import truco

BASE = Path(__file__).resolve().parent
# Librerías, modelos y ajustes: fuera de OneDrive y en una ruta corta, que Windows exige para cargarlas.
RESPALDOS = DATOS / "respaldos"

# Abrir uno de estos solo muestra su contenido; cualquier otro podría ejecutar código.
DOCUMENTOS = {
    ".txt", ".md", ".csv", ".pdf", ".docx", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg",
    ".gif", ".webp", ".bmp", ".mp3", ".wav", ".flac", ".m4a", ".mp4", ".mkv", ".mov", ".avi",
}

CARPETAS = sistema.carpetas()
IMAGENES = CARPETAS.get("Imágenes", CASA) / "Capturas de Lena"


def ruta_permitida(ruta: str) -> Path:
    """Resuelve una ruta y exige que esté en la carpeta personal, fuera de zonas privadas."""
    p = Path(os.path.expandvars(ruta.strip().strip('"'))).expanduser()
    partes = p.parts
    if not p.is_absolute() and partes:
        for nombre, carpeta in CARPETAS.items():
            if normalizar(partes[0]) == normalizar(nombre):
                p = carpeta.joinpath(*partes[1:])
                break
    p = (p if p.is_absolute() else CASA / p).resolve()
    if not p.is_relative_to(CASA):
        raise Rechazada("Solo tengo acceso a la carpeta personal del usuario.")
    if _es_privada(p):
        raise Rechazada("Esa ruta es privada (datos de programas, claves o archivos ocultos).")
    return p


def _es_privada(p: Path) -> bool:
    if p.is_relative_to(BASE):
        return True
    return any(x.startswith(".") or x.lower() == "appdata" for x in p.relative_to(CASA).parts)


def _existente(ruta: str) -> Path:
    p = ruta_permitida(ruta)
    if not p.exists():
        raise Rechazada(f"No existe: {p}")
    return p


# ---------- Acciones ----------

def estado_pc() -> str:
    disco = shutil.disk_usage(CASA)
    memoria = psutil.virtual_memory()
    bateria = psutil.sensors_battery()
    datos = {
        "fecha_y_hora": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "procesador_en_uso": f"{psutil.cpu_percent(interval=0.3):.0f}%",
        "memoria_en_uso": f"{memoria.percent:.0f}% de {memoria.total / 2**30:.0f} GB",
        "disco_libre": f"{disco.free / 2**30:.0f} GB de {disco.total / 2**30:.0f} GB",
        "bateria": f"{bateria.percent:.0f}%" if bateria else "no tiene",
    }
    return json.dumps(datos, ensure_ascii=False)


def _sin_tildes(nombre: str) -> str:
    return nombre.lower() if nombre.isascii() else normalizar(nombre)  # son cientos de miles: lo normal no pasa por lo lento


def buscar_archivos(nombre: str, carpeta: str, tipo: str = "cualquiera") -> str:
    raiz = _existente(carpeta or str(CASA))
    palabras = normalizar(nombre).split()
    if not palabras and raiz == CASA:
        raise Rechazada("Falta el nombre, o la carpeta donde ver lo más reciente.")
    solo_aqui = not palabras and tipo == "cualquiera"  # lo último de esa carpeta, no de todo lo que hay debajo
    limite = time.monotonic() + 45
    hallados, por_carpeta, completa, pila = [], [], True, [(str(raiz), _sin_tildes(raiz.name))]
    while pila:
        if time.monotonic() > limite:
            completa = False
            break
        actual, donde = pila.pop()
        try:
            elementos = list(os.scandir(actual))
        except OSError:
            continue
        for e in elementos:
            simple = _sin_tildes(e.name)
            if simple.startswith(".") or simple in ("appdata", "node_modules", "__pycache__"):
                continue
            try:
                es_carpeta = e.is_dir(follow_symlinks=False) and not e.is_junction()
            except OSError:
                continue
            if es_carpeta:
                if e.path == str(BASE):
                    continue
                if not solo_aqui:
                    pila.append((e.path, f"{donde} {simple}"))
            if tipo == "carpeta" and not es_carpeta or tipo not in ("cualquiera", "carpeta") and (es_carpeta or tipo != trabajos.tipo_de(Path(e.name))):
                continue
            if all(w in simple for w in palabras):
                hallados.append(e)
            elif not es_carpeta and any(w in simple for w in palabras) and all(w in simple or w in donde for w in palabras):
                por_carpeta.append(e)  # «guía de pediatría»: guia.pdf, dentro de Pediatría

    def fechas(cuales: list) -> list[tuple[float, Path]]:
        listos = []
        for e in cuales:
            with contextlib.suppress(OSError):
                listos.append((e.stat(follow_symlinks=False).st_mtime, Path(e.path)))
        return sorted(listos, reverse=True)
    total = hallados or por_carpeta
    return json.dumps({"resultados": trabajos.lista(fechas(total)[:30]), "total": len(total),
                       "busqueda_completa": completa}, ensure_ascii=False)


def listar_carpeta(ruta: str) -> str:
    p = _existente(ruta)
    if not p.is_dir():
        raise Rechazada("Eso no es una carpeta.")
    elementos = sorted((x for x in p.iterdir() if not _es_privada(x)),
                       key=lambda x: (x.is_file(), x.name.lower()))
    lineas = [x.name + (os.sep if x.is_dir() else "") for x in elementos[:200]]
    if len(elementos) > 200:
        lineas.append(f"... y {len(elementos) - 200} más")
    return f"{p}\n" + "\n".join(lineas)


def leer_archivo(ruta: str) -> str | Imagen:
    p = _existente(ruta)
    if not p.is_file():
        raise Rechazada("Eso no es un archivo.")
    datos = b""
    texto = documentos.leer(p)
    if isinstance(texto, Imagen):
        return texto
    if texto is None:
        with p.open("rb") as f:
            datos = f.read(160_001)
        if b"\0" in datos:
            raise Rechazada("No sé leer ese tipo de archivo.")
        texto = datos[:160_000].decode("utf-8", "replace")
    recorte = len(datos) > 160_000 or len(texto) > 40_000
    return texto[:40_000] + ("\n[Archivo recortado: solo se leyó el principio]" if recorte else "")


_apps: dict[str, str] | None = None
_apps_de = 0.0


def conocer_apps() -> None:
    """Tarda un par de segundos: al abrirse Lena se hace aparte, para que la primera orden no espere."""
    global _apps, _apps_de
    _apps, _apps_de = sistema.aplicaciones(), time.monotonic()


def abrir_aplicacion(nombre: str) -> str:
    if _apps is None:
        conocer_apps()
    buscado = normalizar(nombre)

    def parecido(app: str) -> float:
        n = normalizar(app)
        if n == buscado:
            return 2
        if re.search(rf"\b{re.escape(buscado)}\b", n):
            return 1 + len(buscado) / len(n)
        return SequenceMatcher(None, buscado, n).ratio()

    mejor = max(_apps, key=parecido, default=None)
    if buscado and (not mejor or parecido(mejor) < 0.9) and time.monotonic() - _apps_de > 30:  # puede que la acabe de instalar
        conocer_apps()
        mejor = max(_apps, key=parecido, default=None)
    if not buscado or not mejor or parecido(mejor) < 0.75:
        raise Rechazada(f"No encontré una aplicación llamada «{nombre}».")
    if mejor in ("Nuclear", "Pear", "YouTube Music") and mejor.replace("YouTube Music", "Pear") == MUSICA.nombre and MUSICA.sirve():  # puede estar abierto donde no se ve, y dos a la vez no caben
        MUSICA.mostrar()
        return f"Abrí {MUSICA.nombre}."
    sistema.abrir_app(_apps[mejor])
    return f"Abrí {mejor}."


def _en_zen(url: str) -> None:
    if ZEN:
        subprocess.Popen([*ZEN, url], start_new_session=LINUX)
    else:
        abrir(url)


def abrir_web(url: str, mostrar: bool = False) -> str:
    url = _url(url)
    return aparte.abrir(lambda: _en_zen(url), "la página", mostrar)


def _url(url: str) -> str:
    url = url if "://" in url else "https://" + url
    partes = urlsplit(url)
    if partes.scheme not in ("http", "https") or not partes.hostname:
        raise Rechazada("Solo puedo abrir direcciones web http o https.")
    return url


def agregar_apunte(ruta: str) -> str:
    return apuntes.agregar(_existente(ruta))


def abrir_apunte(documento: str, pagina: int, mostrar: bool = False) -> str:
    p = apuntes.cual(documento)
    es_pdf = ZEN and p.suffix.lower() == ".pdf"
    return aparte.abrir(lambda: _en_zen(f"{p.as_uri()}#page={max(1, pagina)}") if es_pdf else abrir(p), f"{p.name} en la página {pagina}", mostrar)


def abrir_archivo(ruta: str, con: str = "", mostrar: bool = False) -> str:
    p = _existente(ruta)
    programa = sistema.con_que(p, con) if p.is_file() and (con or p.suffix.lower() not in EJECUTABLES) else ""
    return aparte.abrir(lambda: abrir(p, programa), f"{p.name} con {programa}" if programa else p.name, mostrar)


def escribir_archivo(ruta: str, contenido: str) -> str:
    p = ruta_permitida(ruta)
    if p.is_dir():
        raise Rechazada("Eso es una carpeta, no un archivo.")
    if p.suffix.lower() in DOCUMENTOS - NOTAS:
        raise Rechazada("Solo escribo texto; ese formato quedaría dañado.")
    p.parent.mkdir(parents=True, exist_ok=True)
    habia = p.exists()
    if habia:
        _respaldar(p)
    p.write_text(contenido, encoding="utf-8")
    vuelta.anotar(f"guardar {p.name}", _version_anterior(p) if habia else vuelta.creado(p))
    return f"Guardé {p}" + (". La versión anterior se puede recuperar con recuperar_version." if habia else "")


def _clave(p: Path) -> str:
    ruta = str(p) if LINUX else str(p).lower()  # para Linux, «A.txt» y «a.txt» son dos archivos
    return hashlib.sha256(ruta.encode()).hexdigest()[:16]


def _copias(p: Path) -> list[Path]:
    clave = _clave(p)
    return sorted(RESPALDOS.glob(f"{clave} *"))


def _respaldar(p: Path) -> Path:
    RESPALDOS.mkdir(parents=True, exist_ok=True)
    clave = _clave(p)
    copia = RESPALDOS / f"{clave} {time.time_ns()} {p.name[-80:]}"
    shutil.copyfile(p, copia)
    for vieja in _copias(p)[:-20]:  # las últimas 20 versiones de cada archivo
        vieja.unlink()
    return copia


def _version_anterior(p: Path):
    def volver() -> str:
        recuperar_version(str(p))
        return f"{p.name} volvió a como estaba."
    return volver


def recuperar_version(ruta: str) -> str:
    """Vuelve a la última versión guardada; repetirlo deshace la recuperación."""
    p = ruta_permitida(ruta)
    copias = _copias(p)
    if not copias:
        raise Rechazada("No tengo una versión anterior de ese archivo.")
    ultima = copias[-1]
    datos = ultima.read_bytes()
    if p.exists():
        _respaldar(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(datos)
    ultima.unlink(missing_ok=True)
    vuelta.anotar(f"recuperar la versión anterior de {p.name}", _version_anterior(p))
    return f"{p} volvió a su versión anterior."


conectores.respaldar, conectores.anterior = _respaldar, _version_anterior
conectores.delicado = lambda boton, dicho: normalizar(boton).strip() in ("", "sin nombre") or raton.por_que_preguntar([boton], dicho)
conectores.de_fiar = lambda dato, dicho: _de_fiar(dato, dicho)
conectores.ordeno, conectores.nombro = ordeno, menciono
MUSICA.en_archivo = en_archivo.tiene


def mover_archivo(origen: str, destino: str) -> str:
    o, d = _existente(origen), ruta_permitida(destino)
    if d.is_dir():
        d = d / o.name
    if o == CASA or o in CARPETAS.values():
        raise Rechazada("No muevo las carpetas principales del usuario.")
    if d.exists():
        raise Rechazada(f"Ya existe {d}; no lo voy a reemplazar.")
    d.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(o, d)
    vuelta.anotar(f"mover {o.name}", vuelta.movido(o, d))
    return f"Moví {o} a {d}"


def varios(rutas: list[str], carpetas: bool = False) -> list[Path]:
    hallados = list(dict.fromkeys(_existente(r) for r in rutas))
    if not hallados:
        raise Rechazada("Falta decir qué archivos.")
    if not carpetas and (sueltas := [p.name for p in hallados if p.is_dir()]):
        raise Rechazada(f"{', '.join(sueltas)} es una carpeta: comprímela antes con comprimir.")
    if len(hallados) > 30 and not carpetas:
        raise Rechazada("Son más de 30: comprímelos antes con comprimir.")
    return hallados


def mover_varios(archivos: list[str], carpeta: str) -> str:
    destino, listos, fallos = ruta_permitida(carpeta), 0, []
    with vuelta.juntos(f"mover {len(archivos)} archivos"):
        for ruta in archivos:
            try:
                mover_archivo(ruta, str(destino / Path(ruta).name))
                listos += 1
            except (Rechazada, OSError) as e:
                fallos.append(f"{Path(ruta).name}: {e}")
    return f"Moví {listos} a {destino}." + (" No pude con " + "; ".join(fallos) if fallos else "")


def comprimir(archivos: list[str], destino: str) -> str:
    origenes = varios(archivos, carpetas=True)
    primero = origenes[0]
    d = ruta_permitida(destino) if destino else primero.parent / (primero.stem if len(origenes) == 1 else "Archivos")
    if d.is_dir() and destino:
        d = d / (primero.stem if len(origenes) == 1 else "Archivos")
    d.parent.mkdir(parents=True, exist_ok=True)
    hecho = trabajos.comprimir(origenes, d, _es_privada)
    vuelta.anotar(f"crear {hecho.name}", vuelta.creado(hecho))
    return f"Creé {hecho} ({trabajos.peso(hecho)})."


def descomprimir(archivo: str, carpeta: str) -> str:
    p = _existente(archivo)
    donde = ruta_permitida(carpeta) if carpeta else p.parent / p.stem
    habia = donde.exists()
    hecho = trabajos.descomprimir(p, donde)
    vuelta.anotar(f"descomprimir {p.name}", None if habia and hecho == donde else vuelta.creado(hecho))
    return f"Lo descomprimí en {hecho}."


def convertir_a_pdf(archivos: list[str], destino: str) -> str:
    origenes = varios(archivos)
    d = ruta_permitida(destino) if destino else None
    if d and d.is_dir():
        d = d / origenes[0].name
    hechos = trabajos.a_pdf(origenes, d)
    vuelta.anotar("pasarlo a PDF", vuelta.creado(*hechos))
    return "Creé " + ", ".join(map(str, hechos)) + "."


def archivos_seleccionados() -> str:
    ventana = escritorio.del_usuario()
    abiertas = [v for v, _, exe in ventanas.listar() if exe in sistema.EXPLORADOR and v != ventana]
    rutas, dados = [str(p) for p in trabajos.seleccionados([ventana, *abiertas[:3], 0])], [str(p) for p in en_mano.archivos()]
    if dados and rutas and dados != rutas:
        trabajos.escogio([Path(r) for r in dados + rutas])
        return f"Te soltó encima: {json.dumps(dados, ensure_ascii=False)}. Y tiene marcados: {json.dumps(rutas, ensure_ascii=False)}."
    if not (rutas or dados):
        raise Rechazada("No tiene ningún archivo marcado en su explorador de archivos.")
    return json.dumps(rutas or dados, ensure_ascii=False)


def guardar_captura(zona: str) -> str:
    foto = escritorio.guardar_captura(zona, IMAGENES)
    vuelta.anotar("guardar la captura", vuelta.creado(foto))
    return f"Guardé la captura en {foto}"


def enviar_whatsapp(contacto: str, texto: str, archivos: list[str]) -> str:
    hecho = mensajes.enviar_whatsapp(contacto, texto, varios(archivos) if archivos else [])
    if not es_el_mismo(contacto):
        vocabulario.aprender(contacto)
    return hecho


def pegar_archivos(archivos: list[str]) -> str:
    return raton.pegar_archivos(varios(archivos))


def copiar_archivo(origen: str, destino: str) -> str:
    o, d = _existente(origen), ruta_permitida(destino)
    if d.is_dir():
        d = d / o.name
    if d.exists():
        raise Rechazada(f"Ya existe {d}; no lo voy a reemplazar.")
    if o.is_dir():
        raise Rechazada("Solo copio archivos sueltos, no carpetas.")
    d.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(o, d)
    vuelta.anotar(f"copiar {o.name}", vuelta.creado(d))
    return f"Copié {o} a {d}"


def crear_carpeta(ruta: str) -> str:
    p = ruta_permitida(ruta)
    if p.exists():
        raise Rechazada(f"Ya existe {p}")
    p.mkdir(parents=True)
    vuelta.anotar(f"crear la carpeta {p.name}", vuelta.carpeta_creada(p))
    return f"Creé {p}"


def enviar_a_papelera(ruta: str) -> str:
    p = _existente(ruta)
    if p == CASA or p in CARPETAS.values():
        raise Rechazada("No borro las carpetas principales del usuario.")
    sistema.a_la_papelera(p)
    if p.exists():
        raise Rechazada("No se pudo enviar a la papelera.")
    vuelta.anotar(f"enviar {p.name} a la papelera", vuelta.borrado(p))
    return f"Envié {p.name} a la papelera."


def aprender_palabra(palabra: str, oiste: str = "") -> str:
    pronuncia.corregir(palabra, oiste)
    return "Aprendida." if vocabulario.aprender(palabra) or oiste else "Esa ya la sabías, o no se puede aprender."


def poner_musica(busqueda: str, tipo: str = "cancion") -> str:
    if tipo == "cancion":
        titulo, artista, id_ = canciones.buscar(busqueda, la_que_sea=True)[0]
        # La lista RDAMVM es la radio de la canción: al terminar sigue con parecidas. En su reproductor las agrega Lena.
        falta = _sonar([pista(id_, titulo, [artista])], f"https://music.youtube.com/watch?v={id_}&list=RDAMVM{id_}", f"«{titulo}»")
        gustos.OYENTE.pidio(titulo, artista)
        vocabulario.aprender(titulo, *gustos.artistas(artista))
        return f"Está sonando «{titulo}», de {artista}.{falta}"
    direccion, primera, que, temas = catalogo.lo_que_pide(busqueda, tipo)
    falta = _sonar(temas, direccion, "eso")
    return (f"Están sonando {que}." if tipo in ("artista", "mis_me_gusta") else f"Está sonando {que}." + (f" Empieza con «{primera}»." if primera else "")) + falta


def _sonar(temas: list[dict], url: str, que: str) -> str:
    """En su reproductor, y solo ahí si lo tiene: el tocadiscos sin cuenta pone anuncios, y serían dos reproductores a la vez. Devuelve qué falta, si algo falta."""
    gustos.OYENTE.pidio()
    if not MUSICA.sirve():
        _reproducir(url, que)
        return ""
    if not temas:
        raise Rechazada("Ahí no hay canciones que se puedan poner.")
    otra = None if MUSICA.suena() else threading.Thread(target=_multimedia, args=("pausar",))  # lo que esté sonando en el PC, mientras carga
    if otra:
        otra.start()
    try:
        if MUSICA.poner(temas):
            return ""
        if MUSICA.descansa():
            return " Pero todavía no suena: fallaron varias seguidas, casi siempre porque YouTube las está rechazando. La lista quedó puesta y se vuelve a probar sola, cada vez con más espera: díselo en una frase, y no la pongas otra vez."
        return " Todavía está cargando y suena sola en un momento: no la pongas otra vez ni busques otra forma."
    finally:
        if otra:
            otra.join()


def _reproducir(url: str, que: str) -> None:
    """Suena por detrás, en el tocadiscos."""
    MUSICA.mandar("pausar")
    MUSICA.ultimo = False
    if not TOCADISCOS.suena:  # si ya suena ahí, la página cambia sola; si no, puede sonar otra cosa en el PC
        _multimedia("pausar")
    desde, id_ = time.monotonic(), re.search(r"[?&]v=([\w-]+)", url)
    TOCADISCOS.poner(url)
    if not TOCADISCOS.esperar(id_[1] if id_ else "", desde):
        raise Rechazada(f"Puse {que} en YouTube Music, pero no empezó a sonar. Que lo intente otra vez en un momento.")


def explorar_musica(que: str, sobre: str) -> str:
    return catalogo.explorar(que, sobre)


def _que_suena() -> dict | None:
    if suena := MUSICA.leer():
        return suena
    c = sonando.Lector()
    try:
        return c.leer()
    finally:
        c.cerrar()


def mi_musica(que: str) -> str:
    if que == "sonando":
        suena = _que_suena()
        return json.dumps({k: suena[k] for k in ("titulo", "artista")}, ensure_ascii=False) if suena else "No suena nada con nombre."
    if que == "gustos":
        return gustos.detalle()
    if que == "olvidar_gustos":
        gustos.olvidar()
        return "Olvidaste la música que ha oído. Desde ahora empiezas de cero."
    if que == "archivos":
        return en_archivo.resumen(catalogo.con_pistas())
    return catalogo.biblioteca(que)


def al_grabar(accion: str, tema: str, fuente: str) -> str:  # y estos dos: la grabación y el resumen siguen después de contestar
    raise Rechazada("Aquí no se puede grabar.")


def al_resumir(grabacion: Path, tema: str) -> str:
    raise Rechazada("Aquí no se puede resumir.")


def grabar_clase(accion: str, tema: str, fuente: str) -> str:
    if accion == "empezar" and clases.con_pacientes(tema):
        raise Rechazada("Con pacientes no grabas, ni aunque te lo pidan. Dilo con amabilidad.")
    return al_grabar(accion, tema, fuente)


def resumir_clase(ruta: str, tema: str) -> str:
    p = ruta_permitida(ruta) if ruta.strip() else clases.ultima()
    if not p.is_file() or p.suffix.lower() not in clases.AUDIO | {".txt"}:
        raise Rechazada("Eso no es una grabación. Sirven los audios y videos comunes.")
    if clases.con_pacientes(tema):
        raise Rechazada("Grabaciones con pacientes no. Dilo con amabilidad.")
    return al_resumir(p, tema)


def al_encargar(accion: str, que: str) -> str:  # también es del servidor: sigue mientras ella atiende
    raise Rechazada("Aquí no se pueden hacer encargos.")


def encargo(accion: str, que: str) -> str:
    if accion == "empezar" and len(que.split()) < 3:
        raise Rechazada("Falta explicar bien qué hay que hacer.")
    return al_encargar(accion, que)


def al_mandar(rutas: list[Path], texto: str) -> str:  # y esto
    raise Rechazada("Aquí no se puede mandar nada al celular.")


def mandar_al_celular(archivos: list[str], texto: str) -> str:
    return al_mandar(varios(archivos), texto)


def regla(accion: str, evento: str, cual: str, tipo: str, que: str, siempre: bool, repetir: list[str]) -> str:
    return reglas.regla(accion, evento, cual, tipo, que, siempre, repetir)


def mesa(accion: str, nombre: str) -> str:
    dice = mesas.mesa(accion, nombre)
    return dice if accion == "abrir" and "Ya no existe" not in dice else dice + CUENTALO


def al_oir_cancion() -> dict | None:  # el servidor lo reemplaza: el micrófono es suyo
    raise Rechazada("No tengo micrófono.")


def reconocer_cancion() -> str:
    suena = _que_suena()
    if suena and suena["cuadrada"] and suena["artista"]:  # la tiene puesta: su reproductor ya sabe cuál es
        hallada = suena
    elif not (hallada := al_oir_cancion()):
        raise Rechazada("No reconocí esa canción. Si se oye bajito, acércala al micrófono y prueba otra vez.")
    disco = f", del disco «{hallada['album']}»" if hallada.get("album") else ""
    return f"Es «{hallada['titulo']}», de {hallada['artista']}{disco}{f' ({hallada['año']})' if hallada.get('año') else ''}." + CUENTALO


def guardar_musica(accion: str, canciones: list[str], lista: str) -> str:
    if not canciones and MUSICA.leer() and (p := MUSICA.estado()["cancion"]):
        return catalogo.guardar(accion, [], lista, exacta=p)
    if not canciones:
        suena = json.loads(s) if (s := mi_musica("sonando")).startswith("{") else {}
        if not suena.get("artista"):
            raise Rechazada("No sé qué canción suena. Que diga cuál.")
        canciones = [f"{suena['titulo']} {suena['artista']}"]
    return catalogo.guardar(accion, canciones, lista)


def mas_escuchado(accion: str, archivo: str, desde: str, hasta: str, cuantas: int, artista: str, lista: str, grupos: list[dict], cada: str) -> str:
    return oidas.mas_escuchado(accion, ruta_permitida(archivo) if archivo.strip() else None, desde.strip(), hasta.strip(), cuantas, artista, lista, grupos, cada)


def delegar(tareas: list[dict]) -> str:
    raise Rechazada("Aquí no hay ayudantes.")  # la charla los pone: ayudantes.py


VOLUMEN = ("silenciar", "bajar_volumen", "subir_volumen")
_AL_REVES = {"pausar": "reanudar", "reanudar": "pausar", "siguiente": "anterior", "anterior": "siguiente", "pausar_video": "seguir_video",
             "seguir_video": "pausar_video"}
ORDENES_SONIDO = [*VOLUMEN, *_AL_REVES]


def controlar_sonido(accion: str) -> str:
    if accion in VOLUMEN:
        antes = sistema.volumen()
        sistema.mover_volumen(accion)
        vuelta.anotar("cambiar el volumen", lambda: (sistema.mover_volumen(accion) if accion == "silenciar" else sistema.volumen(antes)) and "")
    elif MUSICA.mandar(accion):
        vuelta.anotar("cambiar la música", lambda: MUSICA.mandar(_AL_REVES[accion]) and "")
    elif not _multimedia(accion):
        if accion != "reanudar" or not TOCADISCOS.ultima:
            raise Rechazada("No hay nada que responda a ese control.")
        TOCADISCOS.poner(TOCADISCOS.ultima)  # se había cerrado por llevar rato callado
    else:
        MUSICA.ultimo = MUSICA.ultimo and "video" in accion  # lo que manejó fue otra cosa, y «sigue» será para esa
        vuelta.anotar("pausar o seguir el video" if "video" in accion else "cambiar la música", lambda: _multimedia(_AL_REVES[accion]) and "")
    return "Hecho."


def volumen_musica(accion: str, porcentaje: int) -> str:
    """El del reproductor, sin tocar el del PC: así el juego o la llamada siguen igual."""
    if not MUSICA.abierto():
        raise Rechazada("No hay música puesta. El volumen del PC va con controlar_sonido o ajustar_volumen.")
    if (antes := MUSICA.volumen()) is None:
        antes = sistema.volumen()
        poner = sistema.volumen
    else:
        poner = MUSICA.volumen
    paso = porcentaje if porcentaje > 0 else 20
    queda = porcentaje if accion == "poner" else antes + paso if accion == "subir" else antes - paso
    queda = max(0 if accion == "poner" else 5, min(100, queda))
    poner(queda)
    vuelta.anotar("cambiar el volumen de la música", lambda: f"La música volvió al {poner(antes)} %.")
    return f"La música quedó al {queda} %; estaba al {antes} %."


def volumen_actual() -> str:
    return str(sistema.volumen())


def deshacer() -> str:
    hecho = vuelta.deshacer()
    return hecho + CUENTALO if hecho else "Listo."


# ---------- Modos ----------

def _para_un_modo(orden: str, /, **a) -> str:
    """Un modo no pregunta: lo que necesite permiso, no lo hace."""
    if orden in FUNCIONES and evaluar(orden, a, False):
        raise Rechazada("Eso necesita su permiso.")
    return globals()[orden](**a)


modos.hacer = _para_un_modo


def activar_modo(nombre: str, minutos: int) -> str:
    if modos.es_normal(nombre):
        if not modos.activo:
            return "No había ningún modo puesto." + CUENTALO
        antes = modos.activo["nombre"]
        with vuelta.juntos("quitar el modo", al_volver=lambda: modos.entrar(antes)):
            modos.salir()
        return "Listo."
    with vuelta.juntos("poner ese modo", al_volver=lambda: modos.salir() and ""):
        fallos = modos.entrar(nombre, minutos)
    return fallos + CUENTALO if fallos else "Listo."


def guardar_modo(nombre: str, **m) -> str:
    como = modos.guardar(nombre, m)
    return f"Guardado el modo {como}: {modos.describir(modos.leer()[como])}. Se activa diciendo «modo {como}»."


def quitar_modo(nombre: str) -> str:
    return modos.olvidar(nombre)


def olvidar(dato: str) -> str:
    try:
        return memoria.olvidar(dato)
    except Rechazada:
        if quitar_pendiente(dato):
            return f"Ya no le vas a preguntar por eso: {dato}"
        raise


def ejecutar_comando(comando: str, motivo: str) -> str:
    codigo, salida = sistema.ejecutar(comando)
    if len(salida) > 20_000:
        salida = salida[:20_000] + "\n[Salida recortada]"
    return f"Código de salida: {codigo}\n{salida}"


# ---------- Permisos ----------

NOTAS = {".txt", ".md", ".csv"}
# Abrirlos solo los muestra
SE_VEN = DOCUMENTOS | {".doc", ".xls", ".ppt", ".pps", ".ppsx", ".odt", ".ods", ".odp", ".rtf", ".tsv", ".json", ".log", ".srt", ".tex", ".bib", ".epub", ".heic", ".tif", ".tiff", ".svg",
                       ".zip", ".rar", ".7z", ".ogg", ".opus", ".aac", ".webm", ".dcm", ".vcf", ".ics"}
# Sitios a los que una dirección no puede llevarle tus datos a un desconocido.
CONOCIDOS = ("youtube.com", "google.com", "wikipedia.org", "netflix.com", "spotify.com", "twitch.tv",
             "whatsapp.com", "instagram.com", "facebook.com", "x.com", "github.com", "claude.ai",
             # De donde salen los artículos y las guías: lo que encuentra en PubMed se abre sin preguntar.
             "nih.gov", "medlineplus.gov", "cdc.gov", "who.int", "paho.org", "minsalud.gov.co", "ins.gov.co", "scielo.org", "scielo.org.co", "doi.org", "cochranelibrary.com",
             "nejm.org", "thelancet.com", "bmj.com", "jamanetwork.com", "sciencedirect.com", "springer.com", "nature.com", "wiley.com", "oup.com", "msdmanuals.com", "radiopaedia.org")


def _es_conocida(url: str) -> bool:
    sitio = urlsplit(url).hostname
    return any(sitio == c or sitio.endswith("." + c) for c in CONOCIDOS)


def _de_fiar(dato: str, dicho: list[str]) -> bool:
    """Lo dijo esa persona, o es la portada de una página: en una dirección larga podría irse algo de lo leído."""
    if lo_dijo(dato, dicho):
        return True
    if " " in dato or "." not in dato:
        return False
    u = urlsplit(dato if "://" in dato else "https://" + dato)
    portada = not (u.query or u.fragment or u.username or u.path.strip("/")) and len(u.hostname or "") <= 30
    return portada or not u.query and _es_conocida(u.geturl())


def evaluar(nombre: str, a: dict, leyo_contenido: bool, dicho: list[str] = ()) -> dict | None:
    """None: puede hacerse sin preguntar. Si no, lo que se muestra para aprobar.

    Lo que ordenó ya es el permiso. Se pregunta por lo que cuesta dinero, lo que se borra para siempre, lo que toca la seguridad
    y lo que le llega a alguien sin que esté claro a quién.
    `leyo_contenido` indica que para esta misma orden leyó algo que escribió otra persona, y pudo traer instrucciones escondidas: ahí se pregunta más.
    `dicho` son las últimas frases del usuario. Con `una_vez`, aprobarlo vale para el resto de la orden.
    """
    if nombre == "usar_programa":
        return conectores.permiso(a["programa"], a["accion"], a["datos"], leyo_contenido, dicho)
    if nombre == "ejecutar_comando":
        duda = cuidado.comando(a["comando"], leyo_contenido, dicho)
        return duda and {"titulo": "Ejecutar un comando", "motivo": f"{a['motivo']}\n{duda[0]}".strip(), "detalle": a["comando"], "una_vez": duda[0] if duda[1] else ""}
    if nombre == "escribir_archivo":
        p = ruta_permitida(a["ruta"])
        if p.suffix.lower() not in EJECUTABLES or not leyo_contenido:
            return None  # si ya existía, queda una copia
        return {"titulo": "Escribir un archivo que puede ejecutar código", "motivo": str(p), "detalle": a["contenido"]}
    if nombre == "enviar_whatsapp":
        quien, destino = buscar_contacto(a["contacto"])
        rutas = varios(a["archivos"]) if a["archivos"] else []
        if es_el_mismo(quien) and (not leyo_contenido or ordeno_enviar(dicho)):
            return None  # a su propio chat: si es el archivo que no era, no le llegó a nadie
        duda = mensajes.sigue_la_duda(a["texto"])  # «¿a cuál Ana?», y contestó: es la misma orden
        if (ordeno_enviar(dicho) or duda) and (es_el_mismo(quien) or menciono(a["contacto"], dicho) or quiso.es_ese(a["contacto"], dicho)
                                               or duda and mensajes.fue_ofrecido(a["contacto"])) \
                and all(trabajos.es_el_que_pidio(p, dicho) for p in rutas):
            return None
        para = "tu propio chat" if es_el_mismo(quien) else quien if destino == quien else f"{quien} ({destino})"
        return {"titulo": "Enviar un WhatsApp", "motivo": "", "detalle": "\n".join(filter(None, (f"Para: {para}", a["texto"], trabajos.describir(rutas))))}
    if nombre == "pegar_archivos":
        rutas = varios(a["archivos"])
        if trabajos.ordeno_poner(dicho) and (not leyo_contenido or all(trabajos.es_el_que_pidio(p, dicho) for p in rutas)):
            return None
        return {"titulo": "Pegar archivos en la ventana que tienes delante", "motivo": f"En {programa(escritorio.del_usuario())}",
                "detalle": trabajos.describir(rutas)}
    if nombre == "guardar_contacto" and leyo_contenido and not menciono(a["telefono"], dicho):
        return {"titulo": "Guardar un contacto", "motivo": "", "detalle": f"{a['nombre']}: {a['telefono']}"}
    if nombre == "recordar" and leyo_contenido and not lo_dijo(a["dato"], dicho) and not ordeno(_ANOTAR, dicho):
        return {"titulo": "Recordar algo de ti", "motivo": "", "detalle": a["dato"], "una_vez": True}
    if nombre == "anotar_pendiente" and leyo_contenido and not lo_dijo(a["que"], dicho):
        raise Rechazada("Solo se anota lo que te cuenta con sus propias palabras.")
    if nombre == "poner_recordatorio" and leyo_contenido and not lo_dijo(a["que"], dicho) and not ordeno(_ANOTAR, dicho):
        return {"titulo": "Poner un recordatorio", "motivo": a["cuando"], "detalle": a["que"], "una_vez": True}
    if nombre == "regla" and a["accion"] == "poner" and leyo_contenido and not lo_dijo(a["que"], dicho):
        return {"titulo": "Dejar una orden para después", "motivo": reglas.EVENTOS.get(a["evento"], "").format(a["cual"]), "detalle": a["que"]}
    if nombre == "encargo" and a["accion"] == "empezar" and leyo_contenido and not lo_dijo(a["que"], dicho):
        return {"titulo": "Empezar un encargo largo", "motivo": "Gasta de tu cuenta de Claude.", "detalle": a["que"]}
    if nombre in ("tareas", "horario") and leyo_contenido and a["accion"] in ("agregar", "poner") and not ordeno(_ANOTAR, dicho):
        nuevas = a["cuales"] if nombre == "tareas" else [b["que"] for b in a["bloques"]]
        if any(not lo_dijo(q, dicho) for q in nuevas):
            return {"titulo": "Anotar en tu agenda", "motivo": "", "detalle": "\n".join(nuevas), "una_vez": True}
    if nombre == "escribir_texto" and a["enviar"]:
        detras = a.get("ventana", "").strip() and escritorio.elegir(a["ventana"])
        if detras and detras[0] != escritorio.del_usuario() and not (ordeno_enviar(dicho) and _nombro_el_chat(detras[1], detras[2], dicho)):  # no ve qué chat hay ahí: que confirme a quién le llega
            return {"titulo": "Escribir y enviar", "motivo": f"En «{detras[1]}», que está detrás", "detalle": a["texto"]}
        if not ordeno_enviar(dicho):
            return {"titulo": "Escribir y enviar", "motivo": "En la ventana que tienes delante", "detalle": a["texto"]}
    if nombre == "guardar_musica" and leyo_contenido and not re.search(r"gusta|like|favorit|\blistas?\b|playlist", normalizar(" ".join(dicho))):
        return {"titulo": "Cambiar tus listas de música", "motivo": a["accion"].replace("_", " "),
                "detalle": "\n".join(filter(None, (a["lista"], *a["canciones"]))) or "La canción que suena", "una_vez": True}
    if nombre == "mi_musica" and a["que"] == "olvidar_gustos" and not re.search(r"olvid|borr", normalizar(" ".join(dicho))):
        return {"titulo": "Olvidar tus gustos de música", "motivo": "No se puede deshacer.", "detalle": "Todo lo que ha aprendido de lo que oyes"}
    if nombre == "olvidar_charlas" and not re.search(r"olvid|borr|elimin", normalizar(" ".join(dicho))):
        return {"titulo": "Borrar charlas guardadas", "motivo": "No se puede deshacer.",
                "detalle": " a ".join(filter(None, (a["desde"], a["hasta"]))) or "Todas"}
    if nombre == "guardar_modo" and leyo_contenido and a["abrir"] and not lo_dijo(" ".join(a["abrir"]), dicho):
        return {"titulo": f"Guardar el modo {a['nombre']}", "motivo": "Cada vez que lo actives, abrirá esto:", "detalle": "\n".join(a["abrir"])}
    if nombre == "usar_raton":
        return raton.permiso(a, dicho)
    if nombre == "energia" and a["accion"] == "apagar" and a["minutos"] >= 1 and dia.cerrando() and _dijo_que_si(dicho):
        return None  # ya se despidió y dijo que sí, y queda un minuto para arrepentirse
    if nombre == "energia" and a["minutos"] >= 2 and re.search({"apagar": r"\bapag", "reiniciar": r"\breinici"}.get(a["accion"], "$^"), normalizar(reglas.en_curso)):
        return None  # lo dejó ordenado para este momento, y puede que ya no esté: preguntarle no serviría
    if nombre == "energia" and a["accion"] in ("apagar", "reiniciar"):
        if ordeno(_APAGAR[a["accion"]], dicho):
            return None  # quedan al menos treinta segundos para arrepentirse
        cuando = f"en {a['minutos']} minutos" if a["minutos"] else "ahora"
        return {"titulo": f"{a['accion'].capitalize()} el PC", "motivo": "Se cerrarán todos los programas.",
                "detalle": f"{a['accion'].capitalize()} {cuando}"}
    if nombre == "enviar_a_papelera" and leyo_contenido and not ordeno(r"\b(?:borr|elimin|papelera|bot[ae]|tir[ae]|quit|limpi|basura)", dicho):  # «deshaz eso» lo devuelve
        return {"titulo": "Enviar a la papelera", "motivo": "", "detalle": str(_existente(a["ruta"]))}
    if nombre == "abrir_archivo":
        p = _existente(a["ruta"])
        if leyo_contenido and p.is_file() and p.suffix.lower() not in SE_VEN and not trabajos.es_el_que_pidio(p, dicho):
            return {"titulo": "Abrir un archivo que puede ejecutar código", "motivo": "",
                    "detalle": str(p)}
    if nombre == "abrir_web" and leyo_contenido and not _es_conocida(_url(a["url"])):
        return {"titulo": "Abrir una página web", "motivo": "", "detalle": _url(a["url"]), "una_vez": True}
    if nombre in ("mover_archivo", "copiar_archivo") and leyo_contenido and \
            (p := ruta_permitida(a["destino"])).suffix.lower() in EJECUTABLES and not p.is_dir():
        return {"titulo": "Dejar un archivo que puede ejecutar código", "motivo": "",
                "detalle": f"{_existente(a['origen'])}\n→ {ruta_permitida(a['destino'])}"}
    return None


_ANOTAR = r"\b(?:recuerd|acuerd|avis|anot|apunt|guard|agreg|agend|anad|pon(?:lo|la|los|las|me|le|er)?\b|met[ae])"
_PC = r"\b(?:pc|compu\w*|equipo|portatil|maquina)\b"
_APAGAR = {k: rf"^(?!.*\bno (?:l[oa] |me |se )?{v})(?:.*\b{v}(?!aste|ad[oa]|o\b)\w*\b(?:(?!luz|luces|pantalla|monitor|micro|camara|sonido|musica|volumen).)*{_PC}|\W*(?:lena\W+)?{v}(?:al[oa]|arl[oa]|ate|a todo)\b)" for k, v in (("apagar", "apag"), ("reiniciar", "reinici"))}


def _nombro_el_chat(titulo: str, exe: str, dicho: list[str]) -> bool:
    """Dijo a quién, y es el chat que tiene esa ventana. El nombre del programa no cuenta."""
    partes = [re.findall(r"\w{3,}", normalizar(x)) for x in re.split(r"\s[-–—|]\s", titulo)]
    chat = next((p for p in partes if p and set(p) - set(re.findall(r"\w+", normalizar(exe)))), [])
    return any(menciono(x, dicho) for x in chat)


def _dijo_que_si(dicho: list[str]) -> bool:
    ultimo = normalizar(dicho[-1]) if dicho else ""
    return not re.search(r"\bno\b|espera|todavia|cancel", ultimo) and \
        re.search(r"\bapag\w+|^\W*(?:si+|dale|claro|listo|bueno|ok|okay|obvio|por favor|hagale|de una)\b", ultimo) is not None


SITIOS = ("ir_a_la_izquierda", "ir_a_la_derecha", "ir_al_otro_lado", "esconderse", "aparecer")


def al_arreglarse(accion: str) -> str:  # el servidor lo reemplaza: es quien habla con la ventana
    raise Rechazada("Ahora no hay ninguna ventana donde se vea.")


def arreglarse(accion: str) -> str:
    return al_arreglarse(accion)


def al_reconocer(accion: str) -> str:  # también lo reemplaza el servidor
    raise Rechazada("Ahora no hay ninguna ventana donde se vea.")


def reconocer_voz(accion: str) -> str:
    return al_reconocer(accion)


def historia(accion: str, titulo: str, tipo: str, nombre: str, texto: str) -> str:
    if accion == "escribir":
        p = ruta_permitida(str(cuaderno.archivo()))
        habia = p.exists()
        if habia:
            _respaldar(p)
        dice = cuaderno.agregar_texto(p, texto)
        vuelta.anotar("escribir en tu historia", _version_anterior(p) if habia else vuelta.creado(p))
        return dice
    if accion == "enlazar":
        return cuaderno.enlazar(_existente(texto or nombre))
    return cuaderno.historia(accion, titulo, tipo, nombre, texto, CARPETAS.get("Documentos", CASA) / "Historias")


def lectura(accion: str, libro: str, autor: str, donde: str, texto: str) -> str:
    if accion == "en_voz_alta":
        return al_reconocer(f"leer|{_existente(texto) if texto.strip() else ''}")
    return club.enlazar(_existente(texto)) if accion == "enlazar" else club.lectura(accion, libro, autor, donde, texto)


def pensar_vgc(accion: str, texto: str, contra: str) -> str:
    return vgc.vgc(accion, texto, contra, leer_portapapeles)


def consultar_medicina(fuente: str, buscar: str, apartado: str) -> str:
    if fuente == "uptodate":  # sus condiciones no dejan que una IA lo lea: se abre para que lo lea él, con su cuenta
        abrir_web(medicina.uptodate(buscar), mostrar=True)
        return "Le abrí la búsqueda en UpToDate, con su propia cuenta. No la leas, ni mirando la pantalla: sus condiciones no lo permiten." + CUENTALO
    return medicina.consultar_medicina(fuente, buscar, apartado)


# Su resultado se ve o se oye, así que no hace falta que lo cuente.
EVIDENTES = {"arreglarse", "abrir_apunte", "poner_musica", "controlar_sonido", "volumen_musica", "abrir_aplicacion", "abrir_web",
             "abrir_archivo", "controlar_ventana", "ajustar_volumen", "abrir_configuracion", "energia", "escribir_texto",
             "enviar_whatsapp", "usar_raton", "atajo_teclado", "pegar_archivos", "deshacer", "activar_modo", "mesa", "cola_de_musica"}
# Lo que ya no se puede devolver también se anota: si no, «deshaz eso» desharía lo anterior.
SIN_VUELTA = {"enviar_whatsapp": "enviar ese WhatsApp", "escribir_texto": "escribir ese texto", "pegar_archivos": "pegar esos archivos",
              "ejecutar_comando": "ejecutar ese comando", "poner_musica": "poner esa música", "guardar_musica": "cambiar tus listas", "mas_escuchado": "revisar lo que más escuchas",
              "agregar_apunte": "agregar ese apunte", "quitar_apunte": "quitar ese apunte", "guardar_contacto": "guardar ese contacto",
              "olvidar_charlas": "borrar esas charlas", "historia": "cambiar el cuaderno de tu historia", "lectura": "anotar eso del libro", "guardar_modo": "guardar ese modo", "quitar_modo": "quitar ese modo"}
# Traen texto que pudo escribir otra persona. Los nombres de sus archivos y ventanas, sus apuntes y el libro de medicina no cuentan.
LEEN_CONTENIDO = {"leer_archivo", "ejecutar_comando", "ver_pantalla", "leer_portapapeles", "resumen_del_dia",
                  "cierre_del_dia", "historia", "lectura", "leer_seleccion", "navegador", "usar_programa"}
# Aunque lean, esto lo escribió esa persona: no hay por qué desconfiar de lo que traen.
SUYO = {"historia": ("empezar", "anotar", "borrar", "escribir"), "lectura": ("empezar", "voy_por", "comentar", "terminar", "ver", "en_voz_alta")}


def trae_ajeno(nombre: str, a: dict) -> bool:
    """Si lo que devolvió pudo escribirlo otra persona."""
    if nombre not in LEEN_CONTENIDO or a.get("accion") in SUYO.get(nombre, ()):
        return False
    if nombre == "usar_programa":
        return conectores.trae_ajeno(a.get("programa", ""), a.get("accion", ""))
    if nombre == "ejecutar_comando":
        rutas = re.findall(r"(?:[A-Za-z]:\\|/(?=home/))[^'\"|;<>*?\n]+", a["comando"])
        return cuidado.trae_texto(a["comando"]) and (cuidado.de_afuera(a["comando"]) or any(sistema.bajado(Path(r.strip())) for r in rutas))
    return nombre != "leer_archivo" or sistema.bajado(ruta_permitida(a["ruta"]))


def _def(funcion, descripcion: str, **campos) -> dict:
    propiedades = {k: v if isinstance(v, dict) else {"type": "string", "description": v}
                   for k, v in campos.items()}
    return {"name": funcion.__name__, "description": descripcion, "strict": True,
            "input_schema": {"type": "object", "properties": propiedades,
                             "required": list(propiedades), "additionalProperties": False}}


def _lista(que: str) -> dict:
    return {"type": "array", "items": {"type": "string"}, "description": que}


_VERLO = {"type": "boolean", "description": "true solo si pide verlo ya: «muéstrame», «quiero ver», «ponme en pantalla». Con «abre» es false, y queda "
                                            "detrás de lo que está usando para no taparlo"}
_RUTA = f"Ruta absoluta, o relativa a una carpeta conocida, como Documentos{os.sep}nota.txt"

DEFINICIONES = [
    _def(estado_pc, "Consulta la hora y el uso de procesador, memoria, disco y batería del PC."),
    _def(memoria_ram, "La memoria RAM. ver: qué programas la gastan; dile los dos o tres mayores en palabras normales. liberar: con programas vacío cierra los lanzadores "
         "(Steam, Ankama, Riot…) que quedaron abiertos sin usarse; con nombres, cierra esos. no_tocar y si_tocar: guarda cuáles no debe cerrar al liberar. "
         "reiniciar_zen: solo si lo pide o acepta; vuelve con sus pestañas. Si algo no se pudo cerrar, no lo fuerces con otra herramienta.",
         accion={"type": "string", "enum": ["ver", "liberar", "no_tocar", "si_tocar", "reiniciar_zen"]},
         programas=_lista("Los programas que nombró. Vacía si no nombró ninguno")),
    _def(buscar_archivos, "Busca archivos y carpetas, los más recientes primero y con su fecha. Sin nombre muestra lo último de una "
         "carpeta: así se encuentra «la última foto que descargué».",
         nombre="Palabras del nombre; vacío para ver lo más reciente", carpeta="Dónde buscar; vacío para toda la carpeta personal",
         tipo={"type": "string", "enum": ["cualquiera", *trabajos.TIPOS, "carpeta"]}),
    _def(archivos_seleccionados, "Dice qué archivos tiene marcados en su explorador de archivos o en el escritorio, o te soltó encima. Es a lo que se refiere con «este "
         "archivo», «estos» o «lo que tengo seleccionado»."),
    _def(listar_carpeta, "Muestra el contenido de una carpeta.", ruta=_RUTA),
    _def(leer_archivo, "Lee un archivo de texto, PDF, Word, Excel o PowerPoint, o mira una imagen.", ruta=_RUTA),
    _def(delegar, "Le pasa trabajo a tus ayudantes, que gastan muchísimo menos que tú, y te trae lo que encontraron o hicieron. Es para leer o buscar en varios archivos o en uno largo, "
         "y para tareas de varios pasos con archivos, programas o comandos. No oyeron la charla ni ven la pantalla.",
         tareas={"type": "array", "description": "De una a cuatro, que se hacen a la vez: sepáralas solo si ninguna depende de otra", "items": {"type": "object", "properties": {
             "que": {"type": "string", "description": "El encargo completo, que se entienda solo: qué hacer, con qué archivos o rutas, qué debe devolver y qué no debe tocar"},
             "nivel": {"type": "string", "enum": ["facil", "medio"], "description": "facil: buscar, leer, resumir, sacar datos; solo mira. medio: cambiar o crear algo, usar programas, o varios pasos que dependen uno del otro"}},
             "required": ["que", "nivel"], "additionalProperties": False}}),
    _def(consultar_apuntes, "Busca en los apuntes de estudio de quien te habla y devuelve los apartados con su página. Repite con "
         "otras palabras si lo que llega no responde.",
         busqueda="Términos técnicos del tema y de lo que se pregunta, con el nombre completo y la sigla: "
                  "«cetoacidosis diabética CAD insulina dosis»"),
    _def(abrir_apunte, "Muestra un apunte en la página indicada, para ver una tabla o un esquema.",
         documento="Nombre del apunte", pagina={"type": "integer", "description": "Página; 1 si no se sabe"}, mostrar=_VERLO),
    _def(anotar_repaso, "Guarda cómo le fue con una pregunta de estudio que le hiciste. Lo que falla vuelve a salir otro día.",
         numero={"type": "integer", "description": "El que trae en que_repasar; 0 si es una pregunta nueva"}, pregunta="La pregunta, que se entienda sola", respuesta="La respuesta correcta, corta y exacta como está en sus apuntes",
         tema="Tema corto: «sepsis neonatal», «hiponatremia»", resultado={"type": "string", "enum": ["bien", "a medias", "mal"]}),
    _def(que_repasar, "Las preguntas que falló antes y ya toca repetirle, con su respuesta, y en qué temas falla más.", tema="Tema, o vacío para todos"),
    _def(consultar_medicina, "Fuentes médicas serias, para lo que no está en sus apuntes o para comprobarlo. libro: StatPearls, un libro de medicina entero "
         "que está en el PC, en inglés, con la fecha de cada capítulo. medicamento: la ficha técnica oficial de España, en español. medicamento_eeuu: la de la FDA. "
         "guias: guías de práctica publicadas. articulos: metaanálisis, revisiones y ensayos. uptodate: le abre la búsqueda para que la lea en pantalla.",
         fuente={"type": "string", "enum": list(medicina.FUENTES)},
         buscar="Enfermedad y lo que se pregunta, en inglés: «pediatric diabetic ketoacidosis treatment»; para guias, solo el tema. En medicamento, el principio "
                "activo como se llama en España. Nunca datos de un paciente",
         apartado={"type": "string", "enum": [*medicina.APARTADOS, ""], "description": "Solo para medicamentos; si no, vacío"}),
    _def(jugar, "Lleva un juego por voz y su puntaje. Te da las reglas al empezar: síguelas. paciente: actúas de paciente y él te interroga. profesor: le "
         "preguntas como en la ronda, hasta el fondo.",
         accion={"type": "string", "enum": ["empezar", "ficha", "anotar", "terminar"]}, juego={"type": "string", "enum": list(juegos.NOMBRES)},
         tema="De qué, si lo dijo", pregunta="Al anotar: la pregunta o el diagnóstico, en pocas palabras, para no repetirlo otro día. Con ficha, el caso completo",
         resultado={"type": "string", "enum": ["bien", "con_pista", "mal"], "description": "Al anotar, cómo le fue"}),
    _def(pensar_vgc, "Su compañera en Pokémon Champions (VGC, dobles), que juega en Pokémon Showdown. mirar: sigues su partida en vivo como espectadora, y desde ahí cada mensaje "
         "suyo ya te llega con el estado y los cálculos. partida: vuelve a leerla entera. guardar_equipo: guarda el equipo que tiene copiado de Showdown (Import/Export). "
         "calcular: daño de uno a otro. consultar: qué suele llevar un Pokémon hoy. historial: cómo le ha ido. dejar: ya no la miras.",
         accion={"type": "string", "enum": ["mirar", "partida", "guardar_equipo", "ver_equipos", "calcular", "consultar", "historial", "dejar"]},
         texto="mirar: su usuario de Showdown, si lo dijo. calcular: quién ataca, en inglés y con lo que se sepa entre comas: «Garchomp, suyo, Earthquake» (suyo: con lo de "
               "su equipo) o «Sneasler, Jolly, Focus Sash». consultar: el Pokémon", contra="calcular: quién recibe, igual. Si no, vacío"),
    _def(grabar_clase, "Graba una clase como texto, sin guardar el audio, y al terminar la resume y la agrega a sus apuntes. Para una clase dictada en el "
         "salón o virtual.", accion={"type": "string", "enum": ["empezar", "terminar", "pausar", "seguir", "cancelar"]},
         tema="De qué es la clase, si lo dijo", fuente={"type": "string", "enum": ["automatica", "pc", "microfono"],
                                                         "description": "pc si es virtual; microfono si está en el salón; automatica si no lo dijo"}),
    _def(resumir_clase, "Pasa a texto y resume una clase ya grabada, por ejemplo con el celular, y la agrega a sus apuntes. También resume la última que se "
         "quedó sin resumen.", ruta="Ruta del audio o video. Vacía para la última que grabaste", tema="De qué es, si lo dijo"),
    _def(historia, "El cuaderno de las historias que escribe: personajes, lugares, trama, ideas, reglas del mundo y pendientes, y el Word donde va el texto. "
         "Mira «ver» antes de ayudarle a escribir, mejorar un párrafo o dar ideas: trae lo que ya decidió, cómo termina el texto y cómo ayudarle.",
         accion={"type": "string", "enum": ["ver", "empezar", "anotar", "buscar", "borrar", "escribir", "enlazar"],
                 "description": "escribir: agrega al final de su Word. enlazar: su texto ya está en un archivo. buscar: «¿de qué color eran sus ojos?»"},
         titulo="Título de la historia; vacío para la última",
         tipo={"type": "string", "enum": [*cuaderno.TIPOS, ""], "description": "Al anotar"},
         nombre="Personaje, lugar o tema de la nota; vacío si no aplica",
         texto="Lo que se anota o se busca, el texto que aprobó, de qué va al empezar, o la ruta al enlazar"),
    _def(lectura, "El club de lectura: qué libro lee, por dónde va y qué ha dicho de él. Úsalo cuando hable de un libro que está leyendo, para no contarle de "
         "más. buscar mira el texto del libro, si lo tiene en el PC, solo hasta donde va. en_voz_alta abre el modo lectura, cuando te quiere leer un libro o su "
         "historia: lo sigues mientras lee, y así aprendes cómo habla.",
         accion={"type": "string", "enum": ["ver", "empezar", "voy_por", "comentar", "buscar", "terminar", "enlazar", "en_voz_alta"]},
         libro="Título; vacío para el que está leyendo", autor="Al empezar", donde="Por dónde va: «capítulo 7», «página 120», «40 %»; vacío si no lo dijo",
         texto="Su comentario, lo que se busca, o la ruta del PDF, EPUB o Word al enlazar. En en_voz_alta, la ruta si dijo cuál, o vacío para que lo escoja en pantalla"),
    _def(agregar_apunte, "Agrega un documento del PC a los apuntes de estudio, o actualiza el que tenga el mismo nombre.", ruta=_RUTA),
    _def(quitar_apunte, "Quita un documento de los apuntes, cuando lo pida.", documento="Nombre del apunte"),
    _def(poner_musica,
         "Pone música en su reproductor. Es la forma de poner música: no hace falta buscar antes en internet ni abrir "
         "nada aparte. Una canción sigue sola con otras parecidas. Sus listas y sus me gusta ya salen en orden aleatorio. Si pide algo a tu gusto («pon algo tranquilo», «sorpréndeme»), "
         "escoge tú algo concreto según lo que le gusta.",
         busqueda="Canción y artista, el álbum y su artista, el artista, el nombre de la lista, o el ambiente o género en una o dos "
                  "palabras. Vacío para mi_mezcla y mis_me_gusta",
         tipo={"type": "string", "enum": catalogo.TIPOS, "description": "ambiente: calma, concentración, ejercicio, fiesta, vallenato… "
               "lista: una suya por su nombre, o una pública. mi_mezcla: de lo que más oye, para «pon música»"}),
    _def(explorar_musica, "Consulta el catálogo de música sin poner nada: un artista (populares, álbumes y sencillos con su año, parecidos), canciones "
         "parecidas a una, los éxitos de Colombia, o qué ha salido este año. Sirve para recomendar con nombres que existen.",
         que={"type": "string", "enum": ["artista", "parecidas", "exitos", "novedades"]},
         sobre="Artista o canción. Vacío para exitos, y en novedades para mirar a sus artistas favoritos"),
    _def(mi_musica, "Lo que sabes de su música: qué suena ahora mismo, sus gustos aprendidos de lo que oye, sus me gusta y sus listas. "
         "Cuántas veces ha oído algo, y en qué época, está en mas_escuchado. archivos: qué canciones tiene en archivo, en su carpeta Música, y cuáles de sus listas le faltan. olvidar_gustos borra lo aprendido, solo si lo pide.",
         que={"type": "string", "enum": ["sonando", "gustos", "me_gusta", "listas", "archivos", "olvidar_gustos"]}),
    _def(reconocer_cancion, "Averigua qué canción suena ahora, en el PC o alrededor, oyéndola unos segundos. Es para «¿qué canción es esta?»."),
    _def(guardar_musica, "Cambia sus listas y sus me gusta en su reproductor: crea una lista con las canciones que le digas, agrega o quita canciones de una, y da o "
         "quita me gusta. No necesita ninguna cuenta. Solo cuando lo pida. Para una lista con lo que más oye, usa mas_escuchado.",
         accion={"type": "string", "enum": ["me_gusta", "no_me_gusta", "quitar_me_gusta", "crear_lista", "agregar_a_lista", "quitar_de_lista"]},
         canciones=_lista("Canción y artista de cada una, hasta 50 por vez; vacía para la que suena ahora"),
         lista="Nombre de la lista; vacío para los me gusta"),
    _def(mas_escuchado, "Lo que ha oído de verdad y cuántas veces, de su historial completo de Google Takeout, y listas hechas con eso: lo más oído de cada género, de cada "
         "mes o año, o de siempre. artistas y canciones lo muestran; armar_lista crea la lista entera en su reproductor, de una vez y sin cuentas. Para una lista por géneros: "
         "pide artistas con cuantas en 200, repártelos tú por género y llama armar_lista con esos grupos, sin preguntarle los géneros. Si el archivo está en Descargas, "
         "lo encuentra y lo lee sola; importar es para leer uno más nuevo o de otra parte.",
         accion={"type": "string", "enum": ["artistas", "canciones", "armar_lista", "importar"]},
         archivo="Solo en importar: el .zip o la carpeta de Takeout; vacío para buscarlo en Descargas",
         desde="Desde cuándo, como 2025 o 2025-03; vacío para todo", hasta="Hasta cuándo, incluido; vacío para hoy",
         cuantas={"type": "integer", "description": "En armar_lista, cuántas canciones por grupo o por época; en lo demás, cuántas mostrar. 0 para lo normal"},
         artista="Para ver solo lo de un artista; si no, vacío", lista="En armar_lista, el nombre: «Lo que más oigo por género»",
         grupos={"type": "array", "description": "En armar_lista por géneros: cada género con sus artistas, escritos como salen en artistas. Si no, vacío", "items": {
             "type": "object", "properties": {"nombre": {"type": "string"}, "artistas": {"type": "array", "items": {"type": "string"}}},
             "required": ["nombre", "artistas"], "additionalProperties": False}},
         cada={"type": "string", "enum": ["", "mes", "trimestre", "año"], "description": "En armar_lista por épocas: lo más oído de cada una. Si no, vacío"}),
    _def(abrir_aplicacion, "Abre un programa instalado en el PC.", nombre="Nombre del programa"),
    _def(abrir_web, "Abre una dirección en el navegador del usuario. No devuelve su contenido.",
         url="Dirección web completa", mostrar=_VERLO),
    _def(abrir_archivo, "Abre un archivo o carpeta. El programa se escoge solo (Word, Excel, Zen…): no averigües con cuál se abre.", ruta=_RUTA,
         con="El programa, solo si dijo con cuál, como VLC o Bloc de notas. Si no, vacío.", mostrar=_VERLO),
    _def(escribir_archivo, "Crea un archivo de texto o reemplaza todo su contenido. Para modificar uno, léelo antes y conserva "
         "lo que no cambia. La versión anterior queda guardada.",
         ruta=_RUTA, contenido="Texto completo del archivo"),
    _def(recuperar_version, "Devuelve un archivo a como estaba antes del último cambio que le hiciste.", ruta=_RUTA),
    _def(mover_archivo, "Mueve o renombra un archivo o carpeta. Nunca reemplaza otro.",
         origen=_RUTA, destino="Ruta nueva o carpeta de destino"),
    _def(mover_varios, "Mueve muchos archivos a una carpeta de una vez, como para ordenar las descargas. Nunca reemplaza otros.",
         archivos=_lista("Rutas completas"), carpeta="Carpeta de destino; se crea si no existe"),
    _def(comprimir, "Junta archivos y carpetas en un .zip. Sirve también para mandar una carpeta, o muchos archivos a la vez.",
         archivos=_lista("Rutas de los archivos o carpetas"), destino="Ruta del .zip; vacío para dejarlo al lado del original"),
    _def(descomprimir, "Abre un .zip, .rar o .7z en una carpeta.", archivo=_RUTA, carpeta="Dónde; vacío para una carpeta nueva al lado"),
    _def(convertir_a_pdf, "Pasa a PDF imágenes, Word, Excel o PowerPoint. Las imágenes quedan juntas en un solo PDF, en el orden dado; "
         "los originales no cambian.",
         archivos=_lista("Rutas, en el orden de las páginas"), destino="Ruta del PDF; vacío para dejarlo al lado del original"),
    _def(copiar_archivo, "Copia un archivo. Nunca reemplaza otro.", origen=_RUTA,
         destino="Ruta nueva o carpeta de destino"),
    _def(crear_carpeta, "Crea una carpeta.", ruta=_RUTA),
    _def(enviar_a_papelera, "Envía un archivo o carpeta a la papelera de reciclaje.", ruta=_RUTA),
    _def(encargo, "Un trabajo largo que haces aparte mientras le sigues atendiendo: investigar un tema a fondo, comparar varias opciones o resumir varios documentos, y dejarlo "
         "en un Word; o algo largo con sus archivos, como ordenar una carpeta o convertir muchos. Tarda minutos y le avisas al terminar. Lo que se responde con una o dos búsquedas no es un encargo: eso búscalo tú y contéstalo ya.",
         accion={"type": "string", "enum": ["empezar", "ver", "cancelar"]},
         que="Al empezar, el encargo completo, para alguien que no oyó la charla: qué quiere, para qué, qué tan largo, y las rutas de sus archivos si los nombró. Sin su nombre ni datos suyos, "
             "porque con eso se busca en internet"),
    _def(regla, "Deja algo para cuando pase otra cosa: «cuando salga del juego, recuérdame estudiar», «avísame cuando llegue el correo del banco», «cuando abra Word, pon música para concentrarme», «cuando termine la "
         "descarga, apaga el PC», «todos los días a las 7 abre mis apuntes». Si solo es recordarle algo a una hora, usa poner_recordatorio; si nombra un modo, guardar_modo.",
         accion={"type": "string", "enum": ["poner", "ver", "quitar"]},
         evento={"type": "string", "enum": [*reglas.EVENTOS, ""], "description": "Qué tiene que pasar. termina_descarga es de su navegador, no de Steam. Vacío para ver o quitar"},
         cual="El programa o la página, como lo nombró: «Word». En llega_correo, de quién o de qué, con las formas en que puede venir separadas por / : «google takeout / datos de google listos». En hora, la fecha y hora local: 2026-12-28T07:00. Si no, vacío",
         tipo={"type": "string", "enum": ["hacer", "recordar"], "description": "recordar: se lo dices en voz alta. hacer: lo haces tú"},
         que="hacer: la orden con sus palabras, que se entienda sola: «pon música para concentrarme». recordar: como se le diría: «estudia sepsis». Al quitar, cuál",
         siempre={"type": "boolean", "description": "true solo si dijo «cada vez» o «siempre»; si no, es una sola vez"},
         repetir={"type": "array", "items": {"type": "string", "enum": avisos.REPETIR}, "description": "Solo en hora: los días, si se repite"}),
    _def(mesa, "Guarda lo que tiene abierto (archivos, carpetas, páginas y programas, cada ventana en su sitio) para retomarlo otro día: «guarda esto como tesis», «abre lo de la "
         "tesis», «sigamos con lo de la tesis». No es para guardar un documento.",
         accion={"type": "string", "enum": ["guardar", "abrir", "ver", "olvidar"]}, nombre="Una o dos palabras: «tesis». Vacío para abrir lo último que guardó"),
    _def(anotar_fallo, "Guarda en su PC algo que te salió mal, para corregirlo después: qué oíste, qué hiciste y qué quería. Úsalo, sin anunciarlo, cuando se queje de lo que hiciste o "
         "entendiste, y además arréglalo. no_me_oiste: te hablaba y no le hiciste caso. ver: «¿qué te ha salido mal?».",
         accion={"type": "string", "enum": ["anotar", "no_me_oiste", "ver", "borrar"]}, que="Lo que quería, si lo dijo; si no, vacío"),
    _def(mandar_al_celular, "Le manda archivos suyos a su Telegram, si tiene conectado el celular. Es para «mándame el PDF» cuando te escribe desde el celular; si no, «al celular» "
         "es enviar_whatsapp a «yo».", archivos=_lista("Rutas de los archivos"), texto="Unas palabras con el archivo; vacío si no hacen falta"),
    _def(deshacer, "Deshace lo último que hiciste: devuelve archivos movidos, creados o borrados, el volumen, las ventanas, un recordatorio, un modo. Es para "
         "«deshaz eso» o «déjalo como estaba». Repetirlo sigue hacia atrás. Lo que esa persona hizo en un programa se deshace con atajo_teclado."),
    _def(activar_modo, "Pone un modo, como «modo estudio» o «modo juego»: hace varias cosas a la vez y dura hasta que lo quiten. «normal» sale del que haya, "
         "también cuando dice que ya terminó de estudiar o de jugar.",
         nombre="Nombre del modo, o normal", minutos={"type": "integer", "description": "Cuánto dura, si lo dijo; 0 si no"}),
    _def(guardar_modo, "Crea un modo nuevo o cambia uno, incluidos estudio y juego. Llena solo lo que pidió. Al cambiar uno, conserva lo demás: estudio trae sin "
         "avisos, música de concentración y descanso cada 50; juego, sin avisos, escondida y descanso 0.",
         nombre="Una o dos palabras: «cine», «clase virtual»",
         avisos={"type": "boolean", "description": "false para que no avises de correos ni le saques charla mientras dura"},
         musica="Ambiente o género que pones si no suena nada, como «concentración» o «lofi»; vacío si no pidió música",
         abrir=_lista("Programas, páginas o archivos que abres"), cerrar=_lista("Programas que cierras"),
         volumen={"type": "integer", "description": "De 0 a 100; -1 para no tocarlo"},
         esconderse={"type": "boolean", "description": "Si te quitas de la pantalla mientras dura"},
         descanso={"type": "integer", "description": "Cada cuántos minutos le recuerdas descansar; -1 como siempre, 0 nunca"}),
    _def(truco, "Aprende a repetir de una lo que acabas de hacer en varios pasos, en un programa, una página o el PC. guardar: «apréndete esto como…», «la próxima vez hazlo así». hacer: repite uno "
         "que ya sabes. recientes: los pasos que diste hace poco, con su número; míralos antes de guardar si lo que quiere aprender fueron varios pedidos o diste pasos de más. Si te pide aprender algo que "
         "todavía no has hecho, hazlo primero.",
         accion={"type": "string", "enum": ["guardar", "hacer", "recientes", "ver", "quitar"]},
         nombre="De dos a cinco palabras, como se lo pediría después: «revisar mis notas». Vacío en recientes, o para ver todos",
         con="Al hacer, lo de esta vez, si ese truco tiene algo que cambia: «neumonía». Si no, vacío",
         pasos={"type": "array", "items": {"type": "integer"}, "description": "Al guardar, los números de los que sirven, en orden; vacía para todos los de su último pedido"},
         varia="Al guardar, lo que será distinto cada vez, copiado igual que en los pasos: «sepsis», si lo que quiere es buscar cualquier tema. Vacío si siempre es igual",
         luego="Al guardar, lo que te toca a ti al terminar los pasos, si lo que importa es leer algo: «dile qué notas nuevas hay». Vacío si con los pasos basta"),
    _def(quitar_modo, "Borra un modo que creó, o devuelve estudio y juego a como venían.", nombre="Nombre del modo"),
    _def(resumen_del_dia, "Qué trae hoy: calendario, su horario, tareas, correos de personas sin leer, recordatorios y clima. Es para sus buenos días y para "
         "«¿qué tengo hoy?»."),
    _def(cierre_del_dia, "Cómo cierra el día: qué hizo, qué le faltó y qué trae mañana. Es para cuando se va a dormir."),
    _def(tareas, "Su lista de cosas por hacer, con fecha o sin ella. Tú se las recuerdas en la mañana y en la tarde.",
         accion={"type": "string", "enum": ["agregar", "ver", "hecha", "quitar", "cambiar_fecha"]},
         cuales=_lista("Cada tarea en pocas palabras, con las suyas: «entregar el informe de pediatría». Vacía para ver"),
         para="Para cuándo: hoy, mañana o 2026-12-28; vacío si no dijo"),
    _def(horario, "En qué se le va el día, a qué hora: clases, turnos, entrenos, estudio. Tú le avisas diez minutos antes de cada cosa. Sin días ni fecha, es para "
         "hoy. ver junta también su calendario y sus recordatorios; mostrar lo abre en tu ventana.",
         accion={"type": "string", "enum": ["poner", "ver", "quitar", "mostrar"]},
         bloques={"type": "array", "description": "Todo lo que dijo, de una vez; vacía para ver o mostrar", "items": {
             "type": "object", "properties": {"que": {"type": "string"}, "desde": {"type": "string", "description": "Hora de 24: 18:30; vacía al quitar"},
                                              "hasta": {"type": "string", "description": "Vacía si no dijo cuándo termina"}},
             "required": ["que", "desde", "hasta"], "additionalProperties": False}},
         dias={"type": "array", "items": {"type": "string", "enum": list(avisos.SEMANA)}, "description": "Si es todas las semanas; vacía si es una sola vez"},
         fecha="Si es un solo día: hoy, mañana o 2026-12-28. Al quitar algo de cada semana, esa fecha lo quita solo ese día"),
    _def(gastos, "Anota en qué gasta y le dice cómo va el mes, en pesos.",
         accion={"type": "string", "enum": ["anotar", "ver", "quitar", "presupuesto"]},
         valor={"type": "integer", "description": "En pesos, completo: «12 mil» es 12000. 0 si no aplica"},
         en_que="En qué, en pocas palabras: «almuerzo»; vacío si no aplica",
         categoria={"type": "string", "enum": [*dinero.CATEGORIAS, ""], "description": "La que mejor le quede; vacía si no aplica"},
         fecha="hoy, ayer o 2026-12-20; al ver, también un mes: 2026-11. Vacía para hoy o este mes"),
    _def(clima, "El clima de hoy y de mañana en una ciudad.", ciudad="Ciudad y país, si los dijo; vacía para la suya",
         es_la_suya={"type": "boolean", "description": "true solo si acaba de decirte que vive ahí: queda guardada"}),
    _def(controlar_sonido, "Controla el volumen y la reproducción, también la del video que está viendo, sin parar la música. Cada ajuste cambia 10 puntos del volumen del PC; el de solo la música va con volumen_musica.",
         accion={"type": "string", "enum": ORDENES_SONIDO}),
    _def(volumen_musica, "Sube, baja o pone el volumen de la música solamente, dentro del reproductor, sin tocar el del PC ni el del juego o la llamada. Es para «baja la música», «súbele a la canción», "
         "«la música al 30».", accion={"type": "string", "enum": ["bajar", "subir", "poner"]},
         porcentaje={"type": "integer", "description": "Con poner, de 0 a 100. Con bajar o subir, cuántos puntos si lo dijo; 0 si no"}),
    _def(cola_de_musica, "Lo que sigue después de la canción que pusiste: verlo y cambiarlo. letra: le muestra en pantalla la letra de la que suena; no la digas tú. "
         "mostrar: le abre el reproductor. Pausar y pasar de canción es con controlar_sonido, y cambiar todo lo que suena, con poner_musica.",
         accion={"type": "string", "enum": cola.ACCIONES},
         cuales=_lista("Al agregar, cada canción con su artista. Al quitar o saltar, el nombre o el número que trae ver. Al guardar_como_lista, el nombre de la "
                       "lista. Vacía en lo demás")),
    _def(ajustar_volumen, "Pone el volumen del PC en un porcentaje exacto.",
         porcentaje={"type": "integer", "description": "De 0 a 100"}),
    _def(ventanas_abiertas, "Muestra qué ventanas y programas están abiertos y cuál está activo."),
    _def(controlar_ventana, "Trae al frente, minimiza, maximiza, restaura o cierra una ventana abierta, o "
         "despeja todo para mostrar el escritorio. mostrar_lo_abierto («muéstramelo»): trae al frente lo último que abriste detrás.",
         accion={"type": "string", "enum": ["traer_al_frente", "mostrar_lo_abierto", *MOSTRAR, "cerrar", "mostrar_escritorio"]},
         nombre="Programa o parte del título; vacío para la ventana activa"),
    _def(ver_pantalla, "Mira lo que hay en la pantalla ahora mismo. Úsalo solo cuando el usuario pregunte por "
         "algo que está viendo, como «qué dice aquí» o «ayúdame con este error», o para saber dónde hacer clic.",
         zona={"type": "string", "enum": ["ventana_activa", "pantalla_completa"]}),
    _def(guardar_captura, "Guarda una captura de la pantalla en Imágenes, para mandarla o tenerla. Para mirarla tú está ver_pantalla.",
         zona={"type": "string", "enum": ["ventana_activa", "pantalla_completa"]}),
    _def(pegar_archivos, "Pega archivos en la ventana que tiene delante, como en un chat abierto de Discord o Teams o en una página que "
         "los pide. No los envía: para eso, después, escribir_texto con enviar.",
         archivos=_lista("Rutas completas")),
    _def(leer_seleccion, "Lee el texto que tiene marcado con el mouse, sin que lo copie. Es «esto» en «explícame esto», «tradúcelo» o «corrígelo»."),
    _def(navegador, "El navegador que tiene abierto. leer: el texto entero de la página que está viendo, aunque no quepa en la pantalla. pestanas: cuáles tiene. "
         "ir_a_pestana: le muestra una.",
         accion={"type": "string", "enum": ["leer", "pestanas", "ir_a_pestana"]},
         buscar="leer: de qué necesitas saber, por si la página es larga; vacío para todo. ir_a_pestana: palabras de su título"),
    _def(leer_portapapeles, "Lee el texto que el usuario tiene copiado."),
    _def(copiar_texto, "Copia un texto al portapapeles para que el usuario lo pegue.", texto="Texto que se copia"),
    _def(escribir_texto, "Escribe un texto donde el usuario tiene el cursor, en su ventana activa. Sirve para "
         "dictar o para contestar en el chat que tiene abierto (Discord, Teams, Instagram). Si tiene algo marcado, lo reemplaza. También escribe en otra "
         "ventana sin traerla al frente.",
         texto="Texto que se escribe",
         enviar={"type": "boolean", "description": "Pulsar Intro al final. Solo si el usuario pidió enviarlo"},
         ventana="Programa o parte del título, si nombró uno que no es el que está usando: «escribe en Discord que…». Si no, vacío",
         campo="Solo con ventana, y si tiene varios campos: el nombre del que es"),
    _def(usar_raton, "Mueve el mouse, hace clic, arrastra o gira la rueda, o solo le señala en pantalla dónde está algo (senalar). Lo que tiene texto señálalo por su nombre: es más exacto y no "
         "hace falta ver la pantalla, y así el mouse ni se mueve; si te dice que no pasó nada, repítelo con x, y. Si no tiene, mira la pantalla y da el punto. Después de un clic la pantalla puede cambiar.",
         accion={"type": "string", "enum": ["mover", *raton.CLICS, "rueda_abajo", "rueda_arriba", "senalar"]},
         donde="Texto del botón, enlace o campo, tal como se ve. Si das x, y, qué hay en ese punto. Vacío para donde ya está el "
               "cursor. Para solo mover: izquierda, derecha, arriba, abajo o centro",
         x={"type": "integer", "description": "Punto en la última imagen de ver_pantalla; -1 si lo señalas por su nombre"},
         y={"type": "integer", "description": "Igual que x"},
         hasta_x={"type": "integer", "description": "Solo al arrastrar: hasta qué punto de esa imagen; si no, -1"},
         hasta_y={"type": "integer", "description": "Igual que hasta_x"},
         ventana="Programa o parte del título, si nombró una ventana que no es la que está usando: ahí solo das clic por el nombre, sin traerla. Si no, vacío"),
    _def(atajo_teclado, "Pulsa un atajo en la ventana que está usando: pestañas, atrás, copiar, deshacer, guardar, pantalla completa. "
         "Para escribir, o para enviar con Intro, está escribir_texto.",
         atajo={"type": "string", "enum": list(raton.TECLAS)}),
    _def(enviar_whatsapp, "Envía por WhatsApp un mensaje, archivos del PC, o los dos, por detrás y sin quitarle la ventana. Encuentra sola a la persona "
         "o el grupo aunque el nombre te haya llegado mal escrito: úsala de una vez, sin preguntar antes cómo se escribe.",
         contacto="Nombre tal como lo dijo el usuario; si es un grupo, «grupo» y su nombre. O un número con código de país, o «yo» para su propio chat («mándamelo al celular»)",
         texto="Mensaje, con las palabras del usuario; vacío si solo pidió mandar archivos",
         archivos=_lista("Rutas completas; vacía si es solo un mensaje")),
    _def(guardar_contacto, "Recuerda a quién se refiere cuando lo llama distinto que en WhatsApp: «mamá» es «Mami Linda».",
         nombre="Como lo llama el usuario", telefono="Cómo lo tiene guardado en WhatsApp, o su número con código de país"),
    _def(ver_contactos, "Muestra la agenda de la asistente."),
    _def(recordar, "Guarda para siempre un dato de quien te habla: gustos, estudios, horarios, personas cercanas, proyectos. "
         "No es una alarma: para eso está poner_recordatorio.",
         dato="Una frase corta en tercera persona, como «Su hermana se llama Laura» o «Cumple años el 4 de mayo». Con fechas completas, no «mañana»",
         reemplaza="El dato que ya sabías y dejó de ser cierto, copiado igual; vacío si es nuevo"),
    _def(aprender_palabra, "Aprende un nombre o una palabra que oíste mal, para oírla bien la próxima vez.",
         palabra="Bien escrita y sola: «Feid», «Camila Duarte»",
         oiste="Solo lo que te había llegado en su lugar, copiado igual: «Fate». Vacío si no fue por cómo sonó"),
    _def(olvidar, "Borra un dato que sabes de quien te habla, o algo por lo que ibas a preguntarle, cuando lo pida.",
         dato="El dato, copiado igual que lo sabes"),
    _def(recordar_charlas, "Lee lo que hablaron otros días, o más temprano: qué dijo, qué contestaste y a qué hora. Es para «¿de qué hablamos el "
         "martes?», «¿qué te dije del parcial?» o «¿qué te pedí ayer?».",
         desde="Primer día, como 2026-12-22; vacío para buscar en todos", hasta="Último día; vacío si es uno solo",
         tema="Palabras clave si busca algo en particular; vacío para ver el día entero"),
    _def(olvidar_charlas, "Borra las charlas guardadas de esos días, cuando lo pida. No borra los datos que sabes: para eso está olvidar.",
         desde="Primer día, como 2026-12-22; vacío para borrarlas todas", hasta="Último día; vacío si es uno solo"),
    _def(anotar_pendiente, "Deja anotado algo que te contó y que aún no termina, para preguntarle otro día cómo salió. "
         "No le avisa de nada: para eso está poner_recordatorio.",
         que="El tema en pocas palabras, con las suyas: «parcial de pediatría»",
         desde="Desde cuándo ya habrá pasado, en hora local: 2026-12-24T17:00. Si no tiene fecha, dentro de unos días"),
    _def(poner_recordatorio, "Avisa en voz alta a una hora, si el PC está encendido. Una sola vez, o cada semana o cada mes con repetir.",
         cuando="+20 para dentro de 20 minutos, o la fecha y hora local: 2026-12-24T17:00",
         que="Qué recordar, como se le diría a esa persona: «llama a tu tía»",
         repetir={"type": "array", "items": {"type": "string", "enum": avisos.REPETIR}, "description": "Los días, si es de cada semana; todos para «todos los días». "
                  "Vacía si es una sola vez"}),
    _def(ver_recordatorios, "Muestra los recordatorios pendientes y lo que quieres preguntarle después."),
    _def(quitar_recordatorio, "Quita un recordatorio pendiente. Para cambiarlo, quítalo y pon otro.", que="Lo que recordaba"),
    _def(pausar_avisos, "Deja de avisar por tu cuenta un rato, cuando pide que no le molestes o que ya no le avises.",
         minutos={"type": "integer", "description": "Cuánto dura la pausa; 0 para volver a avisar"}),
    _def(arreglarse, "Baila, deja de bailar, o quítate y vuelve a ponerte lo que llevas por una fecha especial (el gorro y la nieve "
         "o el confeti). También te pones gafas, un libro que flota frente a ti o vendas de entrenar para acompañarlo: ya lo haces sola cuando estudia, lee o le toca "
         "entrenar. Con la música ya te mueves sin que te lo pidan. También te cambia de lado en la pantalla si le tapas algo, "
         "o te esconde. aparecer: vuelves, o te pones por encima de lo que tiene abierto («ponte por encima de esta pestaña», «no te veo»).",
         accion={"type": "string", "enum": ["bailar", "no_bailar", "quitarse_gorro", "ponerse_gorro", "ponerse_gafas", "leer_un_libro", "ponerse_vendas", "quitarse_accesorio", *SITIOS]}),
    _def(reconocer_voz, "aprender: le muestra frases en pantalla para que las lea y así conocer su voz, si lo pide. solo_a_mi: ignorar a las demás "
         "personas, la tele y las canciones. a_todos: atender también a otras, por ejemplo si te presenta a alguien que quiere hablar contigo. "
         "como_pronuncio: le muestra textos en español y en inglés para aprender cómo dice las cosas, si lo pide o se queja de que no le entiendes.",
         accion={"type": "string", "enum": ["aprender", "como_pronuncio", "solo_a_mi", "a_todos"]}),
    _def(abrir_configuracion, f"Abre una sección de la configuración de {sistema.NOMBRE}.",
         seccion={"type": "string", "enum": list(CONFIGURACION)}),
    _def(energia, "Bloquea, suspende, apaga o reinicia el PC, o cancela un apagado programado.",
         accion={"type": "string", "enum": ["bloquear", "suspender", "apagar", "reiniciar", "cancelar_apagado"]},
         minutos={"type": "integer", "description": "Espera antes de apagar o reiniciar; 0 para ya"}),
    _def(programas, "Los programas que tienes conectados para hacer más cosas. Sin nombre, dice cuáles hay y para qué sirven; con el nombre de "
         "uno, sus acciones y los datos que pide cada una. Míralo antes de decir que algo no lo puedes hacer.",
         programa="Nombre del programa, o vacío para ver cuáles hay"),
    _def(usar_programa, "Hace una acción con uno de los programas conectados. Mira antes sus acciones con programas, si todavía no las has visto en "
         "esta charla. Las rutas van completas.",
         programa="Nombre del programa", accion="Nombre exacto de la acción",
         datos='Los datos que pide, como un objeto JSON: {"archivo": "C:\\\\…"}; {} si no pide ninguno'),
    _def(ejecutar_comando,
         f"Ejecuta un comando de {sistema.CONSOLA}, hasta 60 segundos. Úsalo solo si ninguna otra "
         "herramienta sirve.",
         comando=f"Comando de {sistema.CONSOLA}",
         motivo="Qué hace y para qué, en una frase que entienda alguien sin conocimientos técnicos"),
]

FUNCIONES = {d["name"]: globals()[d["name"]] for d in DEFINICIONES}


def ejecutar(nombre: str, argumentos: dict) -> str | Imagen:
    antes = vuelta.ultimo()
    try:
        resultado = FUNCIONES[nombre](**argumentos)
        if nombre in SIN_VUELTA and vuelta.ultimo() is antes:
            vuelta.anotar(SIN_VUELTA[nombre], None)
        return resultado
    except OSError as e:
        raise Rechazada(f"El sistema no lo permitió: {e.strerror or e}")
