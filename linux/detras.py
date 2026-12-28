"""Manejar WhatsApp en Linux, con la misma interfaz que en Windows. Ahí es una página en Zen y todavía se trae al frente mientras se usa."""

import contextlib
import time

import mano
from comun import Rechazada, frente, traer_al_frente
from cosas import Cosa
from navegador import abrir_whatsapp, es_whatsapp

ESPERA = 15
POR_DETRAS = False


def aparecida() -> int:
    return 0


def sin_tapar(lanzar, segundos: float = 5, rato: float = 0) -> int:
    lanzar()
    return 0


def escribir_en(ventana: int, texto: str, enviar: bool, campo) -> bool:
    return False


def corriendo() -> bool:
    return es_whatsapp(frente())


class Ventana:
    def _suya(self) -> int:
        if not es_whatsapp(v := frente()):
            raise Rechazada("Pasaste a otra ventana mientras lo preparaba, así que no envié nada.")
        return v

    def cosas(self) -> list[Cosa]:
        import raton
        return raton.cosas(self._suya())

    def escrito(self, campo: str) -> str | None:
        import raton
        return raton.escrito(self._suya(), campo)

    def pulsar(self, c: Cosa) -> None:
        import raton
        self._suya()
        raton.clic_en(c)

    def rueda(self, c: Cosa, pasos: int) -> None:
        self._suya()
        for _ in range(min(20, abs(pasos))):
            mano.rueda(pasos < 0)

    def delante(self) -> bool:
        return False  # aquí siempre lo está

    def escribir(self, texto: str) -> None:
        import escritorio
        self._suya()
        escritorio.escribir_texto(texto, False)

    def vaciar(self) -> None:
        v = self._suya()
        mano.tecla("CTRL", "A", v)
        time.sleep(0.1)
        mano.tecla("", "BackSpace", v)

    def pegar(self) -> None:
        mano.tecla("CTRL", "V", self._suya())

    def escape(self) -> None:
        mano.tecla("", "Escape", self._suya())

    def mostrar(self) -> None:
        pass


@contextlib.contextmanager
def abierta():
    import raton

    antes, limite = raton.fuera_de_juegos() or frente(), time.monotonic() + ESPERA
    abrir_whatsapp()
    while not es_whatsapp(frente()):
        if time.monotonic() > limite:
            raise Rechazada("WhatsApp no se abrió. No envié nada.")
        time.sleep(0.2)
    try:
        yield Ventana()
    finally:
        if antes and es_whatsapp(frente()):
            traer_al_frente(antes)
