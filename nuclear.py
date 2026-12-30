"""Nuclear, el reproductor abierto donde suena la música que pone Lena.

Lena escoge las canciones, con su grabación exacta, y Nuclear las hace sonar con su propia cola. Se maneja por su puerta para
asistentes (MCP), que solo atiende a este PC: ni mouse, ni teclado. Abre en otro escritorio de Windows, así que nunca sale al frente; para verlo, se
vuelve a abrir en el de siempre y sigue por donde iba. Donde está, es el único: si una canción falla, pasa a la otra. El tocadiscos es para
un PC que no lo tenga.

Ejecutado solo, muestra Nuclear: es lo que hace su acceso del menú Inicio.
"""

import contextlib
import json
import logging
import math
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import psutil

from comun import DATOS, LINUX, Rechazada, escribir_json, leer_json

EXE = DATOS / "programas/Nuclear/nuclear-music-player.exe"
COMPLEMENTOS = DATOS / "programas/Nuclear-complementos"  # los suyos, ya revisados: <nombre>/<versión>/
NUESTRO = Path(__file__).with_name("nuclear-lena")        # el de Lena, que usa la grabación que ella escogió
SUYO = Path(os.environ.get("APPDATA", "")) / "com.nuclearplayer"
PUERTOS = range(8800, 8810)
ABRIENDO = 40        # segundos que se le dan para abrir
SONANDO = 15         # que espera Lena a que suene; si sigue cargando, contesta y suena sola después
CARGANDO = 90        # y con los que se da por perdida: la primera vez, además, baja lo que saca el sonido de YouTube
GUARDADA = 25        # que tarda, recién abierto, en dejar lista la que iba sonando
QUIETO = 30 * 60     # segundos callado hasta cerrarlo, que ocupa memoria
TECLAS = 10 * 60     # segundos en pausa en que las teclas multimedia siguen siendo suyas
SALTO = 1.5          # segundos de diferencia con lo anunciado para volver a decir por dónde va
OTRAS = 3            # las que prueba si van fallando
DESCANSOS = (130, 310, 610, 1210, 1810)  # y segundos que descansa, cada vez más: o falla el internet, o YouTube está negando todas, y ahí insistirle lo empeora. El complemento usa los mismos
MUDO = 3             # veces seguidas sin contestar para dar por hecho que se cerró
MAXIMO = 200         # canciones en la cola
QUEDAN = 2           # con cuántas por delante se le buscan parecidas
NUEVAS = 30          # y cuántas se le agregan
ESCRITORIO = "LenaMusica"
_AJUSTES = {  # lo que Lena necesita; lo demás es de él, y se le respeta
    "core.integrations.mcp.enabled": True,
    "core.integrations.jam.enabled": False,  # el control desde el celular escucha en toda la red
    "core.playback.streamVerificationService": False,  # manda a un servidor suyo lo que se oye
}
_DE_ENTRADA = {"core.general.language": "es_ES", "core.theme.dark": True, "core.playback.streamPrefetchCount": 2}


def se_puede() -> bool:
    return not LINUX and EXE.is_file() and COMPLEMENTOS.is_dir()


def pista(id_: str, titulo: str, artistas: list[str], segundos: int = 0, foto: str = "") -> dict:
    """Una canción como la entiende Nuclear, ya con su grabación: así no tiene que buscarla ni puede equivocarse de versión."""
    fuente = {"provider": "youtube", "id": id_}
    grabacion = {"id": id_, "title": titulo, "failed": False, "source": fuente}
    t = {"title": titulo, "artists": [{"name": a, "roles": ["main"]} for a in artistas] or [{"name": "?", "roles": ["main"]}], "source": fuente,
         "streamCandidates": [grabacion], "artwork": {"items": [{"url": foto or f"https://i.ytimg.com/vi/{id_}/hqdefault.jpg", "purpose": "cover"}]}}
    if segundos:
        t["durationMs"] = grabacion["durationMs"] = segundos * 1000
    return t


def nombre(p: dict) -> str:
    return f"«{p['title']}», de {', '.join(a['name'] for a in p.get('artists', []))}"


def _artistas(p: dict) -> str:
    return ", ".join(a["name"] for a in p.get("artists", []) if a["name"] != "?")


def _id(p: dict) -> str:
    return p.get("source", {}).get("id", "")


def _dura(p: dict) -> float:
    """En segundos, o 0 si no lo dice: la que él agregó desde Nuclear lo trae en su sonido."""
    suya = (p.get("streamCandidates") or [{}])[0]
    return (p.get("durationMs") or suya.get("durationMs") or (suya.get("stream") or {}).get("durationMs") or 0) / 1000


class Nuclear:
    nombre = "Nuclear"

    def __init__(self):
        self._turno = threading.RLock()
        self._puerta, self._sesion, self._n = "", "", 0
        self.callado = time.monotonic()  # desde cuándo
        self.ultimo = False              # si lo último que puso o manejó Lena fue aquí
        self._no_antes, self._fallas = 0.0, 0
        self._descansos = 0              # cuántos lleva seguidos sin que suene una de internet
        self._primera = ""               # la primera de la cola que falló: ahí se vuelve después de descansar
        self._tercas: set[str] = set()   # las que ya se volvieron a intentar entre dos de su archivo
        self.en_archivo = lambda p: False  # si tiene el archivo de esa canción
        self._carga: tuple[str, float] | None = None  # la que está cargando, y desde cuándo
        self._esperando = False          # Lena está pendiente de que suene la que puso
        self._vista = ""                 # la canción de la última vez que se miró la cola
        self._guardada: dict = {}        # lo que sonaba cuando se cerró por llevar rato callado
        self._parecidas: set[str] = set()  # las que agregó Lena por su cuenta: lo que él pida va antes
        self._teclas = None
        self._anuncio, self._anunciando, self._novedad = None, threading.Lock(), threading.Event()
        self._oculto = False             # suena donde Windows no lo cuenta
        self._otra_vez = 0.0             # antes no se vuelven a buscar parecidas
        self.parecidas = lambda p: []    # el catálogo las pone, estas dos
        self.al_abrir = lambda: None
        self.al_fallar = lambda cual: None  # la única que pidió no se pudo, y él cree que ya viene; sin nombre: la lista se quedó callada
        self._avisado = -math.inf        # cuándo se le contó que la lista se quedó callada
        self.completar = lambda temas: temas
        self._sola = ""                  # la que pidió, si fue una sola y no ha sonado

    def sirve(self) -> bool:
        return se_puede()

    def con_cuenta(self) -> bool:
        return False

    def guarda_listas(self) -> bool:
        """Si las listas de Lena también quedan aquí."""
        return self.abierto()

    # ---------- La puerta ----------

    def _mensaje(self, puerta: str, sesion: str, metodo: str, datos: dict | None, segundos: float) -> tuple[dict, str]:
        self._n += 1
        cuerpo = {"jsonrpc": "2.0", "method": metodo} | ({"params": datos} if datos is not None else {})
        if not metodo.startswith("notifications/"):
            cuerpo["id"] = self._n
        cabeceras = {"Accept": "application/json, text/event-stream"} | ({"Mcp-Session-Id": sesion, "MCP-Protocol-Version": "2025-06-18"} if sesion else {})
        import requests

        with requests.post(puerta, json=cuerpo, headers=cabeceras, timeout=(0.6, segundos), stream=True) as r:
            r.raise_for_status()
            sesion = r.headers.get("Mcp-Session-Id", sesion)
            if "id" not in cuerpo:
                return {}, sesion
            if "event-stream" not in r.headers.get("Content-Type", ""):
                return r.json(), sesion
            for linea in r.iter_lines():
                if linea.startswith(b"data:") and linea[5:].strip():
                    m = json.loads(linea[5:])
                    if m.get("id") == cuerpo["id"]:
                        return m, sesion
        raise OSError("Nuclear no terminó de contestar")

    def _tocar_la_puerta(self) -> bool:
        """Cierto si contesta. El puerto puede cambiar, así que se mira en cuál escucha."""
        abiertos: set[int] = set()
        for p in self._procesos():
            with contextlib.suppress(psutil.Error):  # puede cerrarse mientras se mira
                abiertos |= {c.laddr.port for c in p.net_connections("tcp") if c.status == psutil.CONN_LISTEN}
        for n in sorted(abiertos & set(PUERTOS)):
            puerta = f"http://127.0.0.1:{n}/mcp"
            try:
                m, sesion = self._mensaje(puerta, "", "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                                     "clientInfo": {"name": "lena", "version": "1"}}, 3)
                if m.get("result", {}).get("serverInfo", {}).get("name") != "nuclear":
                    continue
                self._mensaje(puerta, sesion, "notifications/initialized", None, 3)
            except (OSError, ValueError):
                continue
            self._puerta, self._sesion = puerta, sesion
            return True
        self._puerta = ""
        return False

    def pedir(self, metodo: str, segundos: float = 15, **datos):
        """Una orden, como «Queue.clearQueue». Da lo que conteste."""
        texto = self.preguntar("call", segundos, method=metodo, params=datos)
        try:
            return json.loads(texto)
        except ValueError:
            return texto or None

    def preguntar(self, herramienta: str, segundos: float = 15, **datos) -> str:
        """Con una de las cuatro de su puerta: call, list_methods, method_details y describe_type."""
        que = datos.get("method", herramienta)
        with self._turno:
            for intento in range(2):
                if not self._puerta and not self._tocar_la_puerta():
                    raise Rechazada("Nuclear no está abierto.")
                try:
                    m, _ = self._mensaje(self._puerta, self._sesion, "tools/call", {"name": herramienta, "arguments": datos}, segundos)
                    break
                except (OSError, ValueError) as e:  # se cerró, o abrió otro
                    self._puerta = ""
                    if intento:
                        logging.warning("Nuclear no contestó a %s: %s", que, type(e).__name__)
                        raise Rechazada("Nuclear no contestó.")
        r = m.get("result") or {}
        texto = "\n".join(p.get("text", "") for p in r.get("content", []))
        if "error" in m or r.get("isError"):
            logging.warning("Nuclear no pudo con %s: %s", que, (texto or str(m.get("error")))[:200])
            raise Rechazada("Nuclear no pudo hacer eso.")
        return texto

    # ---------- El programa ----------

    def _procesos(self) -> list[psutil.Process]:
        return [p for p in psutil.process_iter(["exe"]) if p.info["exe"] and Path(p.info["exe"]) == EXE]

    def abierto(self) -> bool:
        return bool(self._procesos())

    def _preparar(self) -> None:
        """Con Nuclear cerrado: sus complementos, y los ajustes que Lena necesita."""
        SUYO.mkdir(parents=True, exist_ok=True)
        escribir_json(SUYO / "settings.json", _DE_ENTRADA | leer_json(SUYO / "settings.json", {}) | _AJUSTES)
        puestos, ahora = leer_json(SUYO / "plugins.json", {}), time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        for ficha in [NUESTRO / "package.json", *sorted(COMPLEMENTOS.glob("*/*/package.json"))]:
            suyo = ficha.parent == NUESTRO
            datos = json.loads(ficha.read_text(encoding="utf-8"))
            clave = f"plugins.{datos['name']}"
            if clave in puestos and not suyo:  # los que él quite o Nuclear actualice, se dejan
                continue
            va = SUYO / "plugins" / datos["name"] / datos["version"]
            shutil.copytree(ficha.parent, va, dirs_exist_ok=True)
            puestos[clave] = {"id": datos["name"], "version": datos["version"], "path": str(va), "installationMethod": "dev" if suyo else "store",
                              "enabled": True, "installedAt": puestos.get(clave, {}).get("installedAt", ahora), "lastUpdatedAt": ahora}
        escribir_json(SUYO / "plugins.json", puestos)
        activos = leer_json(SUYO / "active-providers.json", {"active": {}})["active"]
        escribir_json(SUYO / "active-providers.json", {"active": {"metadata": "musicbrainz.metadata"} | activos | {"streaming": "lena"}})

    def _ventana(self) -> int:
        """La suya, si está en el escritorio de siempre."""
        import detras

        suyos = {p.pid for p in self._procesos()}
        return next((v for v in detras._todas() if detras._de_quien(v) in suyos and detras._clase(v) == "Tauri Window"), 0)

    def _escondidos(self) -> list[psutil.Process]:
        """Los que abrió Lena. El que él tenga a la vista es suyo, y no se le cierra."""
        hay = self._procesos()
        return hay if hay and not self._ventana() else []

    def abrir(self, a_la_vista: bool = False) -> None:
        """Lo deja listo para recibir órdenes."""
        with self._turno:
            if self._puerta and self.abierto() or self._tocar_la_puerta():
                return
            for intento in range(2):
                nuevo = not self.abierto()
                if nuevo:
                    import escondido

                    self._preparar()
                    if a_la_vista:
                        subprocess.Popen([str(EXE)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=EXE.parent)
                    else:
                        escondido.abrir(EXE, ESCRITORIO)
                    self._oculto = not a_la_vista
                limite = time.monotonic() + ABRIENDO
                while not (contesta := self._tocar_la_puerta()) and time.monotonic() < limite:
                    time.sleep(0.1)
                if contesta:
                    break
                if intento or not self._escondidos():
                    raise Rechazada("Nuclear no terminó de abrir.")
                logging.warning("Nuclear no contesta: lo cierro y lo abro otra vez")
                self.cerrar()
            self.callado, self._vista = time.monotonic(), ""
            if nuevo:
                threading.Thread(target=self.al_abrir, daemon=True).start()

    def mostrar(self, pagina: str = "") -> None:
        """Lo deja a la vista, que lo pidió: por ejemplo en «/lyrics». Si estaba escondido, lo que sonaba sigue por donde iba."""
        import escritorio

        with self._turno:
            sonaba = {}
            if self._escondidos():
                with contextlib.suppress(Rechazada):
                    sonaba = self._como_va()
                self.cerrar()
            self.abrir(a_la_vista=True)
            if pagina:
                self.pedir("Navigation.navigate", path=pagina)
            if v := self._ventana():
                escritorio.al_frente(v)
            if sonaba.get("temas"):
                self._volver(sonaba)

    def cerrar(self) -> None:
        """Solo si está escondido."""
        for p in self._escondidos():
            with contextlib.suppress(psutil.Error):
                p.terminate()
                p.wait(5)
        self._puerta, self._oculto = "", False
        self._oir_teclas(False)
        self._novedad.set()

    def retomar(self) -> None:
        """Al abrir Lena: si quedó sonando donde no se ve, lo cierra, para que tome su complemento al día, y sigue por donde iba."""
        iba = {}
        with contextlib.suppress(Rechazada):
            if self._escondidos() and self._tocar_la_puerta():
                iba = self._como_va()
        self.cerrar()
        if iba.get("suena"):
            try:
                self._volver(iba)
            except Rechazada as e:
                logging.warning("No pude seguir con lo que sonaba: %s", e)

    def _volver(self, iba: dict) -> bool:
        """Lo abre y sigue con la cola que él mismo guardó, que trae el sonido que YouTube ya le dio: al meter las canciones otra vez lo borra, y toca pedirlo de nuevo."""
        self.abrir()
        limite = time.monotonic() + GUARDADA
        while True:
            cual = self.pedir("Queue.getCurrentItem") or {}
            if not cual or _id(cual["track"]) != _id(iba["temas"][iba["va"]]):
                return self.poner(**iba)
            if cual["status"] in ("success", "error") or time.monotonic() > limite:  # antes de eso todavía está cargando sus complementos
                break
            time.sleep(0.2)
        with self._turno:
            self._empezar(suena=iba["suena"])
            if iba["suena"]:
                self.pedir("Playback.play")
        return self._arrancar(iba["segundo"], iba["suena"])

    def _oir_teclas(self, si: bool) -> None:
        if si and not self._teclas:
            import escondido

            self._teclas = escondido.Teclas(self._oprimio)
        if self._teclas:
            self._teclas.poner() if si else self._teclas.quitar()

    def _oprimio(self, tecla: str) -> None:
        try:
            e = self.estado()
            self.mandar(("pausar" if e["suena"] or e["cargando"] else "reanudar") if tecla == "alternar" else tecla)
        except Rechazada as e:
            logging.warning("La tecla multimedia: %s", e)

    def volumen(self, porcentaje: int | None = None) -> int | None:
        """El suyo, sin tocar el del PC. None si no se le puede cambiar aparte."""
        return None

    # ---------- Que la vean los demás ----------

    def anunciar(self) -> None:
        """Mientras esté escondido, Lena le dice a Windows qué suena: sin eso no sale en los widgets, la barra ni el panel de volumen."""
        self._novedad.set()
        if self._oculto and not self._anunciando.locked():
            threading.Thread(target=self._anunciar, name="lo que suena", daemon=True).start()

    def _anunciar(self) -> None:
        turno = self._anunciando
        if not turno.acquire(blocking=False):
            return
        try:
            import anuncio

            self._anuncio = self._anuncio or anuncio.Anuncio(self._del_anuncio, self._mover)
            dicho, iba, cuando, mudo = None, 0.0, 0.0, 0
            while self._oculto:
                self._novedad.clear()
                try:
                    e, ahora, mudo = self._mirar(), time.monotonic(), 0
                except Rechazada:  # con el PC muy ocupado puede no contestar una vez, y no por eso se borra del widget
                    mudo += 1
                    if mudo >= MUDO or not self.abierto():
                        break
                    self._novedad.wait(1)
                    continue
                if p := e["cancion"]:
                    suena = e["suena"] or e["cargando"]  # entre una y otra no se pausa: ya viene la que sigue
                    foto = next((f["url"] for f in p.get("artwork", {}).get("items", []) if f.get("url")), "")
                    esta = _id(p), suena, e["duracion"], self._anuncio.tiene(foto)
                    if esta != dicho or abs(iba + (ahora - cuando) * suena - e["segundo"]) > SALTO and not e["cargando"]:
                        dicho, iba, cuando = esta, e["segundo"], ahora
                        self._anuncio.con_foto(foto, p["title"], _artistas(p), suena, e["segundo"], e["duracion"], self._novedad.set)
                else:
                    dicho = self._anuncio.quitar()
                if e["fallo"]:
                    self.cuidar()
                self._novedad.wait(1 if e["suena"] or e["cargando"] else 3)
        except Exception:  # la música sigue, aunque no se vea
            logging.exception("Al anunciar lo que suena")
        finally:
            if self._anuncio:
                self._anuncio.quitar()
            turno.release()

    def _del_anuncio(self, boton: str) -> None:
        self.ultimo = True  # el botón es de esta música, aunque lo último que manejó Lena fuera otra cosa
        self._oprimio(boton)

    def _mover(self, segundo: float) -> None:
        with contextlib.suppress(Rechazada):
            self.pedir("Playback.seekTo", seconds=segundo)
        self._novedad.set()

    # ---------- La música ----------

    def suena(self) -> bool:
        """Sin abrirlo."""
        return bool(self._puerta) and self.estado()["suena"]

    def estado(self) -> dict:
        """{"suena", "pausada", "cargando", "fallo", "cancion": la pista o None, "duracion", "segundo"}. Si no está abierto, nada suena."""
        try:
            return self._mirar()
        except Rechazada:
            return {"suena": False, "pausada": False, "cargando": False, "fallo": False, "cancion": None, "duracion": 0, "segundo": 0}

    def _mirar(self) -> dict:
        item = self.pedir("Queue.getCurrentItem", 5) or {}
        for _ in range(3):  # si justo pasa a otra, que no salga con el minuto de la anterior
            como, antes, item = self.pedir("Playback.getState", 5), item, self.pedir("Queue.getCurrentItem", 5) or {}
            if item.get("id") == antes.get("id"):
                break
        cargando, segundo, dura = item.get("status") == "loading", como.get("seek") or 0, _dura(item.get("track") or {})
        if cargando:
            segundo = 0
        if not dura or segundo >= 3:  # recién puesta, Nuclear todavía da la duración de la anterior
            dura = como.get("duration") or dura
        return {"suena": como["status"] == "playing", "pausada": como["status"] == "paused", "cargando": cargando, "fallo": item.get("status") == "error",
                "cancion": item.get("track"), "duracion": round(dura), "segundo": segundo}

    def leer(self) -> dict | None:
        """Qué suena, como lo dice `sonando.Lector`: a este Windows no lo ve."""
        if not self._puerta or not (e := self.estado())["suena"] or not (p := e["cancion"]):
            return None
        return {"titulo": p["title"], "artista": _artistas(p), "cuadrada": True,
                "duracion": e["duracion"]}

    def poner(self, temas: list[dict], va: int = 0, segundo: float = 0, suena: bool = True) -> bool:
        """Cambia la cola por estas y espera a que suene la que va. Falso si todavía carga: suena sola en cuanto pueda. Si no se pudo, lo dice y queda callado."""
        with self._turno:
            self.abrir()
            self.pedir("Queue.clearQueue")
            self.pedir("Playback.setShuffleEnabled", enabled=False)
            self.pedir("Playback.setRepeatMode", mode="off")
            self.pedir("Queue.addToQueue", tracks=self.completar(temas[:MAXIMO]))
            if va:
                self.pedir("Queue.goToIndex", index=va)
            self._empezar(_id(temas[0]) if len(temas) == 1 else "", suena)
            if suena:
                self.pedir("Playback.play")
        return self._arrancar(segundo, suena)

    def _empezar(self, sola: str = "", suena: bool = True) -> None:
        self._vista, self._guardada, self._parecidas, self._otra_vez, self._sola = "", {}, set(), 0.0, sola
        self.ultimo, self.callado, self._fallas, self._no_antes, self._esperando = True, time.monotonic(), 0, 0.0, suena
        self._descansos, self._primera, self._tercas = 0, "", set()

    def _arrancar(self, segundo: float, suena: bool = True) -> bool:
        self.anunciar()
        ya = not suena or self._esperar()
        if suena and ya and segundo > 1:
            self.pedir("Playback.seekTo", seconds=segundo)
        threading.Thread(target=self.cuidar, name="la cola", daemon=True).start()
        return ya

    def descansa(self) -> bool:
        """Fallaron varias seguidas: la cola sigue ahí, y vuelve a probar sola en un rato."""
        return time.monotonic() < self._no_antes

    def _otro_intento(self) -> bool:
        """La que iba no sonó. Sigue con la próxima que tenga en archivo, y si no hay, con la que viene. Falso si ya van varias: toca descansar."""
        items, va = self.orden()
        esta = items[va]
        self._fallas += 1
        if suya := next((i for i in items[va + 1:] if self.en_archivo(i["track"])), None):
            logging.warning(f"{self.nombre} no pudo con una canción: sigo con una de las que tiene en archivo")
            otra_vez = _id(esta["track"]) not in self._tercas  # la que falló queda enseguida: puede que para entonces ya la den
            self._tercas.add(_id(esta["track"]))
            self.pedir("Queue.addNext", tracks=[suya["track"], *[esta["track"]] * otra_vez])
            self.pedir("Queue.goToNext")
            self.pedir("Queue.removeByIds", ids=[suya["id"], *[esta["id"]] * otra_vez])
            self.pedir("Playback.play")
            return True
        self._primera = self._primera or esta["id"]
        if self._fallas <= OTRAS and not self._descansos:
            logging.warning(f"{self.nombre} no pudo con una canción: pruebo la que sigue")
            self._pasar()
            return True
        espera = DESCANSOS[min(self._descansos, len(DESCANSOS) - 1)]
        logging.warning("No pude con %d canciones seguidas: vuelvo a probar en %d minutos", self._fallas, espera // 60)
        self._no_antes, self._fallas, self._descansos = time.monotonic() + espera, 0, self._descansos + 1
        return False

    def _volver_a_probar(self) -> None:
        """Ya descansó: prueba con una sola, la primera que había fallado. Así su lista no se va gastando sin sonar."""
        primera, self._primera = self._primera, ""
        items, va = self.orden()
        if primera != items[va]["id"] and any(i["id"] == primera for i in items):
            self.pedir("Queue.goToId", id=primera)
        else:  # Nuclear no repite la que ya está puesta: hay que ponerla otra vez
            self.pedir("Queue.addNext", tracks=[items[va]["track"]])
            self.pedir("Queue.goToNext")
            self.pedir("Queue.removeByIds", ids=[items[va]["id"]])
        self.pedir("Playback.play")

    def _esperar(self) -> bool:
        """Sin el turno, para que mientras tanto la pueda pausar o cambiar."""
        limite = time.monotonic() + SONANDO
        try:
            while time.monotonic() < limite:
                e = self._mirar()
                if e["suena"] and e["segundo"] > 0 and not e["cargando"] or e["pausada"]:
                    return True
                if e["fallo"]:
                    if self._se_acaba(1):
                        break
                    if not self._otro_intento():  # es una lista: no se pierde
                        return False
                    limite = time.monotonic() + SONANDO
                time.sleep(0.12)
            else:
                logging.info(f"{self.nombre} sigue cargando la canción")
                return False
            logging.warning(f"{self.nombre} no pudo poner la canción")
            self.pedir("Queue.clearQueue")
            self.ultimo = False
            raise Rechazada("No sonó: o falla el internet, o YouTube no la quiso dar ahora y esa misma versión no está en SoundCloud ni en Bandcamp. No puse otra. Que la pida en un rato.")
        finally:
            self._esperando = False

    def mandar(self, accion: str) -> bool:
        """Pausar, reanudar, siguiente o anterior. Falso si no le toca a él, porque lo que suena es otra cosa."""
        if accion not in ("pausar", "reanudar", "siguiente", "anterior") or not (self._puerta or self._guardada or self.abierto()):
            return False
        with self._turno:
            e = self.estado()
            if accion == "reanudar" and e["cargando"]:
                return True
            if accion == "pausar":
                limite = time.monotonic() + SONANDO
                while e["cargando"] and time.monotonic() < limite:  # Nuclear arranca lo que carga aunque se le diga que no: se pausa al sonar
                    time.sleep(0.1)
                    e = self.estado()
                if e["suena"]:
                    self.pedir("Playback.pause")
                    self.ultimo, self.callado = True, time.monotonic()
                    self._novedad.set()
                return e["suena"]
            if not (e["suena"] or e["cargando"]) and not self.ultimo or accion == "reanudar" and e["suena"]:
                return False
            if not e["cancion"]:
                if not self._guardada:
                    return False
                self._volver(self._guardada | {"suena": True})
            if accion != "reanudar":
                self._pasar(accion)
            else:
                self.pedir("Playback.play")
            self.ultimo, self._fallas, self._no_antes, self._primera = True, 0, 0.0, ""
            self.anunciar()
            return True

    def _pasar(self, accion: str = "siguiente") -> None:
        """A otra. Si esta era la última, antes le busca parecidas."""
        if accion == "siguiente" and self._se_acaba(1):
            items = self.orden()[0]
            self._alargar(items, self.parecidas(items[-1]["track"]))
        self.pedir("Queue.goToNext" if accion == "siguiente" else "Queue.goToPrevious")
        self.pedir("Playback.play")

    def _se_acaba(self, faltan: int) -> bool:
        """Si después de esta quedan menos de tantas."""
        items, va = self.orden()
        return len(items) - va - 1 < faltan and self.pedir("Playback.getRepeatMode") == "off"

    def cola(self) -> tuple[list[dict], int]:
        """(lo que hay en la cola, cuál suena)."""
        c = self.pedir("Queue.getQueue")
        return c["items"], c["currentIndex"]

    def orden(self) -> tuple[list[dict], int]:
        """Lo mismo, pero como va a sonar: con el aleatorio puesto no es como se ve."""
        c = self.pedir("Queue.getQueue")
        items, asi = {i["id"]: i for i in c["items"]}, c.get("playOrder") or {}
        if not items or set(asi.get("itemIds", [])) != set(items):
            return c["items"], c["currentIndex"]
        return [items[i] for i in asi["itemIds"]], asi["currentIndex"]

    def agregar(self, temas: list[dict], ya: bool = False) -> None:
        """Después de lo que él pidió y antes de lo que puso Lena por su cuenta; con `ya`, justo después de la que suena."""
        temas = self.completar(temas)
        with self._turno:
            if ya:
                self.pedir("Queue.addNext", tracks=temas)
            else:
                items, va = self.cola()
                donde = next((n for n, i in enumerate(items) if n > va and _id(i["track"]) in self._parecidas), len(items))
                self.pedir("Queue.addAt", tracks=temas, index=donde)
            self._parecidas -= {_id(t) for t in temas}

    def _como_va(self) -> dict:
        items, va = self.orden()
        e, desde = self._mirar(), max(0, va - 20)  # de una cola larga, lo que falta y algo de lo que ya pasó
        return {"temas": [i["track"] for i in items[desde:]], "va": va - desde, "segundo": e["segundo"], "suena": e["suena"] or e["cargando"]}

    def _alargar(self, items: list[dict], parecidas: list[dict]) -> None:
        """Con las que no estén ya."""
        hay = {_id(i["track"]) for i in items}
        if nuevas := [p for p in parecidas if _id(p) not in hay][:NUEVAS]:
            self.pedir("Queue.addToQueue", tracks=nuevas)
            self._parecidas |= {_id(p) for p in nuevas}

    def cuidar(self) -> None:
        """Se llama de vez en cuando: salta la que no suena, alarga la cola antes de que se acabe, y lo cierra si lleva rato callado."""
        if not self._puerta and not self.abierto():
            return self._oir_teclas(False)
        if self._esperando or not self._turno.acquire(blocking=False):
            return
        try:
            if perdido := not self._puerta:  # lo abrió otro programa de Lena, o dejó de contestar un momento
                if not self._tocar_la_puerta():
                    return
                logging.info("Encontré a Nuclear abierto: sigo pendiente de él")
                threading.Thread(target=self.al_abrir, daemon=True).start()
            e, self._oculto, ahora = self.estado(), bool(self._escondidos()), time.monotonic()
            if perdido:
                self.ultimo, self.callado = self.ultimo or e["suena"], ahora
            activa, esta = e["suena"] or e["cargando"] and self.ultimo, _id(e["cancion"] or {})
            self._oir_teclas(self.ultimo and (activa or ahora - self.callado < TECLAS) and self._oculto)
            if activa:
                self.anunciar()
            if not e["cargando"]:
                self._carga = None
            elif not self._carga or self._carga[0] != esta:
                self._carga = esta, ahora
            if self.ultimo and (e["fallo"] or self._carga and ahora - self._carga[1] > CARGANDO):
                if ahora < self._no_antes:
                    return
                if self._sola and esta == self._sola:  # pidió esa, no una parecida
                    self.pedir("Queue.clearQueue")
                    self._sola, self.ultimo, self._carga = "", False, None
                    threading.Thread(target=self.al_fallar, args=(nombre(e["cancion"]),), daemon=True).start()
                    return
                self._carga = None
                if self._descansos and self._primera:
                    self._volver_a_probar()
                elif not self._otro_intento() and ahora - self._avisado > 2 * 3600:
                    self._avisado = ahora
                    threading.Thread(target=self.al_fallar, args=("",), daemon=True).start()
                return
            if e["suena"]:
                self._fallas, self._sola, self.ultimo = 0, "", True
                if self._descansos and not self.en_archivo(e["cancion"]):  # esta sí la dio YouTube
                    self._descansos, self._primera = 0, ""
            if not activa:
                if time.monotonic() - self.callado > QUIETO and self._escondidos():
                    logging.info(f"Cierro {self.nombre}: lleva rato callado")
                    self._guardada = self._como_va()
                    self.cerrar()
                return
            self.callado = time.monotonic()
            if esta == self._vista:
                return
            if not self._se_acaba(QUEDAN):
                self._vista = esta
                return
            items = self.orden()[0]
        except Rechazada as e:
            logging.warning("Al cuidar la cola: %s", e)
            return
        finally:
            self._turno.release()
        if not items or time.monotonic() < self._otra_vez:
            return
        self._otra_vez = time.monotonic() + 60
        with contextlib.suppress(Rechazada):  # se busca sin el turno, para no hacer esperar una orden suya
            nuevas = self.parecidas(items[-1]["track"])
            with self._turno:
                if [i["id"] for i in self.orden()[0]] == [i["id"] for i in items]:
                    self._alargar(items, nuevas)
                    self._vista = esta

    def copiar_lista(self, nombre: str, temas: list[dict], antes: list[str] = ()) -> None:
        """Pone al día la lista de ese nombre. De lo que ya tenía solo quita lo que Lena puso (`antes`) y ya no está: lo que él agregó ahí es suyo."""
        id_ = next((x["id"] for x in self.pedir("Playlists.getIndex") or [] if x["name"] == nombre), None) or self.pedir("Playlists.createPlaylist", name=nombre)
        tiene = {_id(i["track"]): i["id"] for i in (self.pedir("Playlists.getPlaylist", id=id_) or {}).get("items", [])}
        quiere = {_id(t): t for t in temas}
        if sobran := [i for k, i in tiene.items() if k in set(antes) - set(quiere)]:
            self.pedir("Playlists.removeTracks", playlistId=id_, itemIds=sobran)
        faltan = [t for k, t in quiere.items() if k not in tiene]
        for n in range(0, len(faltan), 100):
            self.pedir("Playlists.addTracks", 30, playlistId=id_, tracks=faltan[n:n + 100])


if __name__ == "__main__":
    Nuclear().mostrar()
