"""El tocadiscos de Lena: un Zen aparte y sin ventana donde suena YouTube Music.

Así no hay nada que abrir, cambiar ni traer al frente: el Zen de siempre ni se entera. Tiene su propio perfil en
`~/.lena/tocadiscos`, donde se entra a la cuenta una sola vez, y una extensión pequeña que recibe qué poner. Se maneja
además con los controles de Windows, como cualquier reproductor.
"""

import asyncio
import contextlib
import io
import itertools
import json
import logging
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from concurrent.futures import Future
from concurrent.futures import TimeoutError as Tarde
from pathlib import Path

import psutil

from comun import DATOS, LINUX, SIN_VENTANA, Rechazada, escribir_json, leer_json
from sistema import ZEN

PERFIL = DATOS / "tocadiscos"
EXTENSION = Path(__file__).with_name("tocadiscos")
NOMBRE = "tocadiscos@lena.local"
ENTRAR = ("https://accounts.google.com/ServiceLogin?service=youtube&passive=true&continue=https%3A%2F%2Fwww.youtube.com%2Fsignin%3F"
          "action_handle_signin%3Dtrue%26app%3Ddesktop%26next%3Dhttps%253A%252F%252Fmusic.youtube.com%252F")
PORTADA = "https://music.youtube.com/"
QUIETO = 15 * 60  # segundos callado hasta cerrarlo, que ocupa memoria
ABRIENDO = 25     # segundos que se le dan para abrir: si le piden otra cosa mientras tanto, se espera en vez de empezar de cero
PUERTO = 8765
_AJUSTES = {
    "media.autoplay.default": 0, "media.autoplay.blocking_policy": 0, "dom.disable_beforeunload": True,
    "xpinstall.signatures.required": False, "extensions.autoDisableScopes": 0,  # la extensión es de Lena, no de la tienda
    "browser.startup.page": 0, "browser.sessionstore.resume_from_crash": False, "browser.aboutwelcome.enabled": False,
    "browser.shell.checkDefaultBrowser": False, "zen.welcome-screen.seen": True, "app.update.auto": False,
    "dom.ipc.processCount": 1, "fission.autostart": False, "dom.ipc.processPrelaunch.enabled": False,  # para una sola página, menos memoria
    "browser.tabs.remote.separatePrivilegedContentProcess": False,
    "datareporting.policy.dataSubmissionEnabled": False, "toolkit.telemetry.reportingpolicy.firstRun": False,
}
_turno = threading.Lock()


def se_puede() -> bool:
    return bool(ZEN)


class Tocadiscos:
    def __init__(self):
        self.ciclo: asyncio.AbstractEventLoop | None = None
        self.canal = None          # la extensión, cuando está conectada
        self.suena = False
        self.callado = 0.0         # desde cuándo
        self.ultima = ""           # lo último que puso, por si hay que volver a abrirlo
        self.entrando = False      # tiene la ventana abierta para entrar a su cuenta
        self.al_entrar = lambda: None
        self._antes = ""           # qué canción sonaba antes de la última que puso
        self.pista: dict = {}      # lo que dice la página: {"id", "titulo", "artista", "suena", "cuando"}
        self._algo = threading.Condition()
        self._lanzado = -ABRIENDO  # cuándo se abrió
        self._numeros, self._pedidos = itertools.count(1), {}

    # ---------- La extensión ----------

    def origen(self) -> str:
        """Con qué nombre llega la extensión. Ninguna página web puede hacerse pasar por ella."""
        return f"moz-extension://{self._ficha()['origen']}"

    def _ficha(self) -> dict:
        ficha = leer_json(PERFIL / "lena.json", {"origen": "", "cuenta": False})
        if not ficha["origen"]:
            PERFIL.mkdir(parents=True, exist_ok=True)
            ficha["origen"] = str(uuid.uuid4())
            escribir_json(PERFIL / "lena.json", ficha)
        return ficha

    def con_cuenta(self) -> bool:
        return (PERFIL / "lena.json").exists() and self._ficha()["cuenta"]

    def llego(self, canal) -> None:
        with self._algo:
            self.ciclo, self.canal, self.callado = asyncio.get_running_loop(), canal, time.monotonic()
            self._algo.notify_all()

    def se_fue(self, canal) -> None:
        if self.canal is canal:
            self._olvidar()

    def _olvidar(self) -> None:
        self.canal, self.suena, self.entrando, self.pista = None, False, False, {}
        while self._pedidos:
            self._pedidos.popitem()[1].set_result({"espera": True})

    def recibir(self, m: dict) -> None:
        if isinstance(m.get("suena"), bool):
            self.suena, self.callado = m["suena"], time.monotonic()
        if isinstance(m.get("pista"), dict):
            with self._algo:
                self.pista = {**m["pista"], "cuando": time.monotonic()}
                self._algo.notify_all()
        if pedido := self._pedidos.pop(m.get("respuesta"), None):
            pedido.set_result(m)
        if isinstance(m.get("cuenta"), bool) and m["cuenta"] != self.con_cuenta():
            escribir_json(PERFIL / "lena.json", self._ficha() | {"cuenta": m["cuenta"]})
        if m.get("cuenta") and self.entrando:
            self.entrando = False
            self.al_entrar()

    def _mandar(self, **orden) -> bool:
        if not (canal := self.canal) or not self.ciclo:
            return False
        try:
            asyncio.run_coroutine_threadsafe(canal.send_json(orden), self.ciclo).result(3)
            return True
        except Exception:  # se cerró justo ahora
            self.se_fue(canal)
            return False

    # ---------- El programa ----------

    def _preparar(self) -> None:
        ficha = self._ficha()
        ajustes = _AJUSTES | {"extensions.webextensions.uuids": json.dumps({NOMBRE: ficha["origen"]})}
        (PERFIL / "user.js").write_text("".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in ajustes.items()), encoding="utf-8")
        (PERFIL / "extensions").mkdir(exist_ok=True)
        armada = io.BytesIO()
        with zipfile.ZipFile(armada, "w") as z:
            for p in sorted(EXTENSION.iterdir()):
                z.writestr(zipfile.ZipInfo(p.name), p.read_text(encoding="utf-8").replace("PUERTO = 8765", f"PUERTO = {PUERTO}"))
        puesta = PERFIL / f"extensions/{NOMBRE}.xpi"
        if not puesta.exists() or puesta.read_bytes() != armada.getvalue():  # si es la misma, Zen no pierde tiempo revisándola
            puesta.write_bytes(armada.getvalue())

    def _procesos(self) -> list[psutil.Process]:
        suyos = []
        for p in psutil.process_iter(["name", "cmdline"]):
            if (p.info["name"] or "").lower().startswith("zen") and str(PERFIL) in (p.info["cmdline"] or []):
                with contextlib.suppress(psutil.Error):  # puede terminar mientras se mira
                    suyos += [p, *p.children(recursive=True)]
        return suyos

    def _lanzar(self, url: str, a_la_vista: bool = False) -> None:
        self.cerrar()
        self._preparar()
        self._lanzado = time.monotonic()
        subprocess.Popen([*ZEN, "--profile", str(PERFIL), *([] if a_la_vista else ["--headless"]), url], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0 if a_la_vista else SIN_VENTANA, start_new_session=LINUX)

    def _listo(self) -> bool:
        """Si está abierto, o termina de abrir en un momento."""
        if not se_puede():
            raise Rechazada("Falta instalar Zen para poner música.")
        if self.entrando and self._procesos():
            raise Rechazada("Está abierta la ventana para entrar a YouTube Music. Que termine ahí, o que la cierre.")
        if not self.canal and (falta := self._lanzado + ABRIENDO - time.monotonic()) > 0 and self._procesos():
            with self._algo:
                self._algo.wait_for(lambda: self.canal, falta)
        return self.canal is not None

    def poner(self, url: str) -> bool:
        """Cierto si ya estaba abierto; si no, tarda unos segundos más en sonar."""
        with _turno:
            self.ultima, self._antes = url, self.pista.get("id", "")
            if self._listo() and self._mandar(orden="poner", url=url):
                return True
            self._lanzar(url)
            return False

    def esperar(self, id_: str, desde: float, segundos: float = ABRIENDO) -> bool:
        """Hasta que suene lo que se puso después de `desde`: esa, o cualquiera que no fuera la de antes, porque a veces
        la página cambia una canción por otra versión suya."""
        def suena() -> bool:
            return bool(self.pista.get("suena")) and self.pista["cuando"] >= desde

        with self._algo:
            return self._algo.wait_for(lambda: suena() and (self.pista["id"] == id_ or self.pista["id"] != self._antes), segundos) or suena()

    def pedir(self, ruta: str, cuerpo: dict) -> dict:
        """Un pedido a YouTube Music hecho desde su propia página, con la cuenta que tenga abierta."""
        with _turno:
            if not self._listo():
                self._lanzar(PORTADA)
        self.callado = time.monotonic()  # que no se cierre a mitad de esto
        limite = self.callado + ABRIENDO
        while time.monotonic() < limite and (self.canal or self._lanzado > 0):
            n, respuesta = next(self._numeros), Future()
            self._pedidos[n] = respuesta
            if not self._mandar(orden="pedir", n=n, ruta=ruta, cuerpo=cuerpo):
                self._pedidos.pop(n, None)
                time.sleep(0.3)
                continue
            try:
                r = respuesta.result(15)
            except Tarde:
                self._pedidos.pop(n, None)
                break
            if r.get("espera"):  # la página todavía está cargando
                time.sleep(0.4)
                continue
            if "datos" not in r:
                logging.warning("YouTube Music, desde su página: %s", r.get("error"))
                raise Rechazada("YouTube Music no lo permitió.")
            return json.loads(r["datos"])
        raise Rechazada("YouTube Music no contestó.")

    def entrar(self) -> None:
        """Lo abre a la vista, para que su dueño entre a su cuenta. La contraseña la escribe en la página de Google."""
        if not se_puede():
            raise Rechazada("Falta instalar Zen.")
        with _turno:
            self._lanzar(ENTRAR, a_la_vista=True)
            self.entrando = True

    def salir(self) -> None:
        """Olvida la cuenta: borra el perfil entero, que no tiene nada más."""
        with _turno:
            self.cerrar()
            shutil.rmtree(PERFIL, ignore_errors=True)

    def cerrar(self) -> None:
        """Por las buenas, para que guarde la sesión; si no responde, a la fuerza."""
        if self._mandar(orden="cerrar"):
            limite = time.monotonic() + 5
            while self._procesos() and time.monotonic() < limite:
                time.sleep(0.1)
        for p in self._procesos():
            with contextlib.suppress(psutil.Error):
                p.kill()
        self._olvidar()
        self._lanzado = -ABRIENDO  # si alguien esperaba que abriera, que no siga

    def descansar(self, quieto: float = QUIETO) -> None:
        """Lo cierra si lleva rato callado. Se llama de vez en cuando."""
        if self.canal and not self.suena and not self.entrando and time.monotonic() - self.callado > quieto:
            logging.info("Cierro el tocadiscos: lleva rato callado")
            with _turno:
                self.cerrar()


TOCADISCOS = Tocadiscos()
