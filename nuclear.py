"""Nuclear, el reproductor abierto donde suena la música que pone Lena.

Lena escoge las canciones, con su grabación exacta, y Nuclear las hace sonar con su propia cola. Se maneja por su puerta para
asistentes (MCP), que solo atiende a este PC: ni mouse, ni teclado. Abre en otro escritorio de Windows, así que nunca sale al frente; para verlo, se
vuelve a abrir en el de siempre y sigue por donde iba. Si no está o falla, suena en el tocadiscos.

Ejecutado solo, muestra Nuclear: es lo que hace su acceso del menú Inicio.
"""

import contextlib
import json
import logging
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
SONANDO = 15         # y para que suene
PRIMERA = 90         # la primera vez, además, baja lo que saca el sonido de YouTube
QUIETO = 30 * 60     # segundos callado hasta cerrarlo, que ocupa memoria
TECLAS = 10 * 60     # segundos en pausa en que las teclas multimedia siguen siendo suyas
SALTO = 1.5          # segundos de diferencia con lo anunciado para volver a decir por dónde va
DESCANSO = 10 * 60   # después de fallar, segundos en que ni se intenta: esperar otra vez para nada cansa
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


class Nuclear:
    def __init__(self):
        self._turno = threading.RLock()
        self._puerta, self._sesion, self._n = "", "", 0
        self.callado = time.monotonic()  # desde cuándo
        self.ultimo = False              # si lo último que puso o manejó Lena fue aquí
        self._no_antes = 0.0
        self._vista = ""                 # la canción de la última vez que se miró la cola
        self._guardada: dict = {}        # lo que sonaba cuando se cerró por llevar rato callado
        self._parecidas: set[str] = set()  # las que agregó Lena por su cuenta: lo que él pida va antes
        self._teclas = None
        self._anuncio, self._anunciando, self._novedad = None, threading.Lock(), threading.Event()
        self._oculto = False             # suena donde Windows no lo cuenta
        self._otra_vez = 0.0             # antes no se vuelven a buscar parecidas
        self.parecidas = lambda p: []    # el catálogo las pone, estas dos
        self.al_abrir = lambda: None

    def sirve(self) -> bool:
        return se_puede() and time.monotonic() > self._no_antes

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
            while not self._tocar_la_puerta():
                if time.monotonic() > limite:
                    raise Rechazada("Nuclear no terminó de abrir.")
                time.sleep(0.1)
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
                self.poner(**sonaba)

    def cerrar(self) -> None:
        """Solo si está escondido."""
        for p in self._escondidos():
            with contextlib.suppress(psutil.Error):
                p.terminate()
                p.wait(5)
        self._puerta = ""
        self._oir_teclas(False)
        self._novedad.set()

    def _oir_teclas(self, si: bool) -> None:
        if si and not self._teclas:
            import escondido

            self._teclas = escondido.Teclas(self._oprimio)
        if self._teclas:
            self._teclas.poner() if si else self._teclas.quitar()

    def _oprimio(self, tecla: str) -> None:
        try:
            self.mandar(("pausar" if self.suena() else "reanudar") if tecla == "alternar" else tecla)
        except Rechazada as e:
            logging.warning("La tecla multimedia: %s", e)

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
            dicho, iba, cuando = None, 0.0, 0.0
            while self._puerta and self._oculto:
                self._novedad.clear()
                e, ahora = self.estado(), time.monotonic()
                if p := e["cancion"]:
                    esta = _id(p), e["suena"], e["duracion"]
                    if esta != dicho or abs(iba + (ahora - cuando) * e["suena"] - e["segundo"]) > SALTO:
                        dicho, iba, cuando = esta, e["segundo"], ahora
                        foto = next((f["url"] for f in p.get("artwork", {}).get("items", []) if f.get("url")), "")
                        self._anuncio.con_foto(foto, p["title"], _artistas(p), e["suena"], e["segundo"], e["duracion"])
                else:
                    dicho = self._anuncio.quitar()
                self._novedad.wait(1 if e["suena"] else 3)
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
        """{"suena", "pausada", "fallo", "cancion": la pista o None, "duracion"}. Si no está abierto, nada suena."""
        try:
            como, item = self.pedir("Playback.getState", 5), self.pedir("Queue.getCurrentItem", 5) or {}
        except Rechazada:
            return {"suena": False, "pausada": False, "fallo": False, "cancion": None, "duracion": 0, "segundo": 0}
        return {"suena": como["status"] == "playing", "pausada": como["status"] == "paused", "fallo": item.get("status") == "error", "cancion": item.get("track"),
                "duracion": round(como.get("duration") or 0), "segundo": como.get("seek") or 0}

    def leer(self) -> dict | None:
        """Qué suena, como lo dice `sonando.Lector`: a este Windows no lo ve."""
        if not self._puerta or not (e := self.estado())["suena"] or not (p := e["cancion"]):
            return None
        return {"titulo": p["title"], "artista": _artistas(p), "cuadrada": True,
                "duracion": e["duracion"]}

    def poner(self, temas: list[dict], va: int = 0, segundo: float = 0, suena: bool = True) -> None:
        """Cambia la cola por estas y espera a que suene la que va. Si no se pudo, lo dice y lo deja callado."""
        with self._turno:
            try:
                self.abrir()
                self.pedir("Queue.clearQueue")
                self.pedir("Playback.setShuffleEnabled", enabled=False)
                self.pedir("Playback.setRepeatMode", mode="off")
                self.pedir("Queue.addToQueue", tracks=temas[:MAXIMO])
                if va:
                    self.pedir("Queue.goToIndex", index=va)
                self._vista, self._guardada, self._parecidas, self._otra_vez = "", {}, set(), 0.0
                if suena:
                    self.pedir("Playback.play")
                    self._esperar()
                    if segundo > 1:
                        self.pedir("Playback.seekTo", seconds=segundo)
            except Rechazada:
                self._no_antes = time.monotonic() + DESCANSO
                raise
            self.ultimo, self.callado = True, time.monotonic()
        self.anunciar()
        threading.Thread(target=self.cuidar, name="la cola", daemon=True).start()

    def _esperar(self) -> None:
        limite = time.monotonic() + (SONANDO if (SUYO / "ytdlp").exists() else PRIMERA)
        while time.monotonic() < limite:
            item, como = self.pedir("Queue.getCurrentItem") or {}, self.pedir("Playback.getState")
            if item.get("status") == "error":
                break
            if como["status"] == "playing" and como["seek"] > 0 and item.get("status") == "success":
                return
            time.sleep(0.12)
        logging.warning("Nuclear no pudo poner la canción: %s", item.get("error") or "tardó demasiado")
        self.pedir("Queue.clearQueue")
        self.ultimo = False
        raise Rechazada("Nuclear no pudo ponerla.")

    def mandar(self, accion: str) -> bool:
        """Pausar, reanudar, siguiente o anterior. Falso si no le toca a él, porque lo que suena es otra cosa."""
        if accion not in ("pausar", "reanudar", "siguiente", "anterior") or not (self._puerta or self._guardada):
            return False
        with self._turno:
            e = self.estado()
            if accion == "pausar":
                if e["suena"]:
                    self.pedir("Playback.pause")
                    self.ultimo, self.callado = True, time.monotonic()
                    self._novedad.set()
                return e["suena"]
            if not e["suena"] and not self.ultimo or accion == "reanudar" and e["suena"]:
                return False
            if not e["cancion"]:
                if not self._guardada:
                    return False
                self.poner(**self._guardada | {"suena": True})
            if accion != "reanudar":
                items, va = self.cola()
                if accion == "siguiente" and va + 1 >= len(items):
                    self._alargar(items, self.parecidas(items[-1]["track"]))
                self.pedir("Queue.goToNext" if accion == "siguiente" else "Queue.goToPrevious")
            self.pedir("Playback.play")
            self.ultimo = True
            self.anunciar()
            return True

    def cola(self) -> tuple[list[dict], int]:
        """(lo que hay en la cola, cuál suena)."""
        c = self.pedir("Queue.getQueue")
        return c["items"], c["currentIndex"]

    def agregar(self, temas: list[dict], ya: bool = False) -> None:
        """Después de lo que él pidió y antes de lo que puso Lena por su cuenta; con `ya`, justo después de la que suena."""
        with self._turno:
            items, va = self.cola()
            donde = va + 1 if ya else next((n for n, i in enumerate(items) if n > va and _id(i["track"]) in self._parecidas), len(items))
            self.pedir("Queue.addAt", tracks=temas, index=donde)
            self._parecidas -= {_id(t) for t in temas}

    def _como_va(self) -> dict:
        items, va = self.cola()
        como = self.pedir("Playback.getState")
        return {"temas": [i["track"] for i in items], "va": va, "segundo": como["seek"], "suena": como["status"] == "playing"}

    def _alargar(self, items: list[dict], parecidas: list[dict]) -> None:
        """Con las que no estén ya."""
        hay = {_id(i["track"]) for i in items}
        if nuevas := [p for p in parecidas if _id(p) not in hay][:NUEVAS]:
            self.pedir("Queue.addToQueue", tracks=nuevas)
            self._parecidas |= {_id(p) for p in nuevas}

    def cuidar(self) -> None:
        """Se llama de vez en cuando: salta la que no suena, alarga la cola antes de que se acabe, y lo cierra si lleva rato callado."""
        if not self._puerta:
            return self._oir_teclas(False)
        if not self._turno.acquire(blocking=False):
            return
        try:
            e, self._oculto = self.estado(), bool(self._escondidos())
            self._oir_teclas(self.ultimo and (e["suena"] or time.monotonic() - self.callado < TECLAS) and self._oculto)
            if e["suena"]:
                self.anunciar()
            if e["fallo"]:
                logging.warning("Nuclear no pudo con una canción de la cola: sigo con la otra")
                self.pedir("Queue.goToNext")
                self.pedir("Playback.play")
                return
            if not e["suena"]:
                if time.monotonic() - self.callado > QUIETO and self._escondidos():
                    logging.info("Cierro Nuclear: lleva rato callado")
                    self._guardada = self._como_va()
                    self.cerrar()
                return
            self.callado = time.monotonic()
            if (esta := _id(e["cancion"] or {})) == self._vista:
                return
            items, va = self.cola()
            if len(items) - va > QUEDAN or self.pedir("Playback.getRepeatMode") != "off":
                self._vista = esta
                return
        except Rechazada as e:
            logging.warning("Al cuidar la cola: %s", e)
            return
        finally:
            self._turno.release()
        if time.monotonic() < self._otra_vez:
            return
        self._otra_vez = time.monotonic() + 60
        with contextlib.suppress(Rechazada):  # se busca sin el turno, para no hacer esperar una orden suya
            nuevas = self.parecidas(items[-1]["track"])
            with self._turno:
                if [i["id"] for i in self.cola()[0]] == [i["id"] for i in items]:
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


NUCLEAR = Nuclear()

if __name__ == "__main__":
    NUCLEAR.mostrar()
