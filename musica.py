"""El ritmo de lo que suena en el PC, para que ella se mueva con la música.

Toma el sonido que ya va para los parlantes (ver parlantes.py), le saca el pulso y lo descarta: no se graba, no
se guarda y no sale de aquí. Solo escucha cuando suena algo, y nunca durante una llamada. Una voz no la hace bailar,
porque no tiene un pulso parejo.
"""

import logging
import threading
import time

import numpy as np

import escritorio
from parlantes import RITMO, Salida

SALTO, VENTANA = 120, 512  # cien mediciones por segundo
POR_SEGUNDO = RITMO // SALTO
MEMORIA = 8 * POR_SEGUNDO  # de cuánto sonido sale el pulso
SILENCIO = 6              # segundos callado hasta dar la música por terminada
LENTO, RAPIDO = 60, 180   # pulsos por minuto
CLARO, PERDIDO = 0.34, 0.22  # qué tan parejo tiene que ser el pulso para empezar y para seguir


# ---------- El pulso ----------


class Pulso:
    """Recibe sonido y dice cada cuánto cae el golpe, cuándo cayó uno y qué tan claro es."""

    def __init__(self):
        self._ventana = np.hanning(VENTANA).astype(np.float32)
        frecuencias = np.fft.rfftfreq(VENTANA, 1 / RITMO)
        orillas = np.geomspace(35, 5500, 13)
        self._bandas = np.array([(frecuencias >= a) & (frecuencias < b) for a, b in zip(orillas, orillas[1:])], dtype=np.float32)
        self._bandas = self._bandas[self._bandas.sum(axis=1) > 0]
        self._pesos = np.linspace(1.6, 0.7, len(self._bandas))
        self._bajas = np.where(self._bandas @ frecuencias / self._bandas.sum(axis=1) < 170, 1.0, 0.0)  # el bombo y el bajo
        self.reiniciar()

    def reiniciar(self) -> None:
        self._resto = np.zeros(0, np.float32)
        self._antes = None
        self.golpes = self.graves = np.zeros(0)
        self.volumen = 0.0
        self.periodo = 0.0

    def oir(self, sonido: np.ndarray) -> None:
        sonido = np.concatenate([self._resto, sonido])
        n = (len(sonido) - VENTANA) // SALTO + 1
        if n <= 0:
            self._resto = sonido
            return
        self._resto = sonido[n * SALTO:]
        trozos = np.lib.stride_tricks.sliding_window_view(sonido, VENTANA)[::SALTO][:n]
        energia = np.abs(np.fft.rfft(trozos * self._ventana, axis=1)) @ self._bandas.T
        energia = np.concatenate([energia[:1] if self._antes is None else self._antes[None], energia])
        self._antes = energia[-1]
        subidas = np.maximum(0, np.diff(np.log1p(200 * energia), axis=0))
        self.golpes = np.concatenate([self.golpes, subidas @ self._pesos])[-MEMORIA:]
        self.graves = np.concatenate([self.graves, np.maximum(0, np.diff(energia @ self._bajas))])[-MEMORIA:]
        self.volumen += (float(np.sqrt(np.mean(sonido ** 2))) - self.volumen) * min(1, n / 100)

    def medir(self) -> tuple[float, float, float]:
        """(segundos entre golpes, hace cuántos segundos cayó el último, claridad de 0 a 1)."""
        if len(self.golpes) < MEMORIA // 2:
            return 0.0, 0.0, 0.0

        def limpiar(x):  # quita el fondo y redondea cada golpe
            x = np.maximum(0, x - np.convolve(np.pad(x, 50, mode="edge"), np.ones(101) / 101, "valid"))
            return np.convolve(x, np.hanning(9) / np.hanning(9).sum(), "same")

        todo, graves = limpiar(self.golpes), limpiar(self.graves)
        if not todo.any():
            return 0.0, 0.0, 0.0
        graves *= todo.max() / (graves.max() + 1e-9)
        g = todo - todo.mean()
        largo = 2 * len(g)
        parecido = np.fft.irfft(np.abs(np.fft.rfft(g, largo)) ** 2, largo)[:len(g)]
        parecido /= parecido[0] * (1 - np.arange(len(g)) / len(g)) + 1e-9
        tiempos = np.arange(60 * POR_SEGUNDO / RAPIDO, 60 * POR_SEGUNDO / LENTO + 0.1, 0.25)
        eje = np.arange(len(g))
        # Un golpe de verdad se repite al doble, al triple y al cuádruple; una voz, no.
        veces = [np.interp(k * tiempos, eje, parecido) for k in (1, 2, 3, 4)]
        claridad = np.average(veces, axis=0, weights=[1.2, 1, 0.8, 1])
        gusto = np.exp(-0.5 * (np.log2(60 * POR_SEGUNDO / tiempos / 108) / 0.75) ** 2)  # cerca de lo que se baila
        if self.periodo:  # sin una razón fuerte, no salta a la mitad ni al doble
            gusto = gusto * (1 + 0.35 * np.exp(-0.5 * (np.log2(tiempos / POR_SEGUNDO / self.periodo) / 0.04) ** 2))
        i = int(np.argmax(np.maximum(0, claridad) * gusto))
        periodo = tiempos[i]
        # Dónde caen: se dobla la memoria sobre el periodo, y lo reciente pesa más. Los graves mandan: el platillo suele ir
        # entre golpe y golpe, y bailaría a contratiempo.

        def doblar(x, cada):
            fases = np.arange(0, cada, 0.5)
            puntos = len(g) - 1 - fases[:, None] - cada * np.arange(int((len(g) - 1) / cada) - 1)
            return fases, (np.interp(puntos, eje, x) * 0.93 ** np.arange(puntos.shape[1])).mean(axis=1)

        if periodo < 0.45 * POR_SEGUNDO:  # rápida: si el bombo cae cada dos, el golpe es ese
            fases, bajo = doblar(graves, 2 * periodo)
            otro = (int(np.argmax(bajo)) + len(fases) // 2) % len(fases)
            if np.take(bajo, range(otro - 6, otro + 7), mode="wrap").max() < 0.4 * bajo.max():
                periodo *= 2
        fases, suma = doblar(todo + graves, periodo)
        self.periodo = periodo / POR_SEGUNDO
        # Lo que falta por medir, menos lo que el golpe tarda en notarse dentro de una medición.
        atraso = len(self._resto) / RITMO - 0.017
        return self.periodo, fases[int(np.argmax(suma))] / POR_SEGUNDO + atraso, float(max(0, claridad[i]))


# ---------- Cuándo se mueve ----------


class Compas:
    """Decide si lo que suena se baila, sin arrepentirse a cada rato."""

    PARA_EMPEZAR, PARA_DEJARLO = 3, 8  # mediciones seguidas a favor; segundos sin pulso claro

    def __init__(self):
        self.baila, self._seguidas, self._claro = False, 0, 0.0

    def decidir(self, claridad: float, volumen: float, hablando: bool, ahora: float) -> bool:
        if hablando:  # su propia voz tapa la música: se queda como estaba
            self._claro = ahora
        elif volumen < 0.002:
            self._seguidas = 0
        elif claridad >= (PERDIDO if self.baila else CLARO):
            self._claro, self._seguidas = ahora, self._seguidas + 1
        else:
            self._seguidas = 0
        if self.baila:
            self.baila = ahora - self._claro < self.PARA_DEJARLO
        else:
            self.baila = self._seguidas >= self.PARA_EMPEZAR
        return self.baila


class Oyente:
    """Un hilo que casi siempre solo mira si suena algo, y escucha el ritmo mientras dura."""

    def __init__(self, al_ritmo, hablando):
        self.al_ritmo = al_ritmo  # (segundos entre golpes, hace cuánto cayó el último); (0, 0) cuando se acaba
        self.hablando = hablando  # () -> bool
        self.activo = threading.Event()
        self.quieta = False       # le pidieron no bailar esto que suena

    def iniciar(self) -> None:
        threading.Thread(target=self._trabajar, daemon=True).start()

    def _trabajar(self) -> None:
        salida, avisado = None, False
        while True:
            try:
                self.activo.wait()
                if salida is None or salida.cambio():
                    if salida:
                        salida.cerrar()
                    salida = None  # si al abrirla falla, que no quede la vieja
                    salida = Salida()
                if self._suena(salida) and not escritorio.situacion()["en_llamada"]:
                    salida.escuchar()
                    try:
                        self._seguir(salida)
                    finally:
                        self.al_ritmo(0.0, 0.0)
                        salida.cerrar()
                        salida = None
                avisado = False
                time.sleep(1)
            except OSError as e:  # se desconectaron los audífonos, o no hay por dónde sonar
                if not avisado:
                    logging.warning("No puedo oír la música: %s", e)
                salida, avisado = None, True
                time.sleep(10)
            except Exception:
                logging.exception("Música")
                salida = None
                time.sleep(60)

    def _suena(self, salida: Salida) -> bool:
        """Si sigue sonando un segundo después: un aviso corto no cuenta."""
        for _ in range(3):
            if self.hablando() or salida.nivel() < 0.004:
                self.quieta = self.quieta and self.hablando()
                return False
            time.sleep(0.4)
        return True

    def _seguir(self, salida: Salida) -> None:
        pulso, compas = Pulso(), Compas()
        ahora = time.monotonic()
        medir, revisar, avisar, sono, bailaba = ahora, ahora + 5, 0.0, ahora, False
        while self.activo.is_set():
            time.sleep(0.04)
            ahora = time.monotonic()
            pulso.oir(salida.leer())
            if ahora < medir:
                continue
            medir = ahora + 0.5
            if salida.nivel() > 0.002:
                sono = ahora
            elif ahora - sono > SILENCIO:
                return
            if ahora > revisar:
                revisar = ahora + 5
                if salida.cambio() or escritorio.situacion()["en_llamada"]:
                    return
            periodo, hace, claridad = pulso.medir()
            baila = compas.decidir(claridad, pulso.volumen, self.hablando(), ahora) and not self.quieta and ahora - sono < 2
            if baila and (ahora >= avisar or not bailaba) and not self.hablando():
                avisar = ahora + 2
                self.al_ritmo(periodo, hace)
            elif bailaba and not baila:
                self.al_ritmo(0.0, 0.0)
            bailaba = baila
