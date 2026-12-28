"""Pruebas de lo que se pone para acompañarlo: gafas, libro o vendas, según lo que él hace."""

import asyncio
import time
import unittest
from datetime import datetime
from unittest import mock

import pruebas.test_asistente as base  # deja todos los datos en una carpeta aparte
import acompana
import agenda
import atajos
import comun
import modos
import servidor

HOY = datetime(2026, 12, 28)


def bloque(que, desde, hasta=""):
    return {"que": que, "desde": desde, "hasta": hasta, "de": "horario"}


class Acompana(unittest.TestCase):
    def setUp(self):
        acompana._visto.clear()
        acompana._pedido = ("", 0.0)
        self.assertTrue(agenda.ARCHIVO.is_relative_to(base.FALSOS))
        agenda.ARCHIVO.unlink(missing_ok=True)

    def test_segun_el_horario(self):
        dia = [bloque("Clase de pediatría", "07:00", "09:00"), bloque("Entreno de judo", "18:00", "19:30"), bloque("Leer un rato", "21:00"), bloque("Turno de estudio", "23:00", "01:00")]
        for hora, minuto, cual in ((6, 50, ""), (7, 30, "gafas"), (9, 0, ""), (17, 35, ""), (17, 45, "vendas"), (19, 0, "vendas"), (19, 31, ""), (21, 30, "libro"), (22, 5, ""), (23, 30, "gafas")):
            with self.subTest(f"{hora}:{minuto}"):
                self.assertEqual(acompana.toca(dia, HOY.replace(hour=hora, minute=minuto)), cual)
        for que in ("Comprar una caja de box", "Reunión", "Entregar el informe", "Almuerzo"):
            self.assertIn(acompana.toca([bloque(que, "10:00")], HOY.replace(hour=10)), ("", "vendas") if "box" in que else ("",))

    def test_segun_lo_que_hace(self):
        entreno = [bloque("entreno", "18:00", "19:00")]
        ahora = HOY.replace(hour=18, minute=10)
        self.assertEqual(acompana.toca(entreno, ahora, modo="estudio"), "gafas")
        self.assertEqual(acompana.toca([], ahora, juego="profesor"), "gafas")
        self.assertEqual(acompana.toca([], ahora, juego="trivia"), "")
        acompana.usar("libro")
        self.assertEqual(acompana.toca(entreno, ahora), "libro")
        acompana._visto["libro"] = time.monotonic() - acompana.RECIENTE - 1
        self.assertEqual(acompana.toca(entreno, ahora), "vendas")
        acompana.pedir("nada")
        self.assertEqual(acompana.toca(entreno, ahora, modo="estudio"), "")
        acompana.pedir("gafas")
        self.assertEqual(acompana.toca([], ahora), "gafas")

    def test_se_lo_pone_y_lo_sabe(self):
        async def probar():
            a = servidor.Asistente({})
            a.ciclo = asyncio.get_running_loop()
            a.enviar = mock.AsyncMock()
            self.assertEqual(await asyncio.to_thread(a._al_arreglarse, "leer_un_libro"), "Listo.")
            self.assertEqual(a.lleva["cosa"], "libro")
            self.assertIn("un libro abierto que flota", a.charla.lleva)
            await asyncio.to_thread(a._al_arreglarse, "quitarse_accesorio")
            self.assertEqual(a.lleva["cosa"], "")
            a.ajustes["se_arregla"] = False
            with self.assertRaises(comun.Rechazada):
                await asyncio.to_thread(a._al_arreglarse, "ponerse_gafas")
            a.ajustes["se_arregla"] = True
            acompana._pedido = ("", 0.0)
            with mock.patch.object(modos, "activo", {"nombre": "estudio", "hasta": 0}):
                await a.arreglar()
            self.assertEqual(a.lleva["cosa"], "gafas")
        asyncio.run(probar())


    def test_pedirselo_no_es_pedir_musica(self):
        for frase, accion in {"Ponte unas gafas": "ponerse_gafas", "ponte los lentes": "ponerse_gafas", "ponte las vendas": "ponerse_vendas", "quítate las gafas": "quitarse_accesorio"}.items():
            self.assertEqual(atajos.buscar(frase), ("arreglarse", {"accion": accion}), frase)
        self.assertEqual(atajos.buscar("ponte una canción de Feid"), ("poner_musica", {"busqueda": "feid"}))
        self.assertIsNone(atajos.buscar("ponte a leer un libro"))


class PanelDelDia(unittest.TestCase):
    def test_lo_que_se_toca_en_la_ventana(self):
        async def probar():
            agenda.ARCHIVO.unlink(missing_ok=True)
            a = servidor.Asistente({})
            a.ciclo = asyncio.get_running_loop()
            enviados = []

            async def enviar(m):
                enviados.append(m)
            a.enviar = enviar
            await a.recibir({"tipo": "dia", "orden": "agregar", "que": "Comprar pan"})
            await a.recibir({"tipo": "dia", "orden": "mover", "n": 1})
            d = [m for m in enviados if m["tipo"] == "dia"]
            self.assertEqual([t["que"] for t in d[-1]["tareas"]], ["Comprar pan"])
            self.assertTrue(d[-1]["titulo"].startswith("Mañana, "))
            await a.recibir({"tipo": "dia", "orden": "marcar", "n": d[-1]["tareas"][0]["n"], "hecha": True})
            self.assertEqual(agenda.abiertas(), [])
        asyncio.run(probar())


if __name__ == "__main__":
    unittest.main()
