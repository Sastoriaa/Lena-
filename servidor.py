"""Une el oído, el cerebro, la voz y la interfaz. Solo acepta conexiones de este PC."""

import asyncio
import contextlib
import json
import logging
import re
import socket
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import psutil
import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

import acompana
import agenda
import aparte
import apuntes
import atajos
import avisos
import bajadas
import barra
import bordes
import cancion
import canciones
import caracter
import catalogo
import cerebro
import charlas
import clases
import club
import conectores
import cuaderno
import dia
import dictado
import dinero
import en_archivo
import en_mano
import encargos
import entrenar
import escritorio
import escucha
import fallos
import fechas
import gustos
import idiomas
import iniciativa
import juegos
import ligera
import mano
import memoria
import mensajes
import modos
import musica
import herramientas
import natural
import notificaciones
import nube
import pronuncia
import quiso
import quien
import ram
import reacciones
import reglas
import sentido
import sistema
import telegrama
import tiempos
import tono
import vgc
import vocabulario
import tocadiscos
import trabajos
import voz_alta
from comun import frente, programa
from herramientas import BASE, DATOS
from mensajes import CUENTALO
from oido import SONIDOS, Atencion, Oido, llama_a_alguien, separar_nombre, si_o_no
from voz import Voz
from reproductor import MUSICA
from tocadiscos import TOCADISCOS

# Lo que se le puede pedir que se ponga, y cómo se llama en acompana.py.
ACCESORIOS = {"ponerse_gafas": "gafas", "leer_un_libro": "libro", "ponerse_vendas": "vendas", "quitarse_accesorio": "nada"}
PUERTO = 8765
ENTRE_TOQUES = 6  # segundos entre un comentario y otro cuando la tocan
SEGUIDO = 3.0  # segundos: si sigue hablando tan pronto, es el resto de lo que venía diciendo
SEGUIDO_SUYO = 6.0  # y si se reconoce su voz
# Lo que dice mientras ella habla. Con lo primero solo la acompaña, y ella sigue; lo segundo es para que pare y lo tercero, para que oiga.
ACOMPANA = SONIDOS | set("aja claro ok okay si uy uff wow mira exacto verdad serio tal cual sip que chevere bien risas".split())
BASTA = set("ya listo suficiente shh sh callate silencio para".split())
ESPERA = set("espera esperate esperame perate pera momento momentico segundo un una oye ey".split())
INSISTE = 25  # segundos: dos «¿me escuchas?» en este rato son con ella, aunque no se le haya entendido el nombre
SIN_LEER = 90  # segundos sin leer nada, y se deja lo de aprender su voz
SIN_SEGUIR = 240  # y con un libro, que da para ir por agua
COMPLETA, LE_FALTA = 0.82, 2.5  # cuánto debe parecerse para dar por leída una frase, y lo que se le espera si no
LENTO = 22  # dibujos por segundo; lo normal son 30
BAJO_LO_HABITUAL = 24  # decibeles; más abajo es ruido del cuarto, ni siquiera un susurro
ORIGEN = f"http://127.0.0.1:{PUERTO}"
CSP = (f"default-src 'self'; connect-src 'self' blob: ws://127.0.0.1:{PUERTO}; img-src 'self' blob: data:; "
       "frame-ancestors 'none'")
AJUSTES = DATOS / "ajustes.json"


# Lo que tarda, y lo que dice si a los tantos segundos todavía no tiene qué contestar. Son cortas y siempre las mismas: su audio queda guardado.
LENTAS = {"consultar_apuntes", "consultar_medicina", "historia", "lectura", "pensar_vgc", "delegar", "buscar_web", "gmail", "calendario", "drive", "leer_archivo", "ver_pantalla", "resumen_del_dia"}
DEMORA, YA_VA = 2.5, {"es": "Déjame ver.", "en": "Let me see."}


@dataclass
class DeLejos:
    """Lo escribió desde el celular."""
    texto: str


@dataclass
class Pendiente:
    """Lo dejó dicho para cuando pasara algo, y ya pasó."""
    cuando: str
    que: str


def _suena(texto: str) -> list[str]:
    return re.findall(r"\w+", herramientas.normalizar(texto))


class Asistente:
    def __init__(self, ajustes: dict | None = None):
        self.ajustes = {"nombre": "Lena", "velocidad": 1.0, "microfono": True, "voz": "", "voz_cubre": "", "idioma": "es", "avisos": True,
                        "avisos_minutos": 30, "silencio_desde": 23, "silencio_hasta": 7, "correos_de": [],
                        "baila": True, "se_arregla": True, "gustos": True, "solo_dueno": True, "charlas": True,
                        "descanso_minutos": 90, "dictar": "ctrl", "inicia": True, "reacciona": True, "discreta": True, "fallos": True}
        self.voces: list[dict] = []  # las de la cuenta de Azure o ElevenLabs, si hay
        if ajustes is None:
            with contextlib.suppress(OSError, ValueError):
                self.ajustes |= json.loads(AJUSTES.read_text(encoding="utf-8"))
        else:
            self.ajustes |= ajustes
        self._otra_vuelta = time.monotonic() + 60  # cuándo mirar lo que los programas conectados hacen solos
        self._otra_lista = 0.0  # cuándo volver a intentar leer sus contactos de WhatsApp
        self.ventanas: set[WebSocket] = set()
        self.a_ventana = lambda orden: None  # la ventana de escritorio lo reemplaza
        self.barra = barra.Barra(self._al_pedir_en_la_barra)  # su botón en Norbanner; la abre la ventana de escritorio
        self.ocupada = self.hablando = self.conectando = False
        self.pedidos: asyncio.Queue = asyncio.Queue()
        self.ciclo = asyncio.new_event_loop()  # hasta que empiece a trabajar
        self.ciclo.close()
        self.voz = Voz(self.enviar)
        self.costumbre = tono.Costumbre(DATOS / "tono.json")  # solo números, de lo que se le dice a ella
        self.atencion = Atencion("", self._piso)
        self.dueno = quien.Quien()
        self.pausada = 0.0  # desde cuándo está callada a media frase, porque le hablaron encima
        self.clase: dict | None = None  # mientras aprende su voz
        self.lector: voz_alta.Lector | None = None  # mientras le lee un libro
        self.tramo: tuple[int, list[list[str]]] = (0, [])  # lo que tiene del libro en pantalla, y en qué palabra empieza
        self._tarea_clase: asyncio.Task | None = None
        self.grabacion: clases.Grabacion | None = None  # y mientras graba una de la universidad
        self.resumiendo = ""  # en qué va el resumen de una clase
        self.entrena: entrenar.Entrenamiento | None = None  # el del oído, con lo que le ha leído
        self.entrenando = ""
        self._tareas: set[asyncio.Task] = set()
        self.recien_prendido = False  # se abrió sola con el PC, que puede no tener internet todavía
        self.extranos: list[float] = []  # cuándo la llamó alguien que no parece su dueño
        self.oido = Oido(self._al_oir, lambda: self.ocupada or self.hablando, self._al_fallar_oido, self._piso, self._atenta,
                         self.dueno, lambda: self.hablando and not self.pausada, self._al_interrumpir, self._al_extrano, self._al_microfono,
                         self._sigue_hablando, cuaderno.en_eso)
        self.voz.espera = lambda: self.oido.le_habla and self.oido.activo.is_set()
        self.atencion.contando = cuaderno.en_eso
        self.atencion.pregunto = lambda: bool(self.charla.permisos)
        self.sin_microfono = False  # y no ha quitado el aviso
        canciones.OIDO = quiso.OIDO = self.oido
        self.dijo = ""  # lo último que contestó
        self.pregunto = -INSISTE  # cuándo dijo «¿me escuchas?» sin que se le oyera el nombre
        self.ultima: tuple[str, float, float] | None = None  # lo último que le pidieron de viva voz, cuándo terminó y a qué volumen
        self.hablando_desde = 0.0
        self.charla = cerebro.Conversacion(self._de_la_charla, self.ajustes["nombre"], False, idioma=self.ajustes["idioma"])
        self.proximo_toque = 0.0
        self.avisando = 0.0  # si suena un aviso y no una respuesta, cuándo darlo por terminado
        self.notificaciones = notificaciones.Lector()
        self.avisador = avisos.Avisador(self.ajustes, self.avisar, self._libre, lambda: self.charla.conectada and cerebro.CON_PLAN,  # Google llega con la cuenta de claude.ai
                                        self._situacion, self.estado, self.notificaciones.leer)
        self.avisador.quieto, self.avisador.asomar = escritorio.sin_tocar, self.asomar
        aparte.al_dejar = self._al_dejar_detras
        self.musica = musica.Oyente(self._al_ritmo, lambda: self.hablando)
        self.lleva = {"gorro": "", "cae": "", "cosa": ""}  # por ser una fecha especial, o por lo que él está haciendo
        self.sin_gorro: date | None = None     # el día en que le pidieron quitárselo
        herramientas.al_arreglarse = self._al_arreglarse
        herramientas.al_reconocer = self._al_reconocer
        herramientas.al_grabar, herramientas.al_resumir = self._al_grabar, self._al_resumir
        herramientas.al_oir_cancion = lambda: cancion.alrededor(self.oido)
        self.dictado = dictado.Dictado(self.oido, self._al_dictar, self._al_fallar_oido)
        self.dicta = False
        modos.al_cambiar = self._al_cambiar_estado
        juegos.al_cambiar = self._al_jugar
        vgc.al_cambiar = self._al_cambiar_partida
        self.reacciones = reacciones.Reacciones()
        self.bajadas = bajadas.Bajadas(herramientas.CARPETAS.get("Descargas", herramientas.CASA))
        self.cargando = False  # lleva en brazos lo que se está descargando
        gustos.OYENTE.seguimiento.al_empezar = self._al_empezar_cancion
        self.hablaron = -iniciativa.CALLADOS  # la última vez que le pidieron algo
        dia.google = lambda: (self.avisador.eventos, self.avisador.correos, self.avisador.revisado.startswith("Última"))
        dia.siempre = lambda: self.ajustes["correos_de"]
        agenda.eventos = lambda: self.avisador.eventos
        agenda.al_cambiar, agenda.al_mostrar = self._al_cambiar_agenda, self._al_mostrar_dia
        self.avisador.propios = [agenda.por_avisar, dinero.por_avisar]
        self.dieta = ligera.Dieta(self.oido)
        self.zen = ram.Vigia()
        self.vigia = reglas.Vigia()
        reglas.correos, reglas.con_google, self.avisador.espera_correo = lambda: self.avisador.correos, self.avisador.conectada, reglas.por_correo
        self.encargos = encargos.Encargos(self.estado, self._termino_encargo, lambda: self.charla.cli)
        herramientas.al_encargar = self._al_encargar
        self.telegrama = telegrama.Telegrama(self._al_llegar, self._al_responder, self._al_cambiar_estado)
        herramientas.al_mandar = self.telegrama.mandar
        self.remota: list[str] | None = None  # lo que va contestando a lo que llegó del celular
        self.espera_algo = False  # ya hay quien diga «déjame ver» si esto se alarga
        self.mira_dia = date.today()  # el que está abierto en «Mi día»
        self._aplicar()

    def _aplicar(self) -> None:
        self.atencion.nombre = self.oido.nombre = self.ajustes["nombre"]
        self.oido.solo_dueno = self.ajustes["solo_dueno"]
        aparte.activo = self.ajustes["discreta"]
        charlas.guardar = self.ajustes["charlas"]
        fallos.activo = self.ajustes["fallos"]
        self.dictado.tecla = self.ajustes["dictar"] if self.ajustes["dictar"] in mano.DICTAR else ""
        self.voz.velocidad = self.ajustes["velocidad"]
        self.voz.elegida, self.voz.idioma, self.voz.cubre = self.ajustes["voz"], self.ajustes["idioma"], self.ajustes["voz_cubre"]
        (self.oido.activo.set if self.ajustes["microfono"] else self.oido.activo.clear)()
        (self.musica.activo.set if self.ajustes["baila"] else self.musica.activo.clear)()
        (gustos.OYENTE.activo.set if self.ajustes["gustos"] else gustos.OYENTE.activo.clear)()

    # ---------- Hacia la interfaz ----------

    async def enviar(self, mensaje: dict) -> None:
        for ws in list(self.ventanas):
            try:
                await ws.send_json(mensaje)
            except (WebSocketDisconnect, RuntimeError):
                self.ventanas.discard(ws)

    async def estado(self) -> None:
        await self.enviar({
            "tipo": "estado", "ocupada": self.ocupada, "conectada": self.charla.conectada, "con_plan": cerebro.CON_PLAN,
            "conectando": self.conectando, "turno": self.voz.turno,
            "atenta": max(0, self._oye_hasta() - time.monotonic()), "ajustes": self.ajustes,
            "pronuncia": {"faltan": len(pronuncia.faltan()), "de": sum(map(len, pronuncia.TEXTOS.values())), "sabe": bool(pronuncia._leer()["leidas"])}, "lecturas": voz_alta.segundos(),
            "entrena": {"puede": entrenar.se_puede(), "ahora": bool(self.entrena), "suyo": escucha.cual() == escucha.SUYA, "minimo": entrenar.MINIMO, "ultimo": entrenar.ultimo()},
            "conoce_voz": self.dueno.la_conoce, "puede_conocerla": self.dueno.lista,
            "voces": self._voces(), "clave_voz": nube.CLAVE.exists() or nube.CLAVE_FISH.exists(),
            "tocadiscos": {"hace_falta": not MUSICA.sirve(), "puede": tocadiscos.se_puede(), "cuenta": TOCADISCOS.con_cuenta(), "donde": MUSICA.nombre, "suya": MUSICA.con_cuenta(), "entrando": TOCADISCOS.entrando},
            "prepara": self.voz.faltan > 0,
            "revisado": self.avisador.revisado, "lleva": self.lleva, "carga": self.cargando, "fichas": self._fichas(), "telegram": self.telegrama.para_ajustes(),
            "dicta": self.dicta, "puede_dictar": bool(mano.DICTAR),
        })

    def _fichas(self) -> list[dict]:
        """Lo que está en marcha y conviene tener a la vista. Con la equis se termina."""
        fichas = []
        if self.sin_microfono and self.ajustes["microfono"]:
            fichas.append({"id": "microfono", "texto": "No te oigo: falta el micrófono", "quitar": "Quitar el aviso"})
        if m := modos.activo:
            hasta = f" hasta las {datetime.fromtimestamp(m['hasta']):%H:%M}" if m["hasta"] else ""
            fichas.append({"id": "modo", "texto": f"Modo {m['nombre']}{hasta}", "quitar": "Salir del modo"})
        if juego := juegos.ficha():
            fichas.append({"id": "juego", "texto": juego, "quitar": "Terminar el juego"})
        if partida := vgc.ficha():
            fichas.append({"id": "vgc", "texto": partida, "quitar": "Dejar de mirar la partida"})
        if g := self.grabacion:
            fichas.append({"id": "clase", "texto": "Grabación en pausa" if g.pausada else f"Grabando la clase · {g.minutos()} min",
                           "quitar": "Terminar y resumir", "viva": not g.pausada})
        if self.resumiendo:
            fichas.append({"id": "resumen", "texto": self.resumiendo})
        if encargo := self.encargos.ficha():
            fichas.append({"id": "encargo", "texto": encargo, "quitar": "Cancelar el encargo"})
        if self.entrena:
            fichas.append({"id": "entrena", "texto": self.entrenando, "quitar": "Parar el entrenamiento"})
        return fichas

    async def quitar_ficha(self, cual: str) -> None:
        if cual == "microfono":
            self.sin_microfono = False
        elif cual == "modo":
            await asyncio.to_thread(modos.salir)
        elif cual == "juego":
            juegos.dejar()
            self.charla.hecho = [*self.charla.hecho[-4:], "cerró el juego que tenían"]
        elif cual == "vgc":
            await asyncio.to_thread(vgc.dejar)
        elif cual == "entrena" and self.entrena:
            await asyncio.to_thread(self.entrena.cancelar)
        elif cual == "encargo":
            with contextlib.suppress(herramientas.Rechazada):
                self.encargos.cancelar()
        elif cual == "clase" and self.grabacion:
            await asyncio.to_thread(self._al_grabar, "terminar", "", "")

    def _situacion(self) -> dict:
        """Mientras graba una clase se porta como en una llamada: callada."""
        delante = frente()
        return escritorio.situacion() | {"inmerso": bool(delante) and bordes.manda(delante)} | ({"en_llamada": True} if self.grabacion else {})

    async def _esperar_hueco(self, hasta: float = 600) -> dict:
        """Aguarda a que haga una pausa, para no hablarle mientras escribe. Da cómo está el PC."""
        limite = time.monotonic() + hasta
        while not self._libre() or not self.avisador.hay_hueco(s := await asyncio.to_thread(self._situacion)) and time.monotonic() < limite:
            await asyncio.sleep(1)
        return s

    def tomar(self, rutas: list[Path], texto: str) -> None:
        """Desde la ventana: le soltaron algo encima."""
        if not self.ciclo.is_closed():
            asyncio.run_coroutine_threadsafe(self._tomar(rutas, texto), self.ciclo)

    async def _tomar(self, rutas: list[Path], texto: str) -> None:
        def permitidas() -> list[Path]:
            buenas = []
            for r in rutas:
                with contextlib.suppress(herramientas.Rechazada, OSError):
                    buenas.append(herramientas.ruta_permitida(str(r)))
            return buenas
        buenas = await asyncio.to_thread(permitidas)
        if not buenas and not texto.strip():
            await self.asomar("Eso no lo puedo tocar: es privado, o está fuera de tu carpeta personal.")
            return
        que = en_mano.tomar(buenas, texto)
        if not self.ocupada:
            self.atencion.atender()  # lo que diga ahora es para ella
        await self.enviar({"tipo": "toma", "texto": f"Ya tengo {que}. ¿Qué hago?"})

    async def asomar(self, texto: str) -> None:
        """Unas palabras en pantalla, sin voz ni sonido."""
        await self.enviar({"tipo": "gesto", "cual": "", "texto": idiomas.sin_marcas(texto)})

    def _al_dejar_detras(self, que: str) -> None:
        """Desde el hilo de las herramientas. Quedó abierto donde no se ve: hay que decirlo."""
        if not self.ciclo.is_closed():
            asyncio.run_coroutine_threadsafe(self.enviar({"tipo": "quedo", "texto": f"Abrí {que}, detrás. Di «muéstramelo» y lo traigo."}), self.ciclo)

    def _al_cambiar_estado(self) -> None:
        """Desde cualquier hilo: que la ventana muestre lo nuevo."""
        if not self.ciclo.is_closed():
            asyncio.run_coroutine_threadsafe(self.estado(), self.ciclo)

    # ---------- El panel «Mi día» ----------

    async def ver_dia(self, dia: date, abrir: bool = False) -> None:
        self.mira_dia = dia
        datos = await asyncio.to_thread(agenda.para_la_ventana, dia)
        await self.enviar({"tipo": "dia", **datos, "gastos": await asyncio.to_thread(dinero.para_la_ventana, dia), "abrir": abrir})

    def _al_cambiar_agenda(self) -> None:
        if not self.ciclo.is_closed():
            asyncio.run_coroutine_threadsafe(self.ver_dia(self.mira_dia), self.ciclo)

    def _al_mostrar_dia(self, dia: date) -> None:
        if not self.ciclo.is_closed():
            asyncio.run_coroutine_threadsafe(self.ver_dia(dia, True), self.ciclo)

    async def cambiar_dia(self, m: dict) -> None:
        """Lo que toca en el panel."""
        orden, n = m.get("orden"), m.get("n") if isinstance(m.get("n"), int) else 0
        try:
            if orden == "marcar":
                await asyncio.to_thread(agenda.marcar, n, m.get("hecha") is True)
            elif orden == "quitar_bloque":
                await asyncio.to_thread(agenda.quitar_bloque, n, self.mira_dia)
            elif orden == "agregar" and str(m.get("que", "")).strip():
                await asyncio.to_thread(agenda.tareas, "agregar", [str(m["que"])[:150]], str(self.mira_dia))
            else:
                await self.ver_dia(date.today() if orden == "hoy" else min(max(self.mira_dia + timedelta(days=max(-1, min(1, n))),
                                                                              date.today() - timedelta(days=60)), date.today() + timedelta(days=60)))
        except herramientas.Rechazada as e:
            await self.enviar({"tipo": "error", "texto": str(e)})

    def _voces(self) -> list[dict]:
        return natural.disponibles() + nube.voces_fish() + self.voces

    def decir(self, frase: str) -> str:
        return idiomas.decir(frase, self.ajustes["idioma"])

    async def _de_la_charla(self, m: dict) -> None:
        if self.remota is not None:
            await self._contestar_lejos(m)
            return
        if m["tipo"] == "texto" and re.search(r"\w", m["texto"]):
            tiempos.marca("piensa")
        elif m["tipo"] == "accion" and m.get("nombre") in LENTAS and m.get("estado") in ("en_curso", "hecha") and self.ocupada and not self.dijo.strip() and not self.espera_algo:
            self.espera_algo = True
            tarea = asyncio.create_task(self._ya_va(self.voz.turno))
            self._tareas.add(tarea)
            tarea.add_done_callback(self._tareas.discard)
        if m.get("nombre") in cerebro.OTRA_VOZ:
            self.voz.reservar()
        elif m["tipo"] == "accion" and m.get("nombre") in herramientas.EVIDENTES:
            self.voz.otra_cosa()
        if m["tipo"] in ("texto", "error"):
            if self.charla.cortada:
                return
            if m["tipo"] == "texto":
                self.voz.recibir(m["texto"], m.get("animo", ""))
            else:
                self.voz.recibir(self.decir(m["texto"]), "triste")
        elif m["tipo"] == "permiso":
            self.a_ventana("avisar:" + m["titulo"])
            self.voz.recibir(self.decir(f"{m['titulo']}, ¿lo hago?") + " ")
        elif m.get("cambio") and m.get("nombre") == "calendario":
            self.avisador.revisar_pronto()
        if m["tipo"] == "texto":
            self.dijo = (self.dijo + m["texto"])[-300:]
        if m["tipo"] == "texto" and self.ajustes["idioma"] == "en":
            m = {**m, "texto": idiomas.sin_marcas(m["texto"])}
        await self.enviar(m)

    async def _ya_va(self, turno: int) -> None:
        """Un silencio largo parece que no hubiera oído."""
        await asyncio.sleep(max(0.0, self.hablaron + DEMORA - time.monotonic()))
        if self.espera_algo and self.ocupada and turno == self.voz.turno and not self.dijo.strip() and not self.charla.permisos and not self.charla.sola:
            self.voz.encolar(YA_VA[self.ajustes["idioma"]])

    # ---------- Desde el celular ----------

    def _al_llegar(self, texto: str, voz: bytes | None, archivo: tuple[str, bytes] | None) -> None:
        """Desde el hilo de Telegram. Lo que falle aquí se lo cuenta él mismo, por escrito."""
        if voz is not None:
            hasta = time.monotonic() + 60
            while not self.oido.listo():
                if time.monotonic() > hasta:
                    raise herramientas.Rechazada("Todavía se está preparando mi oído. Escríbemelo, o manda la nota otra vez en un momento.")
                time.sleep(1)
            texto = self.oido.pasar_a_texto(telegrama.oir(voz)).strip()
            if not texto:
                raise herramientas.Rechazada("No entendí nada en esa nota de voz. ¿Me la mandas otra vez?")
            self.telegrama.escribir(f"Oí: «{texto}»")
        if archivo:
            nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(archivo[0]).name).strip(" .")[:120] or "archivo"
            ruta = trabajos.libre(herramientas.CARPETAS.get("Descargas", herramientas.CASA) / nombre)
            ruta.write_bytes(archivo[1])
            en_mano.tomar([ruta], "")
            if not texto:
                self.telegrama.escribir(f"Lo guardé en Descargas: {ruta.name}. ¿Qué hago con él?")
                return
        texto = separar_nombre(texto, self.ajustes["nombre"]) or texto
        if not self.ciclo.is_closed():
            self.ciclo.call_soon_threadsafe(self.pedidos.put_nowait, DeLejos(texto))

    def _al_responder(self, id_: str, si: bool) -> None:
        """Tocó Sí o No en el celular."""
        if not self.ciclo.is_closed():
            self.ciclo.call_soon_threadsafe(self.charla.resolver_permiso, id_, si)

    async def _escribirle(self, texto: str, botones: list[tuple[str, str]] = ()) -> None:
        try:
            await asyncio.to_thread(self.telegrama.escribir, texto, botones)
        except (herramientas.Rechazada, OSError) as e:
            logging.warning("Telegram: %s", e)

    async def _contestar_lejos(self, m: dict) -> None:
        """Lo que dice va al celular, y no se oye en el PC: puede haber otra persona delante."""
        if m["tipo"] in ("texto", "error"):
            if not self.charla.cortada:
                self.remota.append(m["texto"] if m["tipo"] == "texto" else f"\n{m['texto']}")
            return
        await self.enviar(m)
        if m["tipo"] == "permiso":
            pregunta = "\n".join(str(m[k]) for k in ("titulo", "motivo", "detalle") if m.get(k))
            await self._escribirle(f"¿Lo hago?\n{pregunta}", [("Sí", f"si:{m['id']}"), ("No", f"no:{m['id']}")])

    async def _atender_de_lejos(self, texto: str) -> None:
        async def escribiendo() -> None:
            while True:
                await asyncio.to_thread(self.telegrama.pensando)
                await asyncio.sleep(5)
        self.remota, senal = [], asyncio.create_task(escribiendo())
        try:
            await self.charla.responder(texto, suya=True, remoto=True)
        except Exception:
            logging.exception("Fallo al responder al celular")
            self.remota.append("Algo falló por dentro. Prueba otra vez.")
        finally:
            senal.cancel()
            dicho, self.remota = idiomas.sin_marcas("".join(self.remota)).strip(), None
        if self.charla.cortada:
            dicho = "Me interrumpieron en el PC y no terminé. Mándamelo otra vez."
        await self._escribirle(dicho if re.search(r"\w", dicho) else "Listo.")

    async def cambiar_telegram(self, orden: str, clave: str = "") -> None:
        """La clave nunca vuelve a la interfaz ni al registro."""
        try:
            if orden == "conectar":
                await asyncio.to_thread(self.telegrama.conectar, clave)
            elif orden == "codigo":
                self.telegrama.otro_codigo()
            elif orden == "desconectar":
                await asyncio.to_thread(self.telegrama.desconectar)
        except (herramientas.Rechazada, OSError) as e:
            self.telegrama.fallo = str(e)
        await self.estado()

    # ---------- Encargos largos y órdenes para después ----------

    def _al_encargar(self, accion: str, que: str) -> str:
        """Desde el hilo de las herramientas."""
        async def hacer() -> str:
            if accion == "empezar":
                return self.encargos.empezar(que, self.charla.remoto)
            return self.encargos.cancelar() if accion == "cancelar" else self.encargos.ver()
        return asyncio.run_coroutine_threadsafe(hacer(), self.ciclo).result(10)

    async def _termino_encargo(self, e: encargos.Encargo, dice: str, archivo: Path | None) -> None:
        self._en_marcha(self._contar_encargo(e, dice, archivo))  # aparte: esperar una pausa no detiene al que sigue en la fila

    async def _contar_encargo(self, e: encargos.Encargo, dice: str, archivo: Path | None) -> None:
        # A la charla solo pasa el archivo: lo que encontró salió de internet, y si lo quiere comentar, lo lee de ahí.
        if archivo:
            en_mano.bajaron([archivo])
            contexto = f"terminó el encargo «{e.que}» y lo dejó en {archivo}"
        elif e.hecho:
            contexto = f"terminó el encargo «{e.que}»"
        else:
            contexto = f"no pudo terminar el encargo «{e.que}»"
        if e.remoto and self.telegrama.lista():
            self.charla.hecho = [*self.charla.hecho[-4:], contexto]
            await self._escribirle(f"Terminé lo que me encargaste. {dice}" if archivo or e.hecho else f"No pude con «{e.corto()}». {dice}")
            if archivo:
                try:
                    await asyncio.to_thread(self.telegrama.mandar, [archivo])
                except herramientas.Rechazada as x:
                    await self._escribirle(str(x))
            return
        texto = f"Terminé lo que me encargaste. {dice} Di «ábrelo» y te lo muestro." if archivo else f"Listo lo que me encargaste. {dice}" if e.hecho else f"No pude terminar lo que me encargaste. {dice}"
        await self._contar(avisos.Aviso("encargo", texto, contexto, archivo.name if archivo else e.corto(), privado=e.leyo_lo_suyo))

    async def _contar(self, aviso: avisos.Aviso) -> None:
        s = await self._esperar_hueco()
        await self.avisar(aviso, not (s["en_llamada"] or s["presentando"] or self.avisador.en_silencio(datetime.now())))

    async def _cumplir(self, r: dict) -> None:
        """Pasó lo que esperaba una de sus órdenes."""
        cuando = reglas.cuando(r)
        if r["tipo"] == "recordar":
            await self._contar(avisos.Aviso("regla", f"Me pediste recordarte esto: {r['que']}.", f"le recordó lo que había pedido para {cuando}: {r['que']}", tipo="pedido"))
        elif r["tarde"]:
            await self._contar(avisos.Aviso("regla", f"A las {datetime.fromisoformat(r['proxima']):%H:%M} me tocaba esto y el PC no estaba prendido: {r['que']}. Si todavía lo quieres, dímelo.",
                                            f"le contó que no hizo a tiempo «{r['que']}», y espera que diga si todavía lo quiere", tipo="pedido"))
        else:
            await self.asomar(f"Como me pediste: {r['que']}")
            self.pedidos.put_nowait(Pendiente(cuando, r["que"]))

    async def mostrar_cuentas(self) -> None:
        """Se miran al abrir Ajustes, y no en cada frase."""
        n, tarda = await asyncio.to_thread(lambda: (fallos.cuantos(), tiempos.resumen()))
        await self.enviar({"tipo": "cuentas", "fallos": n, "tarda": tarda})

    # ---------- Avisos por su cuenta ----------

    def _libre(self) -> bool:
        if self.avisando and time.monotonic() > self.avisando:  # la ventana nunca dijo que terminó
            self.avisando, self.hablando = 0.0, False
        return bool(self.ventanas) and not (self.dicta or self.oido.le_habla or self.ocupada or self.hablando or self.voz.faltan or self.charla.permisos or self.clase or self.lector or
                                            time.monotonic() < self.atencion.hasta)

    async def avisar(self, aviso: avisos.Aviso, en_voz: bool) -> None:
        visto = idiomas.sin_marcas(aviso.texto)
        await self.enviar({"tipo": "aviso", "texto": visto, "detalle": aviso.detalle, "en_voz": en_voz})
        self.barra.contar(visto)
        self.charla.hecho = [*self.charla.hecho[-4:], aviso.contexto]
        if not en_voz:
            self.a_ventana("aviso:" + visto)
            return
        if aviso.privado:
            self.voz.reservar()
        self._decir_sola(aviso.texto)
        self.voz.soltar()

    def _decir_sola(self, texto: str, animo: str = "normal") -> None:
        """Lo dice sin que le hayan hablado: al terminar no se queda esperando una respuesta."""
        self.avisando, self.hablando = time.monotonic() + 60, True  # así no se cuela otro mientras se prepara el audio
        self.voz.volumen = 1.0
        self.voz.encolar(texto, animo)

    async def tocar(self, gesto: str) -> None:
        """La tocaron en pantalla. El gesto ya se vio; aquí se decide si además dice algo: en voz alta o nada."""
        ahora = time.monotonic()
        if gesto not in caracter.TOQUES or ahora < self.proximo_toque or self.avisador.en_silencio(datetime.now()):
            return
        s = await asyncio.to_thread(self._situacion)
        if s["en_llamada"] or s["presentando"] or not self._libre():
            return
        self.proximo_toque = ahora + ENTRE_TOQUES
        frase = caracter.al_tocarla(gesto, self.ajustes["idioma"])
        await self.enviar({"tipo": "toque", "texto": frase})
        self._decir_sola(frase, caracter.ANIMO_DEL_TOQUE[gesto])

    # ---------- Música y fechas especiales ----------

    def _al_ritmo(self, periodo: float, hace: float) -> None:
        """Desde el hilo que oye la música. `hace` se cuenta hasta ahora mismo: la ventana lo recibe en milésimas."""
        if not self.ciclo.is_closed():
            asyncio.run_coroutine_threadsafe(
                self.enviar({"tipo": "musica", "periodo": round(periodo, 4), "hace": round(hace, 4)}), self.ciclo)

    def _al_arreglarse(self, accion: str) -> str:
        """Lo que le pidieron sobre su aspecto o su sitio. Llega desde el hilo de las herramientas."""
        if accion in herramientas.SITIOS:
            self.a_ventana("sitio:" + accion)
            return "Listo."
        if accion in ACCESORIOS:
            if not self.ajustes["se_arregla"]:
                raise herramientas.Rechazada("Está apagado en Ajustes, en «Arreglarse en fechas especiales y según lo que haces».")
            acompana.pedir(ACCESORIOS[accion])
            asyncio.run_coroutine_threadsafe(self.arreglar(), self.ciclo).result(5)
            return "Listo."
        if "gorro" in accion:
            self.sin_gorro = date.today() if accion == "quitarse_gorro" else None
            if not fechas.adornos(date.today())["lleva"]:
                raise herramientas.Rechazada("Hoy no es una fecha especial: no llevas nada puesto, ni tienes qué ponerte.")
            if accion == "ponerse_gorro" and not self.ajustes["se_arregla"]:
                raise herramientas.Rechazada("Está apagado en Ajustes, en «Arreglarse en fechas especiales y según lo que haces».")
            asyncio.run_coroutine_threadsafe(self.arreglar(), self.ciclo).result(5)
            return "Listo."
        self.musica.quieta = accion == "no_bailar"
        asyncio.run_coroutine_threadsafe(self.enviar({"tipo": "bailar", "si": accion == "bailar"}), self.ciclo)
        return "Listo." if accion == "bailar" else "Listo: esta música no la bailas. Con la próxima, sí."

    async def arreglar(self) -> None:
        """Se pone o se quita lo de la fecha y lo que le hace compañía, y se lo cuenta a la charla para que sepa lo que lleva encima."""
        hoy = date.today()
        lleva = dict(fechas.NADA)
        if self.ajustes["se_arregla"] and self.sin_gorro != hoy:
            lleva = await asyncio.to_thread(fechas.adornos, hoy)
        cosa = ""
        if self.ajustes["se_arregla"]:
            bloques = await asyncio.to_thread(agenda.plan, hoy)
            cosa = acompana.toca(bloques, datetime.now(), (modos.activo or {}).get("nombre", ""), (juegos.activo or {}).get("juego", ""))
        self.charla.lleva = " y ".join(x for x in (lleva["lleva"], acompana.COSAS.get(cosa, "")) if x)
        nuevo = {k: lleva[k] for k in ("gorro", "cae")} | {"cosa": cosa}
        if nuevo != self.lleva:
            self.lleva = nuevo
            await self.estado()

    async def felicitar(self, ahora: datetime) -> None:
        """Una vez por fecha, cuando hay alguien delante y no interrumpe nada."""
        if not self.ajustes["se_arregla"] or not self._libre() or modos.sin_avisos():
            return
        toca = await asyncio.to_thread(fechas.felicitacion, ahora, self.ajustes["idioma"])
        if not toca or not await asyncio.to_thread(avisos.puede_dar, toca[0], ahora):
            return
        en_voz = not self.avisador.en_silencio(ahora)
        if not en_voz and not (ahora.month == ahora.day == 1 and ahora.hour == 0):  # la medianoche del 1, aunque sea sin voz
            return
        s = await asyncio.to_thread(self._situacion)
        if s["en_llamada"] or s["presentando"] or s["sin_tocar"] > 30 or not self.avisador.hay_hueco(s) or not self._libre():
            return
        clave, frase, animo = toca
        await asyncio.to_thread(avisos.anotar_dado, clave, ahora)
        self.charla.hecho = [*self.charla.hecho[-4:], f"Ya le dijiste «{frase}»"]
        await self.enviar({"tipo": "felicitar", "texto": frase, "en_voz": en_voz})
        if en_voz:
            self._decir_sola(frase, animo)

    # ---------- Más viva: empieza la conversación, juega y reacciona ----------

    async def empezar_charla(self, ahora: datetime) -> None:
        """Si tiene algo que decir y es buen momento. Va por la misma cola que los pedidos, y después se le puede contestar."""
        if not (self.ajustes["inicia"] and self.charla.conectada and self._libre() and self.pedidos.empty()) or modos.sin_avisos() or juegos.activo or vgc.en_partida() \
                or self.avisador.en_silencio(ahora) or time.monotonic() - self.hablaron < iniciativa.CALLADOS:
            return
        sentado = self.avisador.descanso.desde
        if not sentado or (ahora - sentado).total_seconds() < iniciativa.LLEVA or not await asyncio.to_thread(iniciativa.puede, ahora) \
                or await asyncio.to_thread(avisos.en_pausa, ahora):
            return
        s = await asyncio.to_thread(self._situacion)
        if s["en_llamada"] or s["presentando"] or not iniciativa.PAUSA[0] <= s["sin_tocar"] <= iniciativa.PAUSA[1]:
            return
        tema = await asyncio.to_thread(iniciativa.tema, ahora)
        # Con música sí; con un video o una clase, no.
        if not tema or not gustos.OYENTE.hay_musica() and await asyncio.to_thread(cancion.suena_el_pc) or not self._libre():
            return
        await asyncio.to_thread(iniciativa.anotar, tema, ahora)
        self.voz.volumen = 1.0
        self.pedidos.put_nowait(tema)

    async def _lanzamientos(self) -> None:
        while True:
            await asyncio.sleep(600)
            try:
                if self.ajustes["inicia"] and self.ajustes["gustos"]:
                    await asyncio.to_thread(iniciativa.mirar_lanzamientos, date.today())
            except Exception:
                logging.exception("Lanzamientos")
            await asyncio.sleep(3000)

    def _al_jugar(self) -> None:
        self.atencion.jugando = juegos.activo is not None or vgc.en_partida()
        self._al_cambiar_estado()

    def _al_cambiar_partida(self, que: str) -> None:
        """Desde el hilo que mira Showdown. Cada turno le abre el oído un rato: para pensar con ella no hay que nombrarla."""
        self._al_jugar()
        if que in ("empieza", "fin", "deja"):
            vocabulario.por_ahora(vgc.palabras())
        if que in ("turno", "empieza"):
            self.atencion.atender()
        elif que == "fin" and (nota := vgc.al_terminar()) and not self.ciclo.is_closed():
            self.ciclo.call_soon_threadsafe(self.pedidos.put_nowait, iniciativa.Tema("vgc", nota))

    async def reaccionar(self, r: reacciones.Reaccion) -> None:
        """Un gesto y, si acaso, unas palabras en pantalla. Nunca en voz alta."""
        texto = r.texto
        if texto:
            s = await asyncio.to_thread(self._situacion)
            texto = "" if s["en_llamada"] or s["presentando"] else texto
        await self.enviar({"tipo": "gesto", "cual": r.gesto, "texto": texto})

    def _al_empezar_cancion(self, titulo: str, artista: str) -> None:
        """Desde el hilo que mira qué suena."""
        if self.ajustes["reacciona"] and not (self.ocupada or self.hablando or modos.sin_avisos() or self.ciclo.is_closed()) \
                and (r := self.reacciones.cancion(titulo, artista)):
            asyncio.run_coroutine_threadsafe(self.reaccionar(r), self.ciclo)

    def _mirar_pc(self) -> reacciones.Reaccion | None:
        delante = frente()
        return self.reacciones.pc(programa(delante), bordes.juego(delante), escritorio.sin_tocar(), datetime.now(), time.monotonic())

    async def _mirar_bajadas(self) -> bool:
        """Dice si acaba de terminar alguna."""
        bajando, listas = await asyncio.to_thread(self.bajadas.mirar, time.monotonic())
        bajando &= self.ajustes["reacciona"]
        if bajando != self.cargando:
            self.cargando = bajando
            await self.estado()
        if not listas:
            return False
        en_mano.bajaron(listas)
        if not self.ajustes["reacciona"]:
            return True
        s = await asyncio.to_thread(self._situacion)
        if not (s["en_llamada"] or s["presentando"] or s["inmerso"]):
            que = listas[0].name if len(listas) == 1 else f"{listas[0].name} y {len(listas) - 1} más"
            await self.enviar({"tipo": "gesto", "cual": "contenta", "texto": f"Ya bajó {que}. Di «ábrelo» y te lo abro."})
        return True

    def _leer_contactos(self) -> bool:
        """Una vez por semana, mientras no está en el PC. Cierto si lo intentó."""
        if escritorio.sin_tocar() < 180 or self.ocupada or self.hablando or not mensajes.toca_leer_la_lista():
            return False
        mensajes.leer_lista()
        return True

    def _comparar_lo_nuevo(self) -> None:
        """Prepara lo nuevo de sus charlas y apuntes para buscarlo por significado: de a poco, o más si no está en el PC."""
        try:
            sentido.al_dia("charlas", charlas.textos(), 40)
            sentido.al_dia("apuntes", apuntes.textos(), 200 if escritorio.sin_tocar() > 180 else 40)
            sentido.descansar()
        except Exception:
            logging.exception("Búsqueda por significado")

    async def _vivir(self) -> None:
        while True:
            await asyncio.sleep(5)
            try:  # aparte: si falla algo de lo otro, sus órdenes se cumplen igual
                await asyncio.to_thread(self.dieta.mirar, self.ajustes["voz"])
                bajo = await self._mirar_bajadas() if self.ajustes["reacciona"] or await asyncio.to_thread(reglas.por_descarga) else False
                for r in await asyncio.to_thread(self.vigia.mirar, escritorio.sin_tocar(), bajo):
                    self._en_marcha(self._cumplir(r))
                for r in await asyncio.to_thread(conectores.recados):
                    if r["archivo"]:
                        en_mano.bajaron([Path(r["archivo"])])
                    self._en_marcha(self._contar(avisos.Aviso("recado", r["texto"], r["contexto"], privado=r["privado"])))
            except Exception:
                logging.exception("Órdenes para después")
            try:
                if not self.ocupada and self.pedidos.empty():
                    await self.charla.renovar()
                await asyncio.to_thread(TOCADISCOS.descansar)
                await asyncio.to_thread(MUSICA.cuidar)
                if time.monotonic() > self._otra_lista and await asyncio.to_thread(self._leer_contactos):
                    self._otra_lista = time.monotonic() + 3600
                if time.monotonic() > self._otra_vuelta and not (await asyncio.to_thread(self._situacion))["inmerso"]:
                    self._otra_vuelta = time.monotonic() + 300
                    threading.Thread(target=conectores.a_su_hora, kwargs={"sin_tocar": escritorio.sin_tocar()}, name="a su hora", daemon=True).start()
                    threading.Thread(target=self._comparar_lo_nuevo, name="por significado", daemon=True).start()
                if self.cargando and not self.ajustes["reacciona"]:  # lo apagó mientras bajaba algo
                    self.cargando = False
                    await self.estado()
                if self.ajustes["reacciona"] and self._libre() and not self.grabacion and not modos.sin_avisos() \
                        and (r := await asyncio.to_thread(self._mirar_pc)):
                    await self.reaccionar(r)
                if self.ajustes["reacciona"] and self._libre() and not self.grabacion and not modos.sin_avisos() and (gasta := await asyncio.to_thread(self.zen.mirar)) \
                        and not (await asyncio.to_thread(self._situacion))["inmerso"]:
                    self.zen.ofrecido()
                    self._en_marcha(self._contar(avisos.Aviso(
                        "zen", f"Zen ya gasta {gasta / 1024:.1f} gigas solo en gráficos. ¿Lo reinicio? Vuelve con tus pestañas.",
                        "le ofreció reiniciar Zen porque se infló en memoria; si acepta, usa memoria_ram con reiniciar_zen")))
            except Exception:
                logging.exception("Reacciones")
                await asyncio.sleep(300)

    # ---------- Clases de la universidad ----------

    def _al_grabar(self, accion: str, tema: str, fuente: str) -> str:
        """Llega desde el hilo de las herramientas."""
        g = self.grabacion
        if accion == "empezar":
            if g:
                raise herramientas.Rechazada("Ya estás grabando una clase. Termínala antes de empezar otra.")
            if not self.oido.listo():
                raise herramientas.Rechazada("Todavía se está preparando tu oído. Que lo pida otra vez en un momento.")
            if fuente not in ("pc", "microfono"):
                fuente = "pc" if cancion.suena_el_pc() else "microfono"
            if fuente == "microfono" and not self.ajustes["microfono"]:
                raise herramientas.Rechazada("El micrófono está apagado. Se enciende en tu menú, con clic derecho.")
            self.grabacion = clases.Grabacion(tema, fuente, self.oido, lambda: self.hablando)
            self.grabacion.empezar()
            self._al_cambiar_estado()
            return f"Estás grabando {'lo que suena en el PC' if fuente == 'pc' else 'por el micrófono'}. Para terminar se dice «termina la clase»."
        if not g:
            raise herramientas.Rechazada("No hay ninguna clase grabándose.")
        if accion in ("pausar", "seguir"):
            g.pausada = accion == "pausar"
            g.oyo = time.monotonic()
            self._al_cambiar_estado()
            return "Listo."
        self.grabacion = None
        archivo = g.terminar()
        self._al_cambiar_estado()
        if accion == "cancelar" or g.palabras < 30:
            if archivo.exists():
                sistema.a_la_papelera(archivo)
            return ("Listo, no guardé nada de esa clase." if accion == "cancelar" else "Paré, pero casi no se oyó nada, así que no hay qué resumir.") + CUENTALO
        self._en_marcha(self._resumir(archivo, g.tema))
        return "Listo, dejé de grabar. En un par de minutos te tengo el resumen." + CUENTALO

    def _al_resumir(self, grabacion: Path, tema: str) -> str:
        if self.resumiendo:
            raise herramientas.Rechazada("Ya estás con el resumen de otra clase. Cuando termines, que lo pida otra vez.")
        if not self.oido.listo():
            raise herramientas.Rechazada("Todavía se está preparando tu oído. Que lo pida otra vez en un momento.")
        self._en_marcha(self._resumir(grabacion, tema))
        return "Ya empecé. Una hora de grabación tarda unos diez minutos en pasar a texto; te aviso cuando esté." + CUENTALO

    async def _conocer_apps(self) -> None:
        with contextlib.suppress(herramientas.Rechazada):
            await asyncio.to_thread(herramientas.conocer_apps)
        await asyncio.to_thread(quiso.preparar)

    def _en_marcha(self, corrutina) -> None:
        async def lanzar() -> None:
            tarea = asyncio.create_task(corrutina)
            self._tareas.add(tarea)
            tarea.add_done_callback(self._tareas.discard)
        asyncio.run_coroutine_threadsafe(lanzar(), self.ciclo)

    async def _va(self, en_que: str) -> None:
        self.resumiendo = en_que
        await self.estado()

    async def _resumir(self, archivo: Path, tema: str) -> None:
        def avance(parte: float) -> None:
            asyncio.run_coroutine_threadsafe(self._va(f"Pasando la clase a texto · {parte:.0%}"), self.ciclo)
        de = f"la clase de {tema}" if tema else "la clase"
        cuando = datetime.fromtimestamp(archivo.stat().st_mtime)
        try:
            if archivo.suffix.lower() in clases.AUDIO:
                await self._va("Pasando la clase a texto…")
                archivo = await asyncio.to_thread(clases.pasar_a_texto, archivo, tema, self.oido, avance)
            await self._va("Resumiendo la clase…")
            texto = await cerebro.resumir_clase(await asyncio.to_thread(clases.leer, archivo), tema, idiomas.fecha(cuando), self.charla.cli)
            nombra, texto = "[PACIENTE]" in texto, texto.replace("[PACIENTE]", "").rstrip()
            salida = await asyncio.to_thread(clases.guardar_resumen, archivo, texto)
            borrala = " En la transcripción se nombra a un paciente: bórrala cuando ya no la necesites." if nombra else ""
            aviso = avisos.Aviso("clase", f"Ya quedó el resumen de {de}. Está en tus apuntes, y en Word en «{salida.parent.name}».{borrala}",
                                 f"terminó el resumen de {de} y lo agregó a sus apuntes; el archivo es {salida}", salida.name)
        except Exception as e:
            if not isinstance(e, herramientas.Rechazada):
                logging.exception("Resumen de clase")
            motivo = str(e) if isinstance(e, herramientas.Rechazada) else "Algo falló por dentro."
            guardada = " La transcripción sí quedó guardada: pídeme el resumen más tarde." if archivo.suffix == ".txt" else ""
            aviso = avisos.Aviso("clase", f"No pude resumir {de}. {motivo}{guardada}", f"no pudo resumir {de}: {motivo} Archivo: {archivo}")
        await self._va("")
        s = await self._esperar_hueco()
        await self.avisar(aviso, not (s["en_llamada"] or s["presentando"] or self.avisador.en_silencio(datetime.now())))

    async def _acabar_modo(self) -> None:
        nombre = await asyncio.to_thread(modos.salir)
        frase = f"That's the time you set for {idiomas.cita(nombre)} mode." if self.ajustes["idioma"] == "en" else f"Se cumplió el tiempo del modo {nombre}."
        self.charla.hecho = [*self.charla.hecho[-4:], f"terminó el modo {nombre}, por el tiempo que había pedido"]
        await self._esperar_hueco(60)
        await self.enviar({"tipo": "aviso", "texto": idiomas.sin_marcas(frase), "detalle": "", "en_voz": True})
        self._decir_sola(frase)

    async def _fechas(self) -> None:
        while True:
            try:
                await self.arreglar()
                if self.grabacion:
                    if self.grabacion.olvidada():
                        await asyncio.to_thread(self._al_grabar, "terminar", "", "")
                    await self.estado()
                if modos.vencido(time.time()) and self._libre():
                    await self._acabar_modo()
                if juegos.dejado():
                    juegos.dejar()
                await self.felicitar(datetime.now())
                await self.empezar_charla(datetime.now())
            except Exception:
                logging.exception("Fechas")
            await asyncio.sleep(15)

    # ---------- Trabajo ----------

    @staticmethod
    async def _con_internet(segundos: float = 90, cada: float = 2) -> bool:
        """Google y las voces se conectan una vez, al abrir: sin esperar al wifi, quedarían desconectados todo el día."""
        hasta = time.monotonic() + segundos
        while time.monotonic() < hasta:
            try:
                await asyncio.to_thread(lambda: socket.create_connection(("api.anthropic.com", 443), 3).close())
                return True
            except OSError:
                await asyncio.sleep(cada)
        logging.warning("Arranqué sin internet")
        return False

    async def trabajar(self) -> None:
        """Atiende los pedidos de uno en uno. El Agent SDK exige usarse siempre desde la misma tarea."""
        self.ciclo = asyncio.get_running_loop()
        voz = asyncio.create_task(self.voz.trabajar())
        avisar = asyncio.create_task(self.avisador.trabajar())
        aparte = [asyncio.create_task(c) for c in (self._fechas(), self._vivir(), self._lanzamientos())]
        self.oido.iniciar()
        entrenar.limpiar()
        TOCADISCOS.al_entrar = lambda: self._en_marcha(self._ya_entro())
        self.dictado.iniciar()
        self.musica.iniciar()
        gustos.OYENTE.iniciar()
        MUSICA.al_fallar = lambda cual: asyncio.run_coroutine_threadsafe(self._contar(avisos.Aviso("recado", *(
            (f"No pude ponerte {cual}: YouTube no la quiso dar y esa misma versión no está en otro lado. No puse otra.", f"le contó que {cual} no se pudo poner") if cual else
            ("YouTube está rechazando las canciones ahora mismo. Tu lista sigue ahí, y yo la vuelvo a probar sola, cada vez con más espera para que se le pase.", "le contó que YouTube está rechazando la música")))), self.ciclo)
        threading.Thread(target=en_archivo.mirar, daemon=True).start()
        threading.Thread(target=MUSICA.retomar, daemon=True).start()  # si ella se cerró mal, quedó sonando donde no se ve
        MUSICA.al_entrar = catalogo.al_dia  # trae sus listas y sus me gusta apenas entre
        self._musica_al_dia()
        if not self.ajustes["microfono"]:
            self.oido.activo.clear()
        if self.recien_prendido:
            await self._con_internet()
        self.charla.conectada = await asyncio.to_thread(cerebro.sesion_iniciada)
        await asyncio.to_thread(self.telegrama.iniciar)
        self._en_marcha(self._conocer_apps())
        if nube.CLAVE.exists():
            self._tarea_voces = asyncio.create_task(self.cargar_voces())
        try:
            await self.charla.preparar()
            while True:
                await self.estado()
                pedido = await self.pedidos.get()
                if pedido is None:  # conversación nueva: cambió el nombre, la sesión o lo pidió el usuario
                    await self.charla.cerrar()
                    self.charla = cerebro.Conversacion(
                        self._de_la_charla, self.ajustes["nombre"], self.charla.conectada, idioma=self.ajustes["idioma"])
                    await self.arreglar()
                    await self.charla.preparar()
                    continue
                self.ocupada, self.espera_algo = True, False
                await self.estado()
                try:
                    if isinstance(pedido, DeLejos):
                        await self._atender_de_lejos(pedido.texto)
                    elif isinstance(pedido, Pendiente):
                        self.voz.volumen, self.dijo, self.espera_algo = 1.0, "", True  # nadie está esperando una respuesta
                        await self.charla.cumplir(pedido.cuando, pedido.que)
                    elif isinstance(pedido, iniciativa.Tema):
                        if await self.charla.iniciar(pedido.nota):
                            await asyncio.to_thread(iniciativa.se_dijo, pedido)
                    else:
                        self.voz.empezar()
                        await self.charla.responder(*pedido)
                except Exception:
                    logging.exception("Fallo al responder")
                    await self._de_la_charla({"tipo": "error", "texto": "Algo falló por dentro."})
                if not self.charla.cortada:
                    self.voz.terminar()
                    tiempos.acabo()
                self.ocupada = False
                self.voz.soltar()
        finally:
            voz.cancel()
            avisar.cancel()
            for tarea in aparte:
                tarea.cancel()
            self.notificaciones.cerrar()
            await self.charla.cerrar()

    async def pedir(self, texto: str, como: str = "", sin_nombre: bool = False, otras: list[str] = (), sigue: str = "",
                    suya: bool | None = None, encima: bool = False, callo: float | None = None) -> None:
        """`como` describe el tono con que se dijo, si se salió de lo habitual. `sin_nombre`: siguió la conversación.

        `otras` son más formas en que se pudo oír, y `sigue`, lo que ya venía diciendo antes de una pausa. `suya`: si es la
        voz de su dueño, o None si no se sabe. `encima`: la interrumpió mientras hablaba. `callo`: cuándo
        terminó de hablar, para medir cuánto se le tarda.
        """
        await self.interrumpir()
        tiempos.empezar(callo)
        self.voz.volumen = 0.4 if como == "susurrando" else 1.0
        self.atencion.soltar()
        await self.enviar({"tipo": "usuario", "texto": texto})
        if gesto := reacciones.a_lo_dicho(texto, como):
            await self.enviar({"tipo": "gesto", "cual": gesto})
        self.dijo, self.hablaron = "", time.monotonic()
        self.pedidos.put_nowait((texto, como, sin_nombre, otras, sigue, suya, encima))
        self._preparando = asyncio.create_task(self.voz.preparar())

    async def interrumpir(self) -> None:
        self.voz.callar()
        self.hablando, self.avisando, self.pausada = False, 0.0, 0.0
        tiempos.descartar()
        await self.enviar({"tipo": "callar", "turno": self.voz.turno})
        quedan = []  # lo que escribió desde el celular y lo que dejó ordenado no es de esta charla: eso sigue en la fila
        while not self.pedidos.empty():
            if (p := self.pedidos.get_nowait()) is None or isinstance(p, (DeLejos, Pendiente)):
                quedan.append(p)
        for p in quedan:
            self.pedidos.put_nowait(p)
        if self.ocupada:
            await self.charla.interrumpir()

    # ---------- Oído ----------

    def _piso(self) -> float | None:
        habitual = self.costumbre.volumen()
        return None if habitual is None else habitual - BAJO_LO_HABITUAL

    def _oye_hasta(self) -> float:
        """Hasta cuándo se le puede seguir hablando sin nombrarla."""
        return self.atencion.hasta_suya if self.dueno.la_conoce else self.atencion.hasta

    def _atenta(self, cuando: float) -> bool:
        return cuando <= self._oye_hasta() or \
            self.ultima is not None and cuando - self.ultima[1] < (SEGUIDO_SUYO if self.dueno.la_conoce else SEGUIDO)

    def _sigue(self, texto: str, inicio: float, volumen: float | None, suya: bool | None = None) -> str:
        """Lo que venía diciendo, si esto es el resto de la misma idea tras una pausa. Si no, vacío."""
        # Si ya terminó con lo primero, por ejemplo poner una canción, lo que suena ahora puede ser la canción.
        if suya is False or not self.ultima or volumen is None or not (self.ocupada or self.hablando or self.voz.faltan) \
                or separar_nombre(texto, self.ajustes["nombre"]) is not None:
            return ""
        antes, fin, fuerte = self.ultima
        su_voz = self.hablando and inicio >= self.hablando_desde
        if su_voz or inicio - fin >= (SEGUIDO_SUYO if suya else SEGUIDO) or (volumen < fuerte - 8 and not suya) \
                or set(_suena(texto)) <= SONIDOS:
            return ""
        return antes

    def _al_oir(self, *oido) -> None:
        asyncio.run_coroutine_threadsafe(self.oir(*oido), self.ciclo)

    async def _en_llamada(self) -> bool:
        return (await asyncio.to_thread(self._situacion))["en_llamada"]

    def _al_fallar_oido(self, texto: str) -> None:
        asyncio.run_coroutine_threadsafe(self.enviar({"tipo": "error", "texto": texto}), self.ciclo)

    def _al_microfono(self, hay: bool) -> None:
        self.sin_microfono = not hay
        asyncio.run_coroutine_threadsafe(self.estado(), self.ciclo)
        if hay:
            asyncio.run_coroutine_threadsafe(self.enviar({"tipo": "quedo", "texto": "Ya te oigo."}), self.ciclo)

    # ---------- Cuando le hablan encima ----------

    def _al_interrumpir(self) -> None:
        self.pausada = time.monotonic()
        asyncio.run_coroutine_threadsafe(self._pausar(self.pausada), self.ciclo)

    async def _pausar(self, cual: float) -> None:
        await self.enviar({"tipo": "pausa"})
        await asyncio.sleep(25)  # si no se supo qué quería, sigue con lo suyo
        while self.oido.le_habla and self.pausada == cual:
            await asyncio.sleep(1)
        if self.pausada == cual:
            await self.seguir()

    def _sigue_hablando(self, texto: str, espera: float) -> None:
        """Lleva rato hablando e hizo una pausa: se le muestra que lo sigue oyendo, sin contestarle."""
        asyncio.run_coroutine_threadsafe(self.enviar({"tipo": "escuchando", "texto": texto[-160:], "espera": espera}), self.ciclo)

    async def seguir(self) -> None:
        self.pausada = 0.0
        await self.enviar({"tipo": "sigue"})

    def _acompana(self, texto: str) -> bool:
        """Un «ajá» o una risa: no quiere que se calle. Si lo último fue una pregunta, en cambio, la está contestando."""
        dicho = [p for p in _suena(texto) if not re.fullmatch(r"(?:j[aeiou]+)+j?", p)]
        pregunto = self.dijo.rstrip(' ."»').endswith("?") and not self.ocupada and not self.voz.faltan
        return not dicho or not pregunto and set(dicho) <= ACOMPANA

    def _al_dictar(self, si: bool) -> None:
        """Desde el hilo del dictado. Si estaba hablando, espera callada."""
        async def cambiar() -> None:
            self.dicta = si
            await self.enviar({"tipo": "pausa" if si else "sigue"})
            await self.estado()
        asyncio.run_coroutine_threadsafe(cambiar(), self.ciclo)

    def _al_extrano(self) -> None:
        asyncio.run_coroutine_threadsafe(self._extrano(), self.ciclo)

    async def _extrano(self) -> None:
        """Si le pasa a su dueño, que sepa por qué no le contesta. Una sola vez puede ser la tele."""
        ahora = time.monotonic()
        self.extranos = [t for t in self.extranos if ahora - t < 40] + [ahora]
        if len(self.extranos) >= 2:
            self.extranos = []
            await self.enviar({"tipo": "extrano", "texto": "Me llaman, pero no suena como tu voz. Si eras tú, enséñamela otra vez en Ajustes."})

    # ---------- Aprender su voz ----------

    async def aprender_voz(self, orden: str) -> None:
        if orden == "olvidar":
            await asyncio.to_thread(self.dueno.olvidar)
            await self.estado()
        elif orden == "cancelar":
            await self._cerrar_clase()
        elif orden == "empezar":
            falta = "Me falta el modelo que reconoce voces." if not self.dueno.lista else \
                "Enciende el micrófono y volvemos a empezar." if not self.ajustes["microfono"] else ""
            if falta:
                await self.enviar({"tipo": "clase", "error": falta})
                return
            await self.interrumpir()
            self.atencion.soltar()
            self.lector = self.oido.seguir = None
            self.clase = {"huellas": [], "leidas": [], "intentos": 0, "visto": 0.0}
            self.oido.leer = self._al_leer
            await self._mostrar_clase()

    # ---------- Aprender cómo pronuncia ----------

    async def aprender_pronunciacion(self, orden: str, grupo: str = "") -> None:
        if orden == "olvidar":
            await asyncio.to_thread(pronuncia.olvidar)
            await self.estado()
        elif orden == "empezar" and not (frases := pronuncia.textos(self._usa()).get(grupo)):  # primero escoge qué leer
            await self.enviar({"tipo": "clase", "pronuncia": True, "grupos": [{"nombre": g, "leidas": n, "de": de} for g, n, de in pronuncia.avance(self._usa())]})
        elif orden == "empezar":
            if not self.ajustes["microfono"] or not self.oido.listo():
                await self.enviar({"tipo": "clase", "error": "Enciende el micrófono y volvemos a empezar." if not self.ajustes["microfono"]
                                   else "Todavía estoy preparando el oído. Prueba en un momento."})
                return
            await self.interrumpir()
            self.atencion.soltar()
            # Sigue donde la dejó. Si ya las leyó todas, empieza otra vuelta: cada lectura afina.
            frases = pronuncia.faltan(grupo) or [(grupo, f) for f in frases]
            self.lector = self.oido.seguir = None
            self.clase = {"frases": frases, "van": 0, "leidas": 0, "intentos": 0, "cambiadas": {}, "oido": [], "visto": 0.0}
            self.oido.leer = self._al_pronunciar
            await self._mostrar_texto()
        elif self.clase and "frases" in self.clase:
            if orden == "saltar":
                await self._otra_frase()
            elif orden == "dejar":
                await self._fin_pronunciacion()

    @staticmethod
    def _usa() -> list[str]:
        """Los nombres que él dice: a quién oye, qué canciones y lo que le ha ido enseñando, contactos incluidos."""
        return [*gustos.nombres(), *vocabulario.aprendidas()]

    async def _mostrar_texto(self, nota: str = "") -> None:
        c = self.clase
        grupo, frase = c["frases"][c["van"]]
        c["visto"] = cual = time.monotonic()
        await self.enviar({"tipo": "clase", "pronuncia": True, "grupo": grupo, "n": c["van"] + 1, "de": len(c["frases"]), "frase": pronuncia.limpia(frase), "nota": nota})

        async def dejarla() -> None:
            await asyncio.sleep(SIN_LEER)
            if self.clase and self.clase["visto"] == cual:
                await self._fin_pronunciacion()
        self._tarea_clase = asyncio.create_task(dejarla())

    def _al_pronunciar(self, _texto: str, audio, _volumen: float | None) -> None:
        """Desde el hilo del oído. El audio termina aquí: solo siguen las palabras."""
        if quien.segundos_hablando(audio) >= quien.MINIMO:
            asyncio.run_coroutine_threadsafe(self._pronunciada(self.oido.como_suena(audio)), self.ciclo)

    async def _pronunciada(self, versiones: list[str]) -> None:
        if not (c := self.clase) or "frases" not in c:
            return
        van, frase = c["van"], c["frases"][c["van"]][1]
        c["oido"].append(versiones)
        # Si hizo una pausa a mitad de la frase, llega en pedazos: se juntan antes de comparar.
        versiones = [" ".join(p[min(i, len(p) - 1)] for p in c["oido"]) for i in range(max(map(len, c["oido"])))]
        bien = await asyncio.to_thread(lambda: max(pronuncia.parecido(frase, v) for v in versiones))
        if bien < COMPLETA:
            pedazos = len(c["oido"])
            await asyncio.sleep(LE_FALTA)
            if self.clase is not c or c["van"] != van or len(c["oido"]) != pedazos:
                return
        c["oido"] = []
        if bien < pronuncia.SUENA_A_ESO:
            c["intentos"] += 1
            if c["intentos"] < 2:  # la segunda vez se salta: aprender de lo que no se entendió sería peor
                await self._mostrar_texto("No la oí bien. Léela otra vez.")
                return
        else:
            c["leidas"] += 1
            c["cambiadas"] |= {n: o for n, o in await asyncio.to_thread(pronuncia.aprender_de, frase, versiones, vocabulario.todas()) if pronuncia._es_nombre(n) or n in pronuncia._INGLESAS}
        if self.clase is c:
            await self._otra_frase()

    async def _otra_frase(self) -> None:
        self.clase["van"] += 1
        self.clase["intentos"], self.clase["oido"] = 0, []
        await (self._mostrar_texto() if self.clase["van"] < len(self.clase["frases"]) else self._fin_pronunciacion())

    async def _fin_pronunciacion(self) -> None:
        c, self.clase, self.oido.leer = self.clase, None, None
        if not c["leidas"]:
            await self.enviar({"tipo": "clase", "cerrada": True})
        else:
            await self.enviar({"tipo": "clase", "fin": True, "pronuncia": True, "leidas": c["leidas"], "faltan": len(c["frases"]) - c["leidas"],
                               "habitos": pronuncia.habitos(), "fallas": [{"frase": n, "oyo": o} for n, o in c["cambiadas"].items()]})
        await self.estado()

    # ---------- El modo lectura ----------

    async def leer_en_voz_alta(self, orden: str, libro: str = "", desde: int | None = None) -> None:
        """Sin `libro`, le muestra cuáles hay. Con uno que no ha empezado, sus capítulos."""
        lector = self.lector
        if orden == "borrar":
            if self.entrena:
                self.entrena.cancelar()
            await asyncio.to_thread(voz_alta.borrar)
            await asyncio.to_thread(entrenar.limpiar)
            await self.estado()
        elif orden == "entrenar" and not self.entrena and not lector:
            self._en_marcha(self._entrenar())
        elif orden == "oido_de_antes" and not self.entrena:
            await asyncio.to_thread(entrenar.volver)
            await asyncio.to_thread(self.oido.cambiar)
            await self.estado()
        elif orden == "saltar" and lector:
            lector.saltar()
            await self._mostrar_libro()
        elif orden == "dejar" and lector:
            await self._fin_lectura()
        elif orden == "empezar" and not lector:
            if not self.ajustes["microfono"] or not self.oido.listo():
                await self._leyendo(error="Enciende el micrófono y volvemos a empezar." if not self.ajustes["microfono"]
                                    else "Todavía estoy preparando el oído. Prueba en un momento.")
                return
            if not libro:
                await self._leyendo(libros=await asyncio.to_thread(voz_alta.libros))
                return
            try:
                abierto = await asyncio.to_thread(lambda: voz_alta.abrir(herramientas._existente(libro)))
            except herramientas.Rechazada as e:
                await self._leyendo(error=str(e))
                return
            except Exception:
                logging.exception("No se pudo abrir el libro")
                await self._leyendo(error="No pude abrir ese libro.")
                return
            va = desde if desde is not None else await asyncio.to_thread(voz_alta.va_en, abierto.archivo)
            if va is None and len(abierto.capitulos) > 1:
                await self._leyendo(libro=libro, titulo=abierto.titulo, capitulos=[{"nombre": n, "desde": i} for n, i in abierto.capitulos])
                return
            await self.interrumpir()
            self.atencion.soltar()
            self.clase = self.oido.leer = None
            va = va if va is not None else abierto.capitulos[0][1] if abierto.capitulos else 0
            self.lector = voz_alta.Lector(abierto, min(max(0, va), len(abierto.palabras) - 1))
            self.oido.seguir = self._al_seguir
            await self._mostrar_libro()

    async def _entrenar(self) -> None:
        def contar(texto: str) -> None:
            self.entrenando = texto
            asyncio.run_coroutine_threadsafe(self.estado(), self.ciclo)
        self.entrena, self.entrenando = entrenar.Entrenamiento(contar, natural.muestra), "Preparando tus lecturas"
        await self.estado()
        try:
            r = await asyncio.to_thread(self.entrena.hacer)
            antes, despues = (round(100 * (1 - r[k])) for k in ("antes", "despues"))
            if r["mejoro"]:
                await asyncio.to_thread(self.oido.cambiar)
                texto = f"Terminé de entrenar mi oído con tu voz. De cada 100 palabras te entendía {antes}, y ahora {despues}."
            else:
                texto = "Terminé de entrenar, pero no te entendí mejor que antes, así que sigo con el oído de siempre. Con más lecturas lo intento otra vez."
        except herramientas.Rechazada as e:
            texto = str(e)
        except Exception:
            logging.exception("Entrenamiento del oído")
            texto = "El entrenamiento falló. Tu oído de siempre sigue igual."
        self.entrena, self.entrenando = None, ""
        await self.estado()
        s = await self._esperar_hueco()
        await self.avisar(avisos.Aviso("oido", texto, f"le contó del entrenamiento de tu oído: {texto}"),
                          not (s["en_llamada"] or s["presentando"] or self.avisador.en_silencio(datetime.now())))

    async def _leyendo(self, **que) -> None:
        guardado = await asyncio.to_thread(voz_alta.segundos)
        await self.enviar({"tipo": "leyendo", "guardado": round(sum(guardado.values())), **que})

    async def _mostrar_libro(self) -> None:
        lector = self.lector
        if lector.va >= len(lector.libro.palabras):
            await self._fin_lectura()
            return
        self.tramo = (lector.libro.parrafo(lector.va), lector.libro.tramo(lector.va))
        await self._leyendo(titulo=lector.libro.titulo, desde=self.tramo[0], parrafos=[" ".join(p) for p in self.tramo[1]], va=lector.va)
        self._vigilar_lectura()

    def _vigilar_lectura(self) -> None:
        async def dejarla(lector, va) -> None:
            await asyncio.sleep(SIN_SEGUIR)
            if self.lector is lector and lector.va == va:
                await self._fin_lectura()
        if self._tarea_clase:
            self._tarea_clase.cancel()
        self._tarea_clase = asyncio.create_task(dejarla(self.lector, self.lector.va))

    def _al_seguir(self, audio) -> None:
        """Desde el hilo del oído, con cada pedazo que lee."""
        if (lector := self.lector) and quien.segundos_hablando(audio) >= 0.3:
            texto = self.oido.lo_leido(audio, lector.idioma)
            asyncio.run_coroutine_threadsafe(self._leido(audio, texto), self.ciclo)

    async def _leido(self, audio, texto: str) -> None:
        if not (lector := self.lector) or not texto:
            return
        orden = separar_nombre(texto, self.ajustes["nombre"])
        if orden is not None and re.search(r"\b(?:para|pare|listo|hasta aqui|ya|termina|terminamos|deja|dejemos|basta|detente)\b", herramientas.normalizar(orden)) \
                and voz_alta.ubicar(texto, lector.libro.palabras, lector.va)[2] < voz_alta.SEGURO:  # «Lena, hasta aquí»
            await self._fin_lectura()
            return
        va = lector.va
        await asyncio.to_thread(lector.oyo, audio, texto)
        if self.lector is not lector:
            return
        if lector.va >= self.tramo[0] + sum(map(len, self.tramo[1])):  # se acabó lo que tenía en pantalla
            await self._mostrar_libro()
            return
        await self.enviar({"tipo": "leyendo", "va": lector.va, "leido": round(lector.segundos), "perdido": lector.perdido >= 2})
        if lector.va != va:
            self._vigilar_lectura()

    async def _fin_lectura(self) -> None:
        lector, self.lector, self.oido.seguir = self.lector, None, None
        palabras = lector.va - lector.empezo
        if palabras <= 0:
            await self.enviar({"tipo": "leyendo", "cerrada": True})
            await self.estado()
            return
        await asyncio.to_thread(lector.anotar)
        await self._leyendo(fin=True, titulo=lector.libro.titulo, palabras=palabras, leido=round(lector.segundos))
        await self.estado()
        suya = await asyncio.to_thread(voz_alta.es_suya, lector.libro.archivo)
        if not suya:
            va = 100 * lector.va // len(lector.libro.palabras)
            await asyncio.to_thread(club.va_leyendo, lector.libro.archivo, lector.libro.titulo, lector.libro.autor, f"{va} %")
        if palabras >= voz_alta.PARA_COMENTAR and self.charla.conectada:
            self.pedidos.put_nowait(iniciativa.Tema("lectura", voz_alta.nota(lector, suya)))

    async def _cerrar_clase(self) -> None:
        self.clase = self.oido.leer = None
        await self.enviar({"tipo": "clase", "cerrada": True})
        await self.estado()

    async def _mostrar_clase(self, nota: str = "") -> None:
        n = len(self.clase["leidas"])
        self.clase["visto"] = cual = time.monotonic()
        await self.enviar({"tipo": "clase", "n": n + 1, "de": len(quien.FRASES), "frase": quien.FRASES[n], "nota": nota})

        async def dejarla() -> None:
            await asyncio.sleep(SIN_LEER)
            if self.clase and self.clase["visto"] == cual:
                await self._cerrar_clase()
        self._tarea_clase = asyncio.create_task(dejarla())

    def _al_leer(self, texto: str, audio, volumen: float | None) -> None:
        """Desde el hilo del oído. El audio termina aquí: solo siguen sus números."""
        huella = self.dueno.sacar(audio) if quien.segundos_hablando(audio) >= quien.MINIMO else None
        asyncio.run_coroutine_threadsafe(self._leida(texto, huella, volumen), self.ciclo)

    async def _leida(self, texto: str, huella, volumen: float | None) -> None:
        if not self.clase:
            return
        frase = quien.FRASES[len(self.clase["leidas"])]
        bien = quien.lo_que_entendio(frase, texto)
        # Si suena a otra cosa, quizá fue un ruido. La segunda vez se acepta: puede ser que ella no le entienda, y eso también se mide.
        if huella is None or (bien < 0.35 and not self.clase["intentos"]):
            self.clase["intentos"] += 1
            await self._mostrar_clase("No la oí bien. Léela otra vez.")
            return
        self.clase["intentos"] = 0
        self.clase["huellas"].append(huella)
        self.clase["leidas"].append({"frase": frase, "oyo": texto, "bien": round(bien, 2), "volumen": volumen})
        if bien >= 0.25:
            await asyncio.to_thread(pronuncia.aprender_de, frase, [texto], vocabulario.todas())
        if len(self.clase["leidas"]) < len(quien.FRASES):
            await self._mostrar_clase()
            return
        huellas, leidas = self.clase["huellas"], self.clase["leidas"]
        self.clase = self.oido.leer = None
        aprendio = await asyncio.to_thread(self.dueno.aprender, huellas)
        self.dueno.archivo.with_name("lectura.json").write_text(json.dumps(leidas, ensure_ascii=False, indent=1), encoding="utf-8")
        palabras = [len(x["frase"].split()) for x in leidas]
        await self.enviar({"tipo": "clase", "fin": True, "aprendio": aprendio,
                           "bien": round(100 * sum(x["bien"] * p for x, p in zip(leidas, palabras)) / sum(palabras)),
                           "fallas": [{"frase": x["frase"], "oyo": x["oyo"]} for x in leidas if x["bien"] < 1]})
        await self.estado()

    def _al_reconocer(self, accion: str) -> str:
        """Llega desde el hilo de las herramientas."""
        if accion == "aprender":
            if not self.dueno.lista:
                raise herramientas.Rechazada("Falta el modelo que reconoce voces.")
            asyncio.run_coroutine_threadsafe(self.aprender_voz("empezar"), self.ciclo)
            return "Le abriste las frases en pantalla para que las lea. No digas nada: tu respuesta final es solo un punto."
        if accion == "como_pronuncio":
            asyncio.run_coroutine_threadsafe(self.aprender_pronunciacion("empezar"), self.ciclo)
            return "Le abriste los textos en pantalla para que los lea. No digas nada: tu respuesta final es solo un punto."
        if accion.startswith("leer|"):
            asyncio.run_coroutine_threadsafe(self.leer_en_voz_alta("empezar", accion[5:]), self.ciclo)
            return "Le abriste el modo lectura en pantalla: va a leer en voz alta y tú lo sigues. No digas nada: tu respuesta final es solo un punto."
        asyncio.run_coroutine_threadsafe(self.cambiar_ajustes({"solo_dueno": accion == "solo_a_mi"}), self.ciclo).result(5)
        if accion == "solo_a_mi" and not self.dueno.la_conoce:
            return "Quedó puesto, pero todavía no conoces su voz: ofrécele aprenderla."
        return "Listo."

    async def oir(self, texto: str, inicio: float, ocupada: bool, rasgos: dict | None = None,
                  volumen: float | None = None, otras: list[str] = (), fin: float = 0.0, suya: bool | None = None,
                  encima: bool = False) -> None:
        orden = separar_nombre(texto, self.ajustes["nombre"])
        sin_nombre = orden is None
        if self.grabacion and self.grabacion.fuente == "microfono":  # en el salón solo se le habla de la grabación
            pedido = atajos.buscar(orden or "")
            if not pedido or pedido[0] != "grabar_clase":
                if orden:
                    await self.enviar({"tipo": "extrano", "texto": "Estoy grabando la clase. Para parar, di «termina la clase» después de mi nombre."})
                return
        if encima and not self.pausada:  # tardó tanto que ella ya había seguido
            encima, ocupada = False, self.ocupada or self.hablando
        # Con su voz. Un «sí» suelto es muy corto para reconocerla: ahí vale si la nombró o sonó tan cerca como cuando la llamó.
        if self.charla.permisos and self.dueno.la_conoce and suya is not False and (suya or not (sin_nombre and encima)) \
                and (si := si_o_no(texto if sin_nombre else orden)) is not None:
            for id_ in list(self.charla.permisos):
                self.charla.resolver_permiso(id_, si)
            if encima:
                await self.seguir()
            return
        if encima and (self.charla.permisos or sin_nombre and (self._acompana(texto) or await self._en_llamada())):
            await self.seguir()
            if reacciones.se_rio(texto) and suya is not False:
                await self.enviar({"tipo": "gesto", "cual": "contenta"})
            return
        if suya and sin_nombre and not encima and self.atencion.hasta < inicio <= self.atencion.hasta_suya and await self._en_llamada():
            return  # habla con quien está en la llamada
        if self.charla.permisos:
            # Si no se sabe que es su voz, un permiso solo se responde en pantalla.
            if separar_nombre(texto, self.ajustes["nombre"]) is not None and not self.hablando:
                self.a_ventana("avisar:Estoy esperando que confirmes algo en mi ventana.")
                self.voz.recibir(self.decir("Estoy esperando que confirmes algo en mi ventana.") + " ")
            return
        sigue = "" if encima else self._sigue(texto, inicio, volumen, suya)
        decision = ("orden", texto.strip()) if sigue else self.atencion.decidir(texto, inicio, ocupada, volumen, suya, encima, self.dijo)
        if not decision and suya is not False and self.atencion.motivo == "sin mi nombre" and llama_a_alguien(texto):
            antes, self.pregunto = self.pregunto, inicio
            if inicio - antes < INSISTE and not await self._en_llamada():
                decision, self.pregunto = ("orden", texto.strip()), -INSISTE
        self.ultima = None if decision else self.ultima
        if not decision:
            if volumen is not None:  # sin lo que dijo: solo para poder ajustar el oído
                logging.info("No le hice caso (%.0f dB): %s", volumen, self.atencion.motivo)
            if encima:
                await self.seguir()
            elif sin_nombre and suya is not False and inicio <= self._oye_hasta() and reacciones.se_rio(texto):
                await self.enviar({"tipo": "gesto", "cual": "contenta"})
            return
        tipo, orden = decision
        if encima and tipo == "orden" and (dicho := set(_suena(orden))):
            tipo = "callar" if dicho <= BASTA else "llamada" if dicho <= ESPERA else tipo
        if tipo == "orden":
            como = "" if suya is False else self.costumbre.comparar(rasgos)
            logging.info("Tono: %s", como or "como siempre")
            if volumen is not None:
                self.ultima = f"{sigue} {orden}".strip(), fin or inicio, volumen
            nombre = self.ajustes["nombre"]
            limpias = [v if (o := separar_nombre(v, nombre)) is None else o for v in otras]
            otras = [o for o in dict.fromkeys(limpias) if o and _suena(o) != _suena(orden)]
            await self.pedir(orden, como, sin_nombre, otras, sigue, suya, encima, fin or None)
            return
        if tipo == "callar" and not ocupada and not encima:  # no estaba hablando: «para» se refiere a la música
            with contextlib.suppress(herramientas.Rechazada):
                await asyncio.to_thread(herramientas.controlar_sonido, "pausar")
        await self.interrumpir()
        if tipo == "llamada":
            self.atencion.atender()
            await self.enviar({"tipo": "llamada"})
        else:
            self.atencion.soltar()
        await self.estado()

    # ---------- Desde la barra ----------

    def _al_pedir_en_la_barra(self, que: str, texto: str) -> None:
        if not self.ciclo.is_closed():
            asyncio.run_coroutine_threadsafe(self.desde_la_barra(que, texto), self.ciclo)

    async def desde_la_barra(self, que: str, texto: str = "") -> None:
        if que == "texto":
            await self.pedir(texto[:20_000])
        elif que == "tocar" and self.charla.permisos:
            self.a_ventana("traer")
        elif que == "tocar" and (self.ocupada or self.hablando or self.voz.faltan):
            await self.interrumpir()
            await self.estado()
        elif que == "tocar":  # como si dijera su nombre
            if not self.ajustes["microfono"]:
                await self.cambiar_ajustes({"microfono": True})
            self.atencion.atender()
            await self.enviar({"tipo": "llamada"})
            await self.estado()
        elif que == "microfono":
            await self.cambiar_ajustes({"microfono": not self.ajustes["microfono"]})
        elif que == "musica":
            with contextlib.suppress(herramientas.Rechazada):
                await asyncio.to_thread(MUSICA.mostrar)
        elif que in ("escribir", "ajustes", "dia"):
            self.a_ventana("traer")
            await (self.ver_dia(date.today(), abrir=True) if que == "dia" else self.enviar({"tipo": "abrir", "cual": que}))

    # ---------- Desde la interfaz ----------

    async def recibir(self, m: dict) -> None:
        tipo = m.get("tipo")
        if tipo == "mensaje" and str(m.get("texto", "")).strip():
            await self.pedir(str(m["texto"]).strip()[:20_000])
        elif tipo == "permiso":
            self.charla.resolver_permiso(str(m.get("id")), m.get("permitido") is True)
        elif tipo == "detener":
            await self.interrumpir()
        elif tipo == "nueva":
            await self.interrumpir()
            self.pedidos.put_nowait(None)
        elif tipo == "hablando":
            if m.get("si") is not True and m.get("turno") == self.voz.turno and self.voz.faltan:
                return  # es la pausa entre dos frases: si atendiera ya, un ruido le cortaría lo que falta
            if m.get("si") is True and not self.hablando:
                self.hablando_desde = time.monotonic()
                psutil.cpu_percent()  # desde aquí se cuenta
            self.hablando = m.get("si") is True
            if isinstance(d := m.get("dibujo"), dict) and type(d.get("porSegundo")) is int and d["porSegundo"] < LENTO:  # la boca se ve a destiempo
                logging.info("Dibujo lento al hablar: %d por segundo, el peor %s ms, procesador al %.0f %%", d["porSegundo"], d.get("peor"), psutil.cpu_percent())
            if not self.hablando and not self.ocupada and m.get("turno") == self.voz.turno:
                if self.avisando:  # nadie le estaba hablando: para contestarle hay que nombrarla
                    self.avisando = 0.0
                else:
                    self.atencion.atender()  # se puede contestar sin repetir el nombre
            await self.estado()
        elif tipo == "ajustes":
            await self.cambiar_ajustes(m)
        elif tipo == "memoria":
            await self.ver_memoria(m.get("texto"))
        elif tipo == "aprender_voz":
            await self.aprender_voz(str(m.get("orden")))
        elif tipo == "pronunciacion":
            await self.aprender_pronunciacion(str(m.get("orden")), str(m.get("grupo", "")))
        elif tipo == "lectura":
            desde = m.get("desde")
            await self.leer_en_voz_alta(str(m.get("orden")), str(m.get("libro", ""))[:500], desde if type(desde) is int else None)
        elif tipo == "clave_voz":
            await self.cambiar_clave(str(m.get("clave", "")).strip()[:200])
        elif tipo == "gasto_voz":
            self._en_marcha(self.mostrar_gasto())
            await self.mostrar_cuentas()
        elif tipo == "borrar_fallos":
            await asyncio.to_thread(fallos.anotar_fallo, "borrar", "")
            await self.mostrar_cuentas()
        elif tipo == "telegram":
            await self.cambiar_telegram(str(m.get("orden")), str(m.get("clave", ""))[:200])
        elif tipo == "conectar" and not self.conectando:
            asyncio.create_task(self.conectar())
        elif tipo == "tocadiscos":
            await self.entrar_a_la_musica(m.get("orden") == "salir")
        elif tipo == "tocar":
            await self.tocar(str(m.get("gesto")))
        elif tipo == "quitar_ficha":
            await self.quitar_ficha(str(m.get("id")))
        elif tipo == "dia":
            await self.cambiar_dia(m)
        elif tipo == "ventana":
            self.a_ventana(m.get("orden"))
        elif tipo == "luce":
            self.barra.decir(str(m.get("estado")))

    async def cargar_voces(self, clave: str = "") -> bool:
        """Con una clave nueva la comprueba y la guarda; sin ella usa la guardada."""
        try:
            cuenta = await asyncio.to_thread(nube.reconocer, clave) if clave else await asyncio.to_thread(nube.leer_clave)
            if cuenta["servicio"] != "fish":
                self.voces = await asyncio.to_thread(nube.voces, cuenta)
            if clave:
                await asyncio.to_thread(nube.guardar_clave, cuenta)
        except (herramientas.Rechazada, OSError, KeyError, ValueError) as e:
            await self.enviar({"tipo": "error", "texto": str(e)})
            return False
        await self.estado()
        return True

    async def cambiar_clave(self, clave: str) -> None:
        """La clave solo se guarda si funciona, y nunca se devuelve a la interfaz. Vacía la olvida."""
        if not clave:
            await asyncio.to_thread(nube.guardar_clave, None)
            self.voces = []
            if not self.ajustes["voz"].startswith("pc-"):
                await self.cambiar_ajustes({"voz": ""})
        elif not await self.cargar_voces(clave):
            return
        elif any(v["id"] == (nueva := nube.PAULA if clave.startswith("sk-fish-") else nube.PREFERIDA) for v in self._voces()):
            await self.cambiar_ajustes({"voz": nueva})
        self.voz.reintentar()
        await self.estado()
        await self.mostrar_gasto()

    async def mostrar_gasto(self) -> None:
        """Se pregunta al abrir Ajustes, y no en cada frase."""
        await self.enviar({"tipo": "gasto_voz", "texto": await asyncio.to_thread(nube.gastado)})

    def _musica_al_dia(self) -> None:
        """En un hilo suelto, que tarda un par de minutos y no hay que esperarlo al cerrar."""
        def traer() -> None:
            try:
                catalogo.al_dia()
                canciones.al_dia()
            except Exception:
                logging.exception("Al poner al día la música")
        threading.Thread(target=traer, daemon=True).start()

    async def entrar_a_la_musica(self, salir: bool = False) -> None:
        try:
            await asyncio.to_thread(TOCADISCOS.salir if salir else TOCADISCOS.entrar)
            if salir:
                await asyncio.to_thread(gustos.anotar_cuenta, {})
                await asyncio.to_thread(catalogo.olvidar_listas)
        except herramientas.Rechazada as e:
            await self.enviar({"tipo": "error", "texto": str(e)})
        await self.estado()

    async def _ya_entro(self) -> None:
        """Entró a su cuenta: se cierra la ventana, y desde ahí la música suena por detrás."""
        await asyncio.sleep(3)  # que la página termine de guardar la sesión
        await asyncio.to_thread(TOCADISCOS.cerrar)
        await self.estado()
        self._decir_sola("Listo, ya entraste a tu cuenta. Desde ahora la música suena por detrás, sin abrir nada.")
        self._musica_al_dia()

    async def cambiar_ajustes(self, m: dict) -> None:
        antes = dict(self.ajustes)
        if "nombre" in m:
            self.ajustes["nombre"] = re.sub(r"[^\w]", "", str(m["nombre"]))[:20] or antes["nombre"]
        if "velocidad" in m:
            self.ajustes["velocidad"] = min(1.5, max(0.7, float(m["velocidad"])))
        if "voz" in m and (not m["voz"] or any(v["id"] == m["voz"] for v in self._voces())):
            self.ajustes["voz"] = str(m["voz"])
            self.voz.reintentar()
        if "voz_cubre" in m and (not m["voz_cubre"] or any(v["id"] == m["voz_cubre"] for v in natural.disponibles() + self.voces)):
            self.ajustes["voz_cubre"] = str(m["voz_cubre"])
            self.voz.reintentar()
        if m.get("idioma") in ("es", "en"):
            self.ajustes["idioma"] = m["idioma"]
        if m.get("dictar") in ("", *mano.DICTAR):
            self.ajustes["dictar"] = m["dictar"]
        if "microfono" in m:
            self.ajustes["microfono"] = m["microfono"] is True
        for clave in ("avisos", "baila", "se_arregla", "gustos", "solo_dueno", "charlas", "inicia", "reacciona", "discreta", "fallos"):
            if clave in m:
                self.ajustes[clave] = m[clave] is True
        for clave, tope in (("avisos_minutos", 180), ("silencio_desde", 23), ("silencio_hasta", 23),
                            ("descanso_minutos", 240)):
            if isinstance(m.get(clave), int):
                self.ajustes[clave] = min(tope, max(0, m[clave]))
        if "correos_de" in m:
            self.ajustes["correos_de"] = list(dict.fromkeys(re.findall(r"[\w.+-]*@?[\w-]+(?:\.[\w-]+)+", str(m["correos_de"]).lower())))[:30]
        self._aplicar()
        AJUSTES.write_text(json.dumps(self.ajustes, ensure_ascii=False, indent=2), encoding="utf-8")
        if any(self.ajustes[k] != antes[k] for k in ("nombre", "idioma")):
            await self.interrumpir()
            self.pedidos.put_nowait(None)  # forman parte de sus instrucciones
        if any(self.ajustes[k] != antes[k] for k in ("voz", "idioma")) and not self.ocupada and not self.hablando:
            self.voz.recibir(self.decir("Hola, ahora hablo con esta voz.") + " ")
        elif "voz_cubre" in m and not self.ocupada and not self.hablando:  # aunque sea la misma: así las puede oír
            self.voz.encolar(self.decir("Hola, con esta voz te leo los correos y los documentos."), privada=True)
        if "se_arregla" in m:
            self.sin_gorro = None
            await self.arreglar()
        await self.estado()

    async def ver_memoria(self, texto=None) -> None:
        """Muestra lo que sabe del usuario y, si llega un texto, lo cambia por ese."""
        if texto is not None and await asyncio.to_thread(memoria.reemplazar_todo, str(texto)):
            await self.interrumpir()
            self.pedidos.put_nowait(None)  # también forma parte de sus instrucciones
        await self.enviar({"tipo": "memoria", "texto": "\n".join(await asyncio.to_thread(memoria.leer))})

    async def conectar(self) -> None:
        self.conectando = True
        await self.estado()
        try:
            await asyncio.to_thread(cerebro.iniciar_sesion)
            self.charla.conectada = await asyncio.to_thread(cerebro.sesion_iniciada)
        except Exception:
            logging.exception("No se pudo iniciar sesión")
        self.conectando = False
        if self.charla.conectada:
            self.pedidos.put_nowait(None)
        await self.estado()


class Interfaz(StaticFiles):
    async def get_response(self, path, scope):
        r = await super().get_response(path, scope)
        r.headers["Content-Security-Policy"] = CSP
        r.headers["Cache-Control"] = "no-cache"
        return r


def crear_app(asistente: Asistente) -> Starlette:
    async def canal(ws: WebSocket) -> None:
        # Sin esta comprobación, cualquier página web abierta podría darle órdenes al PC.
        if ws.headers.get("origin") != ORIGEN:
            await ws.close(1008)
            return
        await ws.accept()
        asistente.ventanas.add(ws)
        await asistente.estado()
        try:
            while True:
                await asistente.recibir(await ws.receive_json())
        except WebSocketDisconnect:
            pass
        finally:
            asistente.ventanas.discard(ws)
            if not asistente.ventanas:  # si queda otra, sigue sonando ahí
                asistente.hablando, asistente.pausada = False, 0.0

    async def disco(ws: WebSocket) -> None:
        if ws.headers.get("origin") != TOCADISCOS.origen():
            await ws.close(1008)
            return
        await ws.accept()
        TOCADISCOS.llego(ws)
        try:
            while True:
                TOCADISCOS.recibir(await ws.receive_json())
        except WebSocketDisconnect:
            pass
        finally:
            TOCADISCOS.se_fue(ws)
            await asistente.estado()

    async def mi_musica(pide: Request) -> Response:
        """El complemento de Nuclear pregunta si tiene una canción en archivo, y después pide el archivo."""
        if "sec-fetch-site" in pide.headers or "origin" in pide.headers:  # lo pide una página abierta en un navegador
            return Response(status_code=403)
        if clave := pide.path_params.get("clave"):
            p = await asyncio.to_thread(en_archivo.ruta, clave)
            return FileResponse(p, media_type=en_archivo.SIRVEN[p.suffix.lower()]) if p else Response(status_code=404)
        q = pide.query_params
        ms = float(q["ms"]) if re.fullmatch(r"\d{1,9}(?:\.\d+)?", q.get("ms", "")) else 0
        return JSONResponse(await asyncio.to_thread(en_archivo.buscar, q.get("titulo", ""), q.getlist("quien"), ms / 1000, q.get("id", "")))

    @contextlib.asynccontextmanager
    async def vida(_app):
        tarea = asyncio.create_task(asistente.trabajar())
        yield
        tarea.cancel()
        await asyncio.gather(tarea, return_exceptions=True)

    return Starlette(
        routes=[WebSocketRoute("/canal", canal), WebSocketRoute("/tocadiscos", disco), Route("/mi-musica", mi_musica), Route("/mi-musica/{clave}", mi_musica),
                Mount("/atlas-datos", Interfaz(directory=DATOS / "programas/Atlas", check_dir=False)), Mount("/", Interfaz(directory=BASE / "web", html=True))],
        middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])],
        lifespan=vida,
    )


def crear_servidor(asistente: Asistente) -> uvicorn.Server:
    return uvicorn.Server(uvicorn.Config(
        crear_app(asistente), host="127.0.0.1", port=PUERTO, log_level="warning", log_config=None,
        timeout_graceful_shutdown=2))


if __name__ == "__main__":  # solo la interfaz, para verla en un navegador
    logging.basicConfig(level=logging.INFO)
    crear_servidor(Asistente()).run()
