"""Pear, donde suena la música con su cuenta de YouTube Music: la página de verdad, en un programa aparte y escondido.

Es Pear Desktop, de código abierto, con una puerta que le hicimos para Lena (`pear-lena/`): solo atiende a este PC y a quien traiga la clave. Entiende
las mismas órdenes que Nuclear, así que aquí va solo lo que cambia. Él entra a su cuenta en la ventana de Pear; Lena no ve la contraseña ni las cookies:
lo de su cuenta se lo pide a la página, y ella contesta.

Ejecutado solo, muestra Pear.
"""

import contextlib
import json
import logging
import secrets
import subprocess
import threading
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl

import nuclear
from comun import DATOS, LINUX, Rechazada, escribir_json, leer_json

EXE = DATOS / "programas/Pear/Pear.exe"
SUYO = DATOS / "pear"  # su configuración y su sesión
PAGINA = Path(__file__).with_name("pear-lena") / "pagina.js"
PUERTO = 26540
ME_GUSTA = "Me gusta"
MIRAR_CUENTA = 20  # segundos


def se_puede() -> bool:
    return not LINUX and EXE.is_file()


class Pear(nuclear.Nuclear):
    nombre = "Pear"

    def __init__(self):
        super().__init__()
        self._clave = ""
        self._cuenta = (SUYO / "con-cuenta").exists()
        self._miro_cuenta = 0.0
        self.al_entrar = lambda: None

    def sirve(self) -> bool:
        return se_puede()

    # ---------- La puerta ----------

    def _decir(self, orden: str, datos: dict, segundos: float = 15):
        import requests

        r = requests.post(f"http://127.0.0.1:{PUERTO}/", json={"orden": orden, "datos": datos}, headers={"X-Lena": self._clave}, timeout=(0.6, segundos))
        d = r.json()
        if r.status_code != 200:
            raise Rechazada(str(d.get("error", "")))
        return d["da"]

    def _tocar_la_puerta(self) -> bool:
        self._puerta = ""
        self._clave = leer_json(SUYO / "config.json", {}).get("plugins", {}).get("lena", {}).get("clave", "")
        if self._clave and self.abierto():
            with contextlib.suppress(OSError, ValueError, Rechazada):
                if self._decir("saludo", {}, 3)["lista"]:
                    self._puerta = "abierta"
        return bool(self._puerta)

    def pedir(self, metodo: str, segundos: float = 15, **datos):
        if metodo.startswith("Playlists."):
            return getattr(self, "_" + metodo.partition(".")[2])(**datos)
        with self._turno:
            for intento in range(2):
                if not self._puerta and not self._tocar_la_puerta():
                    raise Rechazada("Pear no está abierto.")
                try:
                    return self._decir(metodo, datos, segundos)
                except (OSError, ValueError) as e:
                    self._puerta = ""
                    if intento:
                        logging.warning("Pear no contestó a %s: %s", metodo, type(e).__name__)
                        raise Rechazada("Pear no contestó.")
                except Rechazada as e:
                    if "sin-pagina" in str(e):  # está recargando, o él está entrando a su cuenta
                        self._puerta = ""
                    logging.warning("Pear no pudo con %s: %s", metodo, str(e)[:200])
                    raise Rechazada("Pear no pudo hacer eso.")

    # ---------- El programa ----------

    def _procesos(self) -> list:
        return [p for p in nuclear.psutil.process_iter(["exe"]) if p.info["exe"] and Path(p.info["exe"]) == EXE]

    def _preparar(self) -> None:
        d = leer_json(SUYO / "config.json", {})
        d["options"] = {"language": "es", "appVisible": True} | d.get("options", {}) | {"autoUpdates": False, "resumeOnStart": False, "startAtLogin": False}  # la oficial borraría la nuestra
        suyo = d.setdefault("plugins", {}).get("lena", {})
        d["plugins"]["lena"] = {"enabled": True, "puerto": PUERTO, "clave": suyo.get("clave") or secrets.token_urlsafe(32), "pagina": str(PAGINA)}
        SUYO.mkdir(parents=True, exist_ok=True)
        escribir_json(SUYO / "config.json", d)

    def _se_ve(self) -> bool:
        v = self._decir("ventana", {}, 3)
        return v["visible"]

    def _escondidos(self) -> list:
        hay = self._procesos()
        try:
            return hay if hay and not self._se_ve() else []
        except (OSError, ValueError, Rechazada):
            return hay

    def abrir(self, a_la_vista: bool = False) -> None:
        with self._turno:
            if self._puerta and self.abierto() or self._tocar_la_puerta():
                return
            if nuevo := not self.abierto():
                self._preparar()
                subprocess.Popen([str(EXE)] + ["--escondida"] * (not a_la_vista), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=EXE.parent)
            limite = time.monotonic() + nuclear.ABRIENDO
            while not self._tocar_la_puerta():
                if time.monotonic() > limite:
                    raise Rechazada("Pear no terminó de abrir: puede ser el internet, o que esté a medio entrar a su cuenta.")
                time.sleep(0.2)
            self.callado, self._vista = time.monotonic(), ""
            self._mirar_cuenta()
            if nuevo:
                threading.Thread(target=self.al_abrir, daemon=True).start()

    def mostrar(self, pagina: str = "") -> None:
        """La misma ventana, que estaba escondida: lo que suena no se corta."""
        if not self.abierto():
            self._preparar()
            subprocess.Popen([str(EXE)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=EXE.parent)
        else:
            self._tocar_la_puerta()
            try:
                self._decir("ventana", {"que": "ver"}, 5)
            except (OSError, ValueError, Rechazada):
                raise Rechazada("Pear no contestó.")
        if pagina == "/lyrics":
            self.abrir()
            self.pedir("Pagina.letra")

    def cerrar(self) -> None:
        if hay := self._escondidos():
            with contextlib.suppress(OSError, ValueError, Rechazada):
                self._decir("salir", {}, 3)
            _, quedan = nuclear.psutil.wait_procs(hay, 6)
            for p in quedan:
                with contextlib.suppress(nuclear.psutil.Error):
                    p.kill()
        self._puerta = ""

    def retomar(self) -> None:
        """Si Lena se cerró y él quedó sonando, sigue: no hace falta tocarlo."""
        with contextlib.suppress(Rechazada):
            if self._tocar_la_puerta():
                self.ultimo = self.suena()

    def volumen(self, porcentaje: int | None = None) -> int | None:
        if porcentaje is not None:
            self.pedir("Volumen.poner", de=porcentaje)
        return round(self.pedir("Volumen.ver"))

    def _volver(self, iba: dict) -> bool:
        return self.poner(**iba)

    def _oir_teclas(self, si: bool) -> None:
        """Pear está en el escritorio de siempre: Windows ya le da las teclas y cuenta lo que suena."""

    def anunciar(self) -> None:
        pass

    def poner(self, temas: list[dict], va: int = 0, segundo: float = 0, suena: bool = True) -> bool:
        if not suena:
            self.abrir()
            self.pedir("Playback.callada")
        ya = super().poner(temas, va, segundo, suena)
        if not suena:
            self.pedir("Playback.callada")
        return ya

    # ---------- Su cuenta ----------

    def con_cuenta(self) -> bool:
        return self._cuenta

    def guarda_listas(self) -> bool:
        return self._cuenta and self.abierto()

    def _mirar_cuenta(self) -> None:
        self._miro_cuenta = time.monotonic()
        try:
            hay = bool(self.pedir("Cuenta.hay", 5))
        except Rechazada:
            return
        if hay != self._cuenta:
            self._cuenta = hay
            (SUYO / "con-cuenta").touch() if hay else (SUYO / "con-cuenta").unlink(missing_ok=True)
            logging.info("Pear quedó %s", "con su cuenta" if hay else "sin cuenta")
            if hay:
                threading.Thread(target=self.al_entrar, daemon=True).start()

    def cuidar(self) -> None:
        if (self._puerta or self.abierto()) and time.monotonic() - self._miro_cuenta > MIRAR_CUENTA:
            if self._puerta or self._tocar_la_puerta():
                self._mirar_cuenta()
        super().cuidar()

    def en_la_cuenta(self, camino: str, cuerpo: dict) -> dict:
        """Un pedido a YouTube Music, hecho por la página donde él entró."""
        self.abrir()
        camino, _, mas = camino.partition("?")
        cuerpo = {k: v for k, v in cuerpo.items() if k != "context"} | {{"ctoken": "continuation"}.get(k, k): v for k, v in parse_qsl(mas.lstrip("&")) if k in ("ctoken", "continuation")}
        return self.pedir("Cuenta.pedir", 40, camino="/" + camino, cuerpo=cuerpo)

    @lru_cache(maxsize=1)
    def biblioteca(self):
        from ytmusicapi import YTMusic

        class EnPear(YTMusic):
            def _check_auth(self) -> None:
                pass

            def _send_request(self, endpoint: str, body: dict, additionalParams: str = "") -> dict:
                return PEAR.en_la_cuenta(endpoint + "?" * bool(additionalParams) + additionalParams.lstrip("&"), body)

        return EnPear(language="en")

    def _con_errores(self, metodo: str, *a, **k):
        import requests
        from ytmusicapi.exceptions import YTMusicError

        if not self._cuenta:
            raise Rechazada("Falta que él entre a su cuenta en la ventana de Pear.")
        try:
            return getattr(self.biblioteca(), metodo)(*a, **k)
        except (YTMusicError, requests.RequestException, KeyError, IndexError, TypeError, ValueError) as e:
            logging.warning("La cuenta, en %s: %s", metodo, type(e).__name__)
            raise Rechazada("YouTube Music no dejó hacer eso, o cambió por dentro.")

    def _getIndex(self) -> list[dict]:
        return [{"id": x["playlistId"], "name": x["title"]} for x in self._con_errores("get_library_playlists", 100) if x.get("playlistId") not in (None, "LM", "SE")] if self._cuenta else []

    def _getPlaylist(self, id: str) -> dict:
        import catalogo

        temas = self._con_errores("get_playlist", id, 500)["tracks"]
        return {"items": [{"id": t.get("setVideoId", ""), "track": catalogo.como_pista(t)} for t in temas if t.get("videoId") and t.get("title")]}

    def copiar_lista(self, nombre: str, temas: list[dict], antes: list[str] = ()) -> None:
        """Igual que en Nuclear, pero la lista queda en su cuenta, y privada."""
        quiere, id_ = [t["source"]["id"] for t in temas], None
        sobran = set(antes) - set(quiere)
        if nombre == ME_GUSTA:
            for v, como in [*((v, "LIKE") for v in reversed(quiere) if v not in set(antes)), *((v, "INDIFFERENT") for v in sobran)]:
                self._con_errores("rate_song", v, como)
            return
        id_ = next((x["id"] for x in self._getIndex() if x["name"] == nombre), None)
        if not id_:
            self._con_errores("create_playlist", nombre, "", "PRIVATE", quiere)
            return
        tiene = [t for t in self._con_errores("get_playlist", id_, None)["tracks"] if t.get("videoId")]
        if fuera := [t for t in tiene if t["videoId"] in sobran and t.get("setVideoId")]:
            self._con_errores("remove_playlist_items", id_, fuera)
        if faltan := [v for v in dict.fromkeys(quiere) if v not in {t["videoId"] for t in tiene}]:
            self._con_errores("add_playlist_items", id_, faltan)


PEAR = Pear()

if __name__ == "__main__":
    PEAR.mostrar()
