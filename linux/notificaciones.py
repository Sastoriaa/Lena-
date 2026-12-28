"""Las notificaciones que ya muestra el escritorio, para enterarse de los correos de Outlook sin entrar a esa cuenta."""

import json
import logging
import subprocess
import threading
import time
from collections import deque
from datetime import datetime

DESCANSO = 600  # segundos sin insistir tras un fallo
_CUALES = "type='method_call',interface='org.freedesktop.Notifications',member='Notify'"


class Lector:
    def __init__(self, programa: str = "Outlook"):
        self.programa = programa.lower()
        self._proceso: subprocess.Popen | None = None
        self._descanso = 0.0
        self._oidas: deque[dict] = deque(maxlen=50)
        self._candado = threading.Lock()
        self._cuantas = 0

    def leer(self) -> list[dict]:
        """[{"id", "hora", "textos"}] de ese programa, desde que Lena está abierta."""
        with self._candado:
            if (not self._proceso or self._proceso.poll() is not None) and time.monotonic() >= self._descanso:
                self._descanso = time.monotonic() + DESCANSO
                try:
                    self._proceso = subprocess.Popen(["busctl", "--user", "--json=short", "--match", _CUALES, "monitor"], encoding="utf-8",
                                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                    threading.Thread(target=self._oir, args=(self._proceso,), daemon=True).start()
                except OSError as e:
                    logging.warning("No pude leer las notificaciones: %s", e)
            return list(self._oidas)

    def _oir(self, proceso: subprocess.Popen) -> None:
        for linea in proceso.stdout:
            try:
                # programa, a cuál reemplaza, ícono, título, texto…
                programa, _, _, titulo, texto, *_ = json.loads(linea)["payload"]["data"]
            except (ValueError, KeyError, TypeError):
                continue
            # Si llega por la página, el programa es el navegador y Outlook sale en el texto.
            if self.programa in f"{programa} {titulo} {texto}".lower():
                self._cuantas += 1
                self._oidas.append({"id": f"{time.time():.0f}-{self._cuantas}", "hora": datetime.now().astimezone().isoformat(),
                                    "textos": [t for t in (titulo, texto) if t]})

    def cerrar(self) -> None:
        with self._candado:
            proceso, self._proceso = self._proceso, None
            self._descanso = float("inf")
            if proceso:
                proceso.kill()
