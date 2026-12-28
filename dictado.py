"""Dictar: mientras se mantiene una tecla, lo que se diga se escribe donde esté el cursor, en cualquier programa.

Mira solo si esa tecla está apretada, y si hay otra con ella; no guarda qué se escribe. En los juegos no mira nada.
"""

import logging
import threading
import time

import bordes
import mano
import vuelta
from comun import Rechazada, frente

APENAS = 0.35   # segundos: antes de eso fue un toque, o el comienzo de un atajo como Ctrl+C
MAXIMO = 180
SEGUIDO = 60    # si vuelve a dictar en la misma ventana antes de esto, es el mismo párrafo


def pulir(texto: str, sigue: bool) -> str:
    """Dos o tres palabras son una búsqueda o un nombre, no una frase: van sin punto."""
    if len(texto.split()) < 5 and texto.endswith(".") and not texto.endswith(".."):
        texto = texto[:-1]
    return f" {texto}" if sigue and texto else texto


class Dictado:
    def __init__(self, oido, al_cambiar=lambda si: None, al_fallar=lambda texto: None):
        self.oido = oido
        self.al_cambiar = al_cambiar  # empezó o terminó de oír
        self.al_fallar = al_fallar
        self.tecla = ""               # una de mano.DICTAR; vacía, no se usa
        self._ultimo = (0, 0.0)       # en qué ventana escribió, y cuándo

    def iniciar(self) -> None:
        if mano.DICTAR:
            threading.Thread(target=self._trabajar, daemon=True).start()

    def _trabajar(self) -> None:
        while True:
            time.sleep(0.04 if self.tecla else 1)
            try:
                if self.tecla and mano.apretada(self.tecla):
                    self._una_vez(self.tecla, time.monotonic())
            except Rechazada as e:
                self.al_fallar(str(e))
            except Exception:
                logging.exception("Dictado")
                time.sleep(3)

    def _sola(self, tecla: str, hasta: float) -> bool:
        """Espera a que la suelte. False si con ella tocó otra tecla o el mouse: era un atajo."""
        while mano.apretada(tecla) and time.monotonic() < hasta:
            if mano.otra_apretada(tecla):
                while mano.apretada(tecla):
                    time.sleep(0.04)
                return False
            time.sleep(0.02)
        return True

    def _una_vez(self, tecla: str, empezo: float) -> None:
        ventana = frente()
        if not ventana or bordes.juego(ventana):
            time.sleep(1)
            return
        if not self._sola(tecla, empezo + APENAS) or not mano.apretada(tecla):
            return
        with self.oido.tomando(empezo) as toma:
            self.al_cambiar(True)
            try:
                if not self._sola(tecla, empezo + MAXIMO):
                    return
                audio = toma.hasta(time.monotonic())
            finally:
                self.al_cambiar(False)
        texto = self.oido.pasar_a_texto(audio)
        if not texto:
            return
        while mano.otra_apretada(""):  # con una tecla apretada, lo escrito sería un atajo
            time.sleep(0.05)
        if frente() != ventana:
            raise Rechazada(f"Cambiaste de ventana y no lo escribí: {texto}")
        donde, cuando = self._ultimo
        mano.escribir(pulir(texto, donde == ventana and time.monotonic() - cuando < SEGUIDO))
        self._ultimo = ventana, time.monotonic()
        vuelta.anotar("escribir lo que dictaste", None)
