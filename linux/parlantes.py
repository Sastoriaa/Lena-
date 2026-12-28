"""El sonido que va para los parlantes, tal como lo entrega PipeWire."""

import os
import subprocess
import time

import numpy as np

RITMO = 12_000  # muestras por segundo: para el pulso basta
_mudos: tuple[set[int], float] = set(), 0.0  # los que dicen que suenan, pero al oírlos no salía nada


def _dice(*orden: str) -> str:
    try:
        r = subprocess.run(orden, capture_output=True, timeout=3, text=True)
    except subprocess.TimeoutExpired as e:
        raise OSError("el sonido no contesta") from e
    if r.returncode:
        raise OSError(r.stderr.strip() or "no hay parlantes")
    return r.stdout.strip()


def _sonando() -> set[int]:
    from ventanas import pulso
    return {s["index"] for s in pulso("sink-inputs") if not s.get("corked") and not s.get("mute")}


class Salida:
    """Los parlantes o audífonos que se usan ahora."""

    def __init__(self, id_: str = ""):
        self.id = id_ or _dice("pactl", "get-default-sink")
        self._proceso: subprocess.Popen | None = None
        self._resto, self._pico, self._oyo, self._mudo = b"", 0.0, 0.0, False
        self.cambio()

    def cambio(self) -> bool:
        """Si ahora el sonido sale por otro lado, como al conectar unos audífonos."""
        self._mudo = "MUTED" in _dice("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@")
        return _dice("pactl", "get-default-sink") != self.id

    def nivel(self) -> float:
        """El volumen de lo que suena en este instante. Sin escucharlo solo se sabe si algo suena: 1 o 0."""
        if self._mudo:
            return 0.0
        if self._proceso:
            return self._pico
        suenan = _sonando()
        return float(bool(suenan) and not (suenan <= _mudos[0] and time.monotonic() < _mudos[1]))

    def escuchar(self, ritmo: int = RITMO) -> None:
        self._proceso = subprocess.Popen(
            ["parec", "-d", f"{self.id}.monitor", "--format=float32le", f"--rate={ritmo}", "--channels=1", "--latency-msec=40",
             "--client-name=Lena"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        os.set_blocking(self._proceso.stdout.fileno(), False)
        self._pico = 1.0  # hasta que llegue lo primero

    def leer(self) -> np.ndarray:
        """Lo que sonó desde la última vez."""
        while True:
            try:
                llego = os.read(self._proceso.stdout.fileno(), 65536)
            except BlockingIOError:
                break
            if not llego:
                raise OSError("se cortó el sonido")
            self._resto += llego
        n = len(self._resto) // 4 * 4
        muestras, self._resto = np.frombuffer(self._resto[:n], np.float32), self._resto[n:]
        if n:
            self._pico = float(np.abs(muestras).max())
            self._oyo = max(self._oyo, self._pico)
        return muestras

    def cerrar(self) -> None:
        global _mudos
        proceso, self._proceso = self._proceso, None
        if proceso:
            proceso.kill()
            proceso.stdout.close()
            proceso.wait()
            if self._oyo < 0.002:
                _mudos = _sonando(), time.monotonic() + 60
