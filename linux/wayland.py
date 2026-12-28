"""Lo que Hyprland no ofrece por su propia vía: pulsar el mouse, y saber hace cuánto nadie toca el PC.

Habla directo el protocolo de Wayland, que son mensajes cortos: a qué objeto, qué orden, y sus datos en enteros de 32 bits.
"""

import logging
import os
import socket
import struct
import threading
import time


class Conexion:
    def __init__(self):
        ruta = os.environ.get("WAYLAND_DISPLAY", "wayland-0")
        self.enchufe = socket.socket(socket.AF_UNIX)
        self.enchufe.connect(ruta if ruta.startswith("/") else f"{os.environ['XDG_RUNTIME_DIR']}/{ruta}")
        self._ultimo, self._sobra = 1, b""
        self.globales: dict[str, tuple[int, int]] = {}
        self.registro = self.nuevo()
        self.enviar(1, 1, self.registro)
        self.sincronizar()

    def nuevo(self) -> int:
        self._ultimo += 1
        return self._ultimo

    def enviar(self, objeto: int, orden: int, *datos: int | str) -> None:
        cuerpo = b""
        for d in datos:
            if isinstance(d, str):
                letras = d.encode() + b"\0"
                cuerpo += struct.pack("=I", len(letras)) + letras.ljust(-(-len(letras) // 4) * 4, b"\0")
            else:
                cuerpo += struct.pack("=I", d & 0xFFFFFFFF)
        self.enchufe.sendall(struct.pack("=II", objeto, (8 + len(cuerpo)) << 16 | orden) + cuerpo)

    def _tomar(self, n: int) -> bytes:
        while len(self._sobra) < n:
            llego = self.enchufe.recv(65536)
            if not llego:
                raise ConnectionError("Wayland cerró la conexión")
            self._sobra += llego
        dato, self._sobra = self._sobra[:n], self._sobra[n:]
        return dato

    def leer(self) -> tuple[int, int]:
        """El siguiente aviso: (objeto, cuál)."""
        objeto, resto = struct.unpack("=II", self._tomar(8))
        cual, datos = resto & 0xFFFF, self._tomar((resto >> 16) - 8)
        if (objeto, cual) == (1, 0):
            raise ConnectionError(f"Wayland no aceptó una orden: {datos[12:].rstrip(bytes(1)).decode('utf-8', 'replace')}")
        if (objeto, cual) == (self.registro, 0):
            numero, largo = struct.unpack("=II", datos[:8])
            self.globales[datos[8:8 + largo - 1].decode()] = numero, struct.unpack("=I", datos[-4:])[0]
        return objeto, cual

    def sincronizar(self) -> None:
        """Espera a que haya atendido todo lo anterior."""
        listo = self.nuevo()
        self.enviar(1, 0, listo)
        while self.leer() != (listo, 0):
            pass

    def atar(self, interfaz: str, version: int) -> int:
        if interfaz not in self.globales:
            raise ConnectionError(f"este escritorio no ofrece {interfaz}")
        numero, tiene = self.globales[interfaz]
        objeto = self.nuevo()
        self.enviar(self.registro, 0, numero, interfaz, min(version, tiene), objeto)
        return objeto


def _ahora() -> int:
    return int(time.monotonic() * 1000)


class Mouse:
    """Un mouse más, además del suyo."""
    IZQUIERDO, DERECHO = 0x110, 0x111

    def __init__(self):
        self._hilo = Conexion()
        fabrica = self._hilo.atar("zwlr_virtual_pointer_manager_v1", 1)
        self._mouse = self._hilo.nuevo()
        self._hilo.enviar(fabrica, 0, 0, self._mouse)
        self._hilo.sincronizar()

    def boton(self, cual: int, abajo: bool) -> None:
        self._hilo.enviar(self._mouse, 2, _ahora(), cual, int(abajo))
        self._hilo.enviar(self._mouse, 4)
        self._hilo.sincronizar()

    def rueda(self, pasos: int) -> None:
        self._hilo.enviar(self._mouse, 5, 0)
        self._hilo.enviar(self._mouse, 7, _ahora(), 0, pasos * 15 * 256, pasos)
        self._hilo.enviar(self._mouse, 4)
        self._hilo.sincronizar()


class Quietud:
    """Hace cuánto nadie toca el mouse ni el teclado. Un video a pantalla completa no cuenta como tocarlo."""
    AVISO = 1.0

    def __init__(self):
        self._desde: float | None = None  # cuándo dejó de tocarlo; None mientras lo usa
        threading.Thread(target=self._oir, daemon=True).start()

    def segundos(self) -> float:
        desde = self._desde
        return 0.0 if desde is None else time.monotonic() - desde

    def _oir(self) -> None:
        while True:
            try:
                hilo = Conexion()
                asiento, avisador, aviso = hilo.atar("wl_seat", 1), hilo.atar("ext_idle_notifier_v1", 2), hilo.nuevo()
                version = min(2, hilo.globales["ext_idle_notifier_v1"][1])
                hilo.enviar(avisador, version, aviso, int(self.AVISO * 1000), asiento)  # la orden 2 existe desde la versión 2
                while True:
                    objeto, cual = hilo.leer()
                    if objeto == aviso:
                        self._desde = time.monotonic() - self.AVISO if cual == 0 else None
            except OSError as e:
                logging.warning("No sé si están usando el PC: %s", e)
                self._desde = None
                time.sleep(60)
