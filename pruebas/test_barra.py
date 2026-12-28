import asyncio
import ctypes
import sys
import threading
import time
import unittest
from ctypes import wintypes
from unittest import mock

sys.path[:0] = [".", "linux" if sys.platform != "win32" else "windows"]
import comun  # noqa: F401
import barra
import servidor


@unittest.skipIf(sys.platform != "win32", "Norbanner es de Windows")
class SeHablan(unittest.TestCase):
    """Con una ventana que hace de Norbanner: la de verdad no se entera."""

    def setUp(self):
        self.oyo, self.entiende, self.pidio = [], True, []
        listo = threading.Event()

        def vivir():
            self.atiende = barra._Atiende(self.atender)
            clase = barra._Clase(atiende=self.atiende, nombre="NorbannerDePrueba")
            barra.user32.RegisterClassW(ctypes.byref(clase))
            self.ventana = barra.user32.CreateWindowExW(0x80, "NorbannerDePrueba", "", 0x80000000, 0, 0, 0, 0, None, None, None, None)
            listo.set()
            m = wintypes.MSG()
            while barra.user32.GetMessageW(ctypes.byref(m), None, 0, 0) > 0:
                barra.user32.DispatchMessageW(ctypes.byref(m))
            barra.user32.DestroyWindow(self.ventana)
            barra.user32.UnregisterClassW("NorbannerDePrueba", None)
        self.hilo = threading.Thread(target=vivir, daemon=True)
        for nombre, valor in (("NORBANNER", "NorbannerDePrueba"), ("YO", "LenaDePrueba")):  # la Lena de verdad puede estar abierta
            parche = mock.patch.object(barra, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)
        self.hilo.start()
        listo.wait(3)
        self.barra = barra.Barra(lambda que, texto: self.pidio.append((que, texto)))
        self.addCleanup(self.terminar)

    def terminar(self):
        self.barra.cerrar()
        barra.user32.PostMessageW(self.ventana, 0x12, 0, 0)
        self.hilo.join(3)

    def atender(self, ventana, mensaje, w, l):
        if mensaje != 0x4A:
            return barra.user32.DefWindowProcW(ventana, mensaje, w, l)
        p = ctypes.cast(l, ctypes.POINTER(barra._Paquete)).contents
        self.oyo.append(ctypes.string_at(p.datos, p.largo).decode())
        return int(self.entiende)

    def esperar(self, listo):
        limite = time.monotonic() + 3
        while not listo() and time.monotonic() < limite:
            time.sleep(0.01)
        self.assertTrue(listo(), (self.oyo, self.pidio))

    def pide(self, numero):
        barra.user32.PostMessageW(barra.user32.FindWindowW("LenaDePrueba", None), barra._HOLA_O_PIDE, numero, 0)

    def test_cuenta_lo_que_hace_y_se_despide(self):
        self.barra.decir("reposo")  # antes de abrir: lo dice al abrir
        self.barra.abrir()
        self.esperar(lambda: self.oyo == ["lena state idle"])
        self.barra.decir("atenta")
        self.barra.decir("atenta")
        self.barra.contar("Tienes clase\nde pediatría")
        self.esperar(lambda: self.oyo[1:] == ["lena state listening", "lena tell Tienes clase de pediatría"])
        self.pide(0)  # se reinició: hay que contarle otra vez
        self.esperar(lambda: self.oyo[3:] == ["lena state listening"])
        self.barra.cerrar()
        self.assertEqual(self.oyo[-1], "lena state away")

    def test_al_oficial_no_se_le_insiste(self):
        self.entiende = False
        self.barra.abrir()
        for estado in ("reposo", "atenta", "pensando"):
            self.barra.decir(estado)
        self.barra.contar("Hola")
        time.sleep(0.2)
        self.assertEqual(len(self.oyo), 1)
        self.entiende = True  # y si ponen el suyo, vuelve a hablarle
        self.pide(0)
        self.esperar(lambda: self.oyo[1:] == ["lena state thinking"])

    def test_recibe_lo_que_le_piden(self):
        self.barra.abrir()
        self.pide(1)
        self.pide(99)
        datos = "¿qué hora es?".encode()
        paquete = barra._Paquete(barra.ES_TEXTO, len(datos), ctypes.cast(datos, ctypes.c_void_p))
        ajeno = barra._Paquete(5, len(datos), ctypes.cast(datos, ctypes.c_void_p))
        dijo, ella = ctypes.c_size_t(), barra.user32.FindWindowW("LenaDePrueba", None)
        for p in (paquete, ajeno):
            barra.user32.SendMessageTimeoutW(ella, 0x4A, 0, p, 2, 1000, ctypes.byref(dijo))
        self.esperar(lambda: self.pidio == [("tocar", ""), ("texto", "¿qué hora es?")])


class LoQueSePide(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.a = servidor.Asistente({})
        self.a.ciclo = asyncio.new_event_loop()
        self.addCleanup(self.a.ciclo.close)
        self.a.enviar, self.a.estado, self.a.pedir = mock.AsyncMock(), mock.AsyncMock(), mock.AsyncMock()
        self.a.interrumpir, self.a.cambiar_ajustes = mock.AsyncMock(), mock.AsyncMock()
        self.a.a_ventana = mock.Mock()

    async def test_tocarla_es_como_llamarla_y_si_habla_se_calla(self):
        await self.a.desde_la_barra("tocar")
        self.assertGreater(self.a.atencion.hasta, time.monotonic())
        self.a.enviar.assert_awaited_with({"tipo": "llamada"})
        self.a.cambiar_ajustes.assert_not_awaited()
        self.a.hablando = True
        await self.a.desde_la_barra("tocar")
        self.a.interrumpir.assert_awaited_once()
        self.a.hablando, self.a.ajustes["microfono"] = False, False
        await self.a.desde_la_barra("tocar")
        self.a.cambiar_ajustes.assert_awaited_once_with({"microfono": True})

    async def test_lo_escrito_en_el_menu_se_lo_piden_a_ella(self):
        await self.a.desde_la_barra("texto", "pon el wifi")
        self.a.pedir.assert_awaited_once_with("pon el wifi")
        self.a.a_ventana.assert_not_called()

    async def test_sus_opciones(self):
        await self.a.desde_la_barra("escribir")
        self.a.enviar.assert_awaited_with({"tipo": "abrir", "cual": "escribir"})
        self.a.a_ventana.assert_called_with("traer")
        await self.a.desde_la_barra("microfono")
        self.a.cambiar_ajustes.assert_awaited_with({"microfono": False})
        with mock.patch.object(servidor.NUCLEAR, "mostrar") as mostrar:
            await self.a.desde_la_barra("musica")
        mostrar.assert_called_once_with()

    async def test_la_ventana_cuenta_en_que_anda(self):
        with mock.patch.object(self.a.barra, "decir") as decir:
            await self.a.recibir({"tipo": "luce", "estado": "atenta"})
        decir.assert_called_once_with("atenta")


if __name__ == "__main__":
    unittest.main()
