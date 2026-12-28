"""Hablarle al PC desde el celular, por un bot de Telegram que es solo suyo: texto, notas de voz, fotos y archivos.

Es el PC el que pregunta si hay mensajes: no se abre ningún puerto ni hay que tocar el router, y sirve también fuera de la casa.
Solo le hace caso a la cuenta que escribió el código que Lena muestra en su pantalla. La clave del bot la pega él en Ajustes y
queda cifrada; aquí nunca se escribe en el registro.
"""

import contextlib
import io
import json
import logging
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import sistema
from comun import DATOS, Rechazada, escribir_json, leer_json

API = "https://api.telegram.org"
CLAVE = DATOS / "telegram.clave"
ESTADO = DATOS / "telegram.json"  # quién es él y por qué mensaje iba
VIEJO = 10 * 60          # segundos: lo que escribió con el PC apagado no se hace horas después
CODIGO_DURA, INTENTOS = 15 * 60, 5
BAJA, SUBE = 20_000_000, 50_000_000  # lo más grande que Telegram deja recibir y mandar a un bot
LARGO = 4000


def _aire(orden: str) -> int:
    return 60 if orden == "getUpdates" else 120 if orden.startswith("send") else 20


def _multipartes(datos: dict, campo: str, nombre: str, contenido: bytes) -> tuple[bytes, str]:
    raya = uuid.uuid4().hex
    partes = [f'--{raya}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in datos.items()]
    limpio = re.sub(r'["\r\n]', "_", nombre)
    partes += [f'--{raya}\r\nContent-Disposition: form-data; name="{campo}"; filename="{limpio}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode(),
               contenido, f"\r\n--{raya}--\r\n".encode()]
    return b"".join(partes), f"multipart/form-data; boundary={raya}"


def oir(datos: bytes):
    """Una nota de voz como la quiere el oído: una sola pista, a 16 000 muestras por segundo."""
    import av
    import numpy as np

    try:
        with av.open(io.BytesIO(datos)) as c:
            pasar = av.AudioResampler("flt", "mono", 16_000)
            pedazos = [p.to_ndarray().ravel() for cuadro in c.decode(audio=0) for p in pasar.resample(cuadro)]
    except (av.FFmpegError, IndexError):
        raise Rechazada("No pude oír esa nota de voz.") from None
    return np.concatenate(pedazos).astype(np.float32) if pedazos else np.zeros(0, np.float32)


class Telegrama:
    def __init__(self, al_llegar, al_responder, al_cambiar):
        self.al_llegar = al_llegar        # (texto, nota de voz o None, archivo o None), desde el hilo de aquí
        self.al_responder = al_responder  # (id del permiso, sí o no)
        self.al_cambiar = al_cambiar      # para que Ajustes lo muestre
        self.codigo, self._vence, self._fallidos = "", 0.0, 0
        self.fallo = ""
        self._clave = ""
        self._vuelta = 0  # cambia al conectar o desconectar: el hilo viejo se da cuenta y termina

    # ---------- Conectar ----------

    def datos(self) -> dict:
        return leer_json(ESTADO, {"dueno": 0, "bot": "", "visto": 0})

    def lista(self) -> bool:
        return bool(self._clave and self.datos()["dueno"])

    def para_ajustes(self) -> dict:
        d = self.datos()
        return {"conectado": bool(self._clave), "bot": d["bot"], "vinculado": bool(d["dueno"]), "codigo": self.codigo if self._clave and not d["dueno"] else "", "fallo": self.fallo}

    def iniciar(self) -> None:
        with contextlib.suppress(OSError, Rechazada):
            self._clave = sistema.leer_secreto(CLAVE)
        if self._clave:
            self._escuchar()

    def conectar(self, clave: str) -> None:
        """La clave solo se guarda si funciona."""
        clave = clave.strip()
        if not re.fullmatch(r"\d{5,}:[\w-]{30,}", clave):
            raise Rechazada("Eso no parece la clave de un bot. BotFather la da así: unos números, dos puntos y muchas letras.")
        yo = self.pedir("getMe", clave=clave)
        self.pedir("deleteWebhook", clave=clave)  # si el bot era de otra cosa, con eso puesto no contesta aquí
        CLAVE.parent.mkdir(parents=True, exist_ok=True)
        sistema.guardar_secreto(CLAVE, clave)
        escribir_json(ESTADO, {"dueno": 0, "bot": yo.get("username", ""), "visto": 0})
        self._clave, self.fallo = clave, ""
        self.otro_codigo()
        self._escuchar()

    def desconectar(self) -> None:
        self._vuelta += 1
        self._clave = self.codigo = self.fallo = ""
        CLAVE.unlink(missing_ok=True)
        ESTADO.unlink(missing_ok=True)

    def otro_codigo(self) -> None:
        self.codigo, self._vence, self._fallidos = f"{secrets.randbelow(10**6):06}", time.monotonic() + CODIGO_DURA, 0

    # ---------- Hablar con Telegram ----------

    def pedir(self, orden: str, datos: dict | None = None, clave: str = "", archivo: tuple[str, str, bytes] | None = None):
        """`archivo`: (campo, nombre, contenido)."""
        datos = datos or {}
        cuerpo, tipo = _multipartes(datos, *archivo) if archivo else (json.dumps(datos).encode(), "application/json")
        pedido = urllib.request.Request(f"{API}/bot{clave or self._clave}/{orden}", cuerpo, {"Content-Type": tipo})
        try:
            with urllib.request.urlopen(pedido, timeout=_aire(orden)) as r:
                return json.load(r)["result"]
        except urllib.error.HTTPError as e:
            if e.code in (401, 404):
                raise Rechazada("Telegram no reconoce esa clave. Cópiala otra vez de BotFather.") from None
            raise OSError(f"Telegram respondió {e.code}") from None  # sin la causa: lleva la dirección, y en ella va la clave
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
            raise OSError(f"No pude hablar con Telegram: {type(e).__name__}") from None

    def _bajar(self, id_: str) -> bytes:
        ruta = self.pedir("getFile", {"file_id": id_})["file_path"]
        try:
            with urllib.request.urlopen(f"{API}/file/bot{self._clave}/{ruta}", timeout=120) as r:
                datos = r.read(BAJA + 1)
        except (urllib.error.URLError, TimeoutError) as e:
            raise OSError(f"No pude bajar el archivo: {type(e).__name__}") from None
        if len(datos) > BAJA:
            raise Rechazada("Pesa demasiado: Telegram solo me deja recibir hasta 20 MB.")
        return datos

    def escribir(self, texto: str, botones: list[tuple[str, str]] = ()) -> None:
        """Al chat de él, y a ningún otro."""
        a, texto = self.datos()["dueno"], texto.strip()
        if not (self._clave and a and texto):
            return
        pedazos = [texto[i:i + LARGO] for i in range(0, len(texto), LARGO)][:5]
        for i, pedazo in enumerate(pedazos):
            datos = {"chat_id": a, "text": pedazo, "link_preview_options": {"is_disabled": True}}
            if botones and i == len(pedazos) - 1:
                datos["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in botones]]}
            self.pedir("sendMessage", datos)

    def pensando(self) -> None:
        with contextlib.suppress(OSError, Rechazada):
            self.pedir("sendChatAction", {"chat_id": self.datos()["dueno"], "action": "typing"})

    def mandar(self, rutas: list[Path], texto: str = "") -> str:
        if not self.lista():
            raise Rechazada("Todavía no tiene conectado el celular. Se hace en Ajustes, donde dice «Hablarle desde el celular».")
        if grandes := [p.name for p in rutas if p.stat().st_size > SUBE]:
            raise Rechazada(f"Telegram no me deja mandar más de 50 MB: {', '.join(grandes)}.")
        try:
            for i, p in enumerate(rutas[:10]):
                foto = p.suffix.lower() in (".jpg", ".jpeg", ".png") and p.stat().st_size < 9_000_000
                self.pedir("sendPhoto" if foto else "sendDocument", {"chat_id": self.datos()["dueno"], **({"caption": texto[:1000]} if texto and not i else {})},
                           archivo=("photo" if foto else "document", p.name, p.read_bytes()))
        except OSError as e:
            raise Rechazada(f"No se pudo mandar. {e}") from None
        return f"Le mandaste {rutas[0].name if len(rutas) == 1 else f'{len(rutas[:10])} archivos'} a su Telegram."

    # ---------- Escuchar ----------

    def _escuchar(self) -> None:
        self._vuelta += 1
        threading.Thread(target=self._oir_siempre, args=(self._vuelta,), daemon=True, name="telegram").start()

    def _oir_siempre(self, vuelta: int) -> None:
        espera = 2
        while vuelta == self._vuelta:
            try:
                for u in self.pedir("getUpdates", {"timeout": 50, "offset": self.datos()["visto"] + 1, "allowed_updates": ["message", "callback_query"]}):
                    if vuelta != self._vuelta:
                        return
                    escribir_json(ESTADO, self.datos() | {"visto": u["update_id"]})  # antes de atenderlo: es mejor perder uno que repetirlo sin parar
                    self._atender(u)
                espera = 2
            except Rechazada as e:  # borró el bot, o cambió la clave
                self.fallo = str(e)
                self.al_cambiar()
                return
            except OSError as e:
                if vuelta == self._vuelta and espera >= 60:
                    logging.warning("Telegram: %s", e)
                time.sleep(espera)
                espera = min(60, espera * 2)
            except Exception:
                logging.exception("Un mensaje de Telegram")

    def _atender(self, u: dict) -> None:
        dueno = self.datos()["dueno"]
        if toque := u.get("callback_query"):
            if toque["from"]["id"] == dueno and re.fullmatch(r"(?:si|no):[0-9a-f]{32}", str(toque.get("data"))):
                que, id_ = toque["data"].split(":")
                self.al_responder(id_, que == "si")
                with contextlib.suppress(OSError):
                    self.pedir("answerCallbackQuery", {"callback_query_id": toque["id"], "text": "Listo." if que == "si" else "Bueno, no lo hago."})
                    self.pedir("editMessageReplyMarkup", {"chat_id": dueno, "message_id": toque["message"]["message_id"]})
            return
        m = u.get("message") or {}
        quien, chat = (m.get("from") or {}).get("id"), m.get("chat") or {}
        if not quien or chat.get("type") != "private":
            return
        texto = str(m.get("text") or m.get("caption") or "").strip()
        if not dueno:
            self._vincular(quien, texto)
            return
        if quien != dueno:
            return  # a los demás ni les contesta: así no se sabe que hay alguien
        if texto == "/start":
            self.escribir("Aquí estoy. Escríbeme o mándame una nota de voz, y lo hago en tu PC.")
            return
        if time.time() - m.get("date", 0) > VIEJO:
            self.escribir("Tenía el PC apagado o sin internet cuando mandaste esto, así que no lo hice. Si todavía lo quieres, mándalo otra vez.")
            return
        try:
            if voz := m.get("voice") or m.get("audio"):
                self.pensando()
                self.al_llegar(texto, self._bajar(voz["file_id"]), None)
            elif foto := m.get("photo"):
                self.al_llegar(texto, None, (f"Foto {time.strftime('%Y-%m-%d %H%M%S')}.jpg", self._bajar(foto[-1]["file_id"])))
            elif documento := m.get("document"):
                if documento.get("file_size", 0) > BAJA:
                    raise Rechazada("Pesa demasiado: Telegram solo me deja recibir hasta 20 MB.")
                self.al_llegar(texto, None, (documento.get("file_name") or "archivo", self._bajar(documento["file_id"])))
            elif texto:
                self.pensando()
                self.al_llegar(texto, None, None)
            else:
                self.escribir("Eso no lo sé abrir. Mándame texto, una nota de voz, una foto o un archivo.")
        except Rechazada as e:
            self.escribir(str(e))

    def _vincular(self, quien: int, texto: str) -> None:
        """Quien escriba el código que solo se ve en la pantalla del PC es él."""
        if not self.codigo or time.monotonic() > self._vence or self._fallidos >= INTENTOS:
            if self.codigo:
                self.otro_codigo()  # el que había ya no vale
                self.al_cambiar()
            return
        if not secrets.compare_digest(re.sub(r"\D", "", texto), self.codigo):
            self._fallidos += re.search(r"\d", texto) is not None  # el /start no cuenta
            return
        escribir_json(ESTADO, self.datos() | {"dueno": quien})
        self.codigo = ""
        self.escribir("Listo, ya sé que eres tú. Escríbeme o mándame notas de voz: «¿qué tengo mañana?», «pásame el PDF de sepsis», «pausa la música», «apaga el PC».")
        self.al_cambiar()
