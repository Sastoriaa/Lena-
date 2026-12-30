"""Mientras juega, o si la memoria del PC se llena, Lena pesa menos: suelta el oído y devuelve la memoria que no usa.

Sigue atenta a su nombre. La primera vez que le hable así tarda unos tres segundos más, mientras carga otra vez el oído.
"""

import logging
import os
import time

import psutil

import bordes
import natural
import peso
import ram
from comun import frente

ENTRA, SALE = 20, 60  # segundos jugando para aligerarse, y sin jugar para volver: cambiar un momento de ventana no cuenta
SE_LLENA, SE_VACIA = 30, 300  # lo mismo con la memoria, para no andar soltando y cargando


class Dieta:
    def __init__(self, oido):
        self.oido = oido
        self.puesta = False
        self.apretada = False  # la memoria del PC está casi llena
        self._aprieta = 0.0
        self._cambia = 0.0  # desde cuándo está distinto de como la tiene
        self._falta_soltar = False

    @staticmethod
    def _suyos() -> list[int]:
        try:
            return [os.getpid(), *(p.pid for p in psutil.Process().children(recursive=True))]
        except psutil.Error:
            return [os.getpid()]

    def mirar(self, elegida: str = "", ahora: float | None = None) -> None:
        """Cada pocos segundos. `elegida`: la voz que usa, que no se suelta."""
        ahora = time.monotonic() if ahora is None else ahora
        delante = frente()
        if bool(delante and bordes.juego(delante)) == self.puesta:
            self._cambia = 0.0
        else:
            self._cambia = self._cambia or ahora
            if ahora - self._cambia >= (SALE if self.puesta else ENTRA):
                self.poner(not self.puesta)
        self._mirar_memoria(ahora)
        natural.descansar(elegida, self.puesta or self.apretada)
        # Después de soltar el oído, y no antes: así vuelve al sistema todo de una vez.
        if self.oido.descansar() or self._falta_soltar and not self.oido.puede_soltar():
            self._falta_soltar = False
            for pid in self._suyos():
                peso.soltar(pid)

    def _mirar_memoria(self, ahora: float) -> None:
        uso = psutil.virtual_memory().percent
        if (uso > ram.BAJA) if self.apretada else (uso < ram.LLENA):
            self._aprieta = 0.0
            return
        self._aprieta = self._aprieta or ahora
        if ahora - self._aprieta < (SE_VACIA if self.apretada else SE_LLENA):
            return
        self.apretada, self._aprieta = not self.apretada, 0.0
        logging.info("Memoria al %.0f%%: %s", uso, "suelto lo mío" if self.apretada else "vuelvo a lo normal")
        if not self.puesta:
            self._falta_soltar = self.apretada
            self.oido.aligerar(self.apretada)

    def poner(self, si: bool) -> None:
        self.puesta, self._cambia, self._falta_soltar = si, 0.0, si or self.apretada
        logging.info("Está jugando: me aligero" if si else "Dejó de jugar: vuelvo a lo normal")
        self.oido.aligerar(si or self.apretada)
        for pid in self._suyos():
            peso.despacio(pid, si)
