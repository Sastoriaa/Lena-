"""Un PowerShell que queda abierto en segundo plano y contesta en JSON cada vez que se le pregunta.

Es la forma de llegar a WinRT sin instalar nada. Abrir uno por pregunta tarda casi un segundo. Se cierra solo si ella se cierra.
"""

import json
import logging
import subprocess
import threading
import time

DESCANSO = 600  # segundos sin insistir tras un fallo
ESPERA = 15


class Guion:
    def __init__(self, texto: str, que: str):
        self.texto, self.que = texto, que  # `que` lee, para el registro
        self._proceso: subprocess.Popen | None = None
        self._descanso = 0.0
        self._candado = threading.Lock()

    def preguntar(self, linea: str = "") -> dict | None:
        with self._candado:
            if time.monotonic() < self._descanso:
                return None
            try:
                if not self._proceso or self._proceso.poll() is not None:
                    self._proceso = subprocess.Popen(
                        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", self.texto], stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8",
                        creationflags=subprocess.CREATE_NO_WINDOW)
                self._proceso.stdin.write(linea + "\n")
                self._proceso.stdin.flush()
                limite = threading.Timer(ESPERA, self._proceso.kill)  # si Windows no contesta, que no frene lo demás
                limite.start()
                try:
                    r = json.loads(self._proceso.stdout.readline())
                finally:
                    limite.cancel()
                if "error" in r:
                    raise PermissionError(r["error"])
                return r
            except (OSError, ValueError) as e:
                logging.warning("No pude leer %s: %s", self.que, e)
                self._cerrar()
                self._descanso = time.monotonic() + DESCANSO
                return None

    def _cerrar(self) -> None:
        proceso, self._proceso = self._proceso, None
        if proceso:
            proceso.kill()

    def cerrar(self) -> None:
        with self._candado:
            self._cerrar()
