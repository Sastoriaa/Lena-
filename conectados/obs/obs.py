"""Maneja OBS por su conexión local: obs.py <acción> [dato].

La primera vez, esa persona tiene que marcar en OBS: Herramientas > Configuración del servidor WebSocket > Habilitar. Su contraseña no se lee:
cuando Lena abre OBS le pasa otra, de esa vez, y solo ella la conoce.
"""

import base64
import contextlib
import hashlib
import json
import secrets
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import psutil
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

OBS = Path(r"C:\Program Files\obs-studio\bin\64bit\obs64.exe")
CLAVE = Path.home() / ".lena/obs.clave"
PUERTO = 4466
PRENDER = "En OBS, abre Herramientas > Configuración del servidor WebSocket, marca «Habilitar servidor WebSocket» y acepta. Es una sola vez. Después cierra OBS y pídemelo otra vez."


class OBSCerrado(Exception):
    pass


def _firma(clave: str, reto: dict) -> str:
    mezcla = lambda a, b: base64.b64encode(hashlib.sha256((a + b).encode()).digest()).decode()
    return mezcla(mezcla(clave, reto["salt"]), reto["challenge"])


class Conexion:
    def __init__(self, puerto: int = PUERTO):
        try:
            self.ws = connect(f"ws://127.0.0.1:{puerto}", open_timeout=2, max_size=20_000_000, proxy=None)
        except (OSError, TimeoutError, WebSocketException) as e:
            raise OBSCerrado from e
        hola = json.loads(self.ws.recv(5))["d"]
        quien = {"rpcVersion": 1, "eventSubscriptions": 0}
        if reto := hola.get("authentication"):
            quien["authentication"] = _firma(CLAVE.read_text(encoding="utf-8") if CLAVE.exists() else "", reto)
        self.ws.send(json.dumps({"op": 1, "d": quien}))
        if json.loads(self.ws.recv(5))["op"] != 2:
            raise OBSCerrado

    def pedir(self, que: str, **datos) -> dict:
        yo = secrets.token_hex(4)
        self.ws.send(json.dumps({"op": 6, "d": {"requestType": que, "requestId": yo, "requestData": datos}}))
        while True:
            m = json.loads(self.ws.recv(15))
            if m["op"] == 7 and m["d"]["requestId"] == yo:
                estado = m["d"]["requestStatus"]
                if not estado["result"]:
                    raise SystemExit(f"OBS no pudo: {estado.get('comment') or estado['code']}")
                return m["d"].get("responseData") or {}


def abierto() -> bool:
    return any(p.info["name"] == OBS.name for p in psutil.process_iter(["name"]))


def conectar() -> Conexion:
    """Lo abre junto al reloj, sin ponerlo delante."""
    with contextlib.suppress(OBSCerrado, WebSocketException):
        return Conexion()
    if abierto():
        raise SystemExit(f"OBS está abierto, pero no me deja entrar. Ciérralo y pídemelo otra vez, para abrirlo yo. Si ya lo hiciste: {PRENDER}")
    CLAVE.write_text(secrets.token_urlsafe(24), encoding="utf-8")
    subprocess.Popen([OBS, "--minimize-to-tray", "--disable-shutdown-check", "--websocket_port", str(PUERTO), "--websocket_password", CLAVE.read_text(encoding="utf-8")],
                     cwd=OBS.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    limite = time.monotonic() + 30
    while time.monotonic() < limite:
        time.sleep(0.7)
        with contextlib.suppress(OBSCerrado, WebSocketException):
            return Conexion()
    raise SystemExit(PRENDER)


def parecido(nombre: str, hay: list[str]) -> str:
    llano = lambda t: "".join(c for c in unicodedata.normalize("NFD", t.casefold()) if unicodedata.category(c) != "Mn")
    n = llano(nombre)
    for x in sorted(hay, key=len):
        if n in llano(x) or llano(x) in n:
            return x
    raise SystemExit(f"No hay nada llamado «{nombre}». Hay: {', '.join(hay) or 'nada'}.")


def hacer(o: Conexion, que: str, dato: str = "") -> str:
    graba = o.pedir("GetRecordStatus")
    if que == "estado":
        va = f"grabando hace {graba['outputTimecode'].split('.')[0]}" + (" (en pausa)" if graba.get("outputPaused") else "") if graba["outputActive"] else "sin grabar"
        s, e = o.pedir("GetSceneList"), [x["inputName"] for x in o.pedir("GetInputList")["inputs"]]
        return f"OBS está {va}. Escena: {s['currentProgramSceneName']}. Escenas: {', '.join(x['sceneName'] for x in reversed(s['scenes']))}. Entradas: {', '.join(e)}."
    if que == "grabar":
        if graba["outputActive"]:
            return "Ya estaba grabando."
        o.pedir("StartRecord")
        return "Grabando."
    if que in ("parar", "pausar", "seguir"):
        if not graba["outputActive"]:
            return "No estaba grabando."
        if que == "parar":
            return f"Quedó en {o.pedir('StopRecord').get('outputPath', 'la carpeta de grabaciones de OBS')}."
        if graba.get("outputPaused") != (que == "pausar"):
            o.pedir("PauseRecord" if que == "pausar" else "ResumeRecord")
        return "En pausa." if que == "pausar" else "Sigue grabando."
    if que == "escena":
        cual = parecido(dato, [x["sceneName"] for x in o.pedir("GetSceneList")["scenes"]])
        o.pedir("SetCurrentProgramScene", sceneName=cual)
        return f"Escena: {cual}."
    if que in ("silenciar", "activar"):
        cual = parecido(dato, [x["inputName"] for x in o.pedir("GetInputList")["inputs"]])
        o.pedir("SetInputMute", inputName=cual, inputMuted=que == "silenciar")
        return f"{cual}: {'en silencio' if que == 'silenciar' else 'suena'}."
    if que == "guardar_repeticion":
        if not o.pedir("GetReplayBufferStatus")["outputActive"]:
            o.pedir("StartReplayBuffer")
            return "La repetición estaba apagada y la prendí: desde ahora puedo guardar los últimos segundos."
        o.pedir("SaveReplayBuffer")
        time.sleep(1.5)
        return f"Guardada en {o.pedir('GetLastReplayBufferReplay').get('savedReplayPath', 'la carpeta de OBS')}."
    if que == "transmitir":
        o.pedir("StartStream")
        return "En vivo."
    if que == "cortar_transmision":
        o.pedir("StopStream")
        return "Dejó de transmitir."
    raise SystemExit(f"No sé hacer «{que}».")


if __name__ == "__main__":
    print(hacer(conectar(), *sys.argv[1:]))
