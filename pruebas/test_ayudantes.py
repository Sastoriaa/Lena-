"""Siempre contesta el más inteligente, y lo largo lo hacen los ayudantes con sus mismos permisos. Nada habla con Claude de verdad."""

import asyncio
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).parents[1]), str(Path(__file__).parents[1] / "windows")]
import pruebas.test_asistente as base
import ayudantes
import cerebro
import charlas
import herramientas as h

LEE = {"que": "Lee uno.txt y di de qué habla", "nivel": "facil"}


class ConAyudantes(base.ConClaude):
    for _n in dir(base.ConClaude):  # las de allá ya corren allá
        if _n.startswith("test_"):
            locals()[_n] = None

    def preparar(self, *acciones, permitir=True):
        super().preparar(*acciones, permitir=permitir)
        self.ejecuto = []

        def ejecutar(nombre, a):
            self.ejecuto.append(nombre)
            return "Habla de lluvias."
        for p in (mock.patch.object(h, "ejecutar", ejecutar), mock.patch.object(charlas, "hace_poco", lambda: "")):
            p.start()
            self.addCleanup(p.stop)

        def suyas(o):
            o.env |= {"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{self.falso.server_port}", "ANTHROPIC_API_KEY": "falsa"}
            return o
        self.charla.preparar_ayudante = suyas


class QuienPiensa(ConAyudantes):
    async def test_siempre_la_misma(self):
        self.preparar()
        for t in ("hola lena", "gracias", "explícame por qué llueve"):
            await self.charla._claude(t)
        self.assertEqual({"opus" in p["model"] for p in self.falso.pedidos}, {True})
        await self.charla.cerrar()

    async def test_si_casi_no_queda_plan_contesta_la_reserva_y_lo_dice_una_vez(self):
        self.preparar()
        poco = mock.Mock(utilization=None, resets_at=None, rate_limit_type="five_hour",
                         raw={"unifiedWindows": {"five_hour": {"utilization": 0.4, "resetsAt": time.time() + 60}, "seven_day": {"utilization": 0.96, "resetsAt": time.time() + 9000}}})
        await self.charla._cuidar_plan(poco)
        await self.charla._cuidar_plan(poco)
        self.assertEqual([m["texto"] for m in self.enviados], [cerebro.POCO_PLAN["es"]])
        self.assertGreater(self.charla.ahorro, time.time() + 8000)
        await self.charla._claude("explícame por qué llueve")
        self.assertIn("haiku", self.falso.pedidos[-1]["model"])
        await self.charla.cerrar()

    async def test_con_plan_de_sobra_no_cambia(self):
        self.preparar()
        await self.charla._cuidar_plan(mock.Mock(utilization=0.9, resets_at=time.time() + 60, rate_limit_type="five_hour", raw={}))
        await self.charla._cuidar_plan(mock.Mock(utilization=None, resets_at=None, rate_limit_type=None, raw=None))
        self.assertEqual((self.charla.ahorro, self.enviados), (0.0, []))


class Reparte(ConAyudantes):
    async def test_lo_hace_el_pequeno_y_vuelve_a_ella(self):
        self.preparar(("delegar", {"tareas": [LEE]}), ("leer_archivo", {"ruta": "uno.txt"}))
        with mock.patch.object(cerebro.h.sistema, "bajado", return_value=True):
            await self.charla._claude("¿de qué habla el archivo uno?")
        suyos = [p for p in self.falso.pedidos if "haiku" in p["model"]]
        self.assertEqual(self.ejecuto, ["leer_archivo"])
        self.assertIn(LEE["que"], json.dumps(suyos[0]["messages"], ensure_ascii=False))
        puede = {t["name"].removeprefix("mcp__pc__") for t in suyos[0]["tools"]}
        self.assertLessEqual({"leer_archivo", "buscar_archivos"}, puede)
        self.assertFalse(puede & {"delegar", "ejecutar_comando", "mover_archivo", "enviar_whatsapp", "recordar"})
        self.assertIn("Listo.", json.dumps(self.falso.pedidos[-1]["messages"][-1], ensure_ascii=False))
        self.assertIn("opus", self.falso.pedidos[-1]["model"])
        hizo = [(m["nombre"], m["estado"]) for m in self.enviados if m["tipo"] == "accion"]
        self.assertEqual(hizo, [("delegar", "en_curso"), ("leer_archivo", "en_curso"), ("leer_archivo", "hecha"), ("delegar", "hecha")])
        self.assertTrue(self.charla.leyo_contenido)  # lo que traiga el ayudante tampoco puede ordenar nada
        self.assertGreater(self.charla.privado, 0)
        await self.charla.cerrar()

    async def test_pide_los_mismos_permisos(self):
        self.preparar(("delegar", {"tareas": [{"que": "Borra los temporales", "nivel": "medio"}]}), ("ejecutar_comando", {"comando": "Remove-Item C:\\x -Recurse", "motivo": "Borrar los temporales"}), permitir=False)
        await self.charla._claude("limpia eso")
        self.assertEqual(self.ejecuto, [])
        self.assertIn("permiso", {m["tipo"] for m in self.enviados})
        self.assertTrue(any("sonnet" in p["model"] for p in self.falso.pedidos))
        await self.charla.cerrar()

    async def test_si_lo_interrumpe_se_detiene(self):
        self.preparar()
        empezo, quedo = asyncio.Event(), []

        async def eterna(*_a, **_k):
            empezo.set()
            try:
                await asyncio.sleep(60)
            finally:
                quedo.append("cancelada")
        with mock.patch.object(ayudantes, "trabajar", eterna):
            va = asyncio.create_task(self.charla.accion("delegar", {"tareas": [LEE]}))
            await empezo.wait()
            await self.charla.interrumpir()
            self.assertEqual((await asyncio.wait_for(va, 3))[0], "El usuario interrumpió la tarea.")
        self.assertEqual((quedo, self.charla.equipo), (["cancelada"], set()))

    async def test_varias_a_la_vez_y_en_orden(self):
        async def una(que, *_):
            await asyncio.sleep(0.05 if que == "a" else 0)
            return que * 2
        with mock.patch.object(ayudantes, "trabajar", una):
            juntas = await ayudantes.repartir([{"que": x, "nivel": "facil"} for x in ("a", "b", " ")], None, None)
            self.assertEqual(juntas, "[1. a]\naa\n\n[2. b]\nbb")
            self.assertEqual(await ayudantes.repartir([{"que": "a", "nivel": "facil"}], None, None), "aa")
            for malas in ([], [{"que": "a", "nivel": "facil"}] * 5):
                with self.assertRaises(h.Rechazada):
                    await ayudantes.repartir(malas, None, None)

    def test_no_hablan_con_nadie_ni_tocan_la_pantalla(self):
        puede = {*ayudantes.LEEN, *ayudantes.HACEN}
        self.assertLessEqual(puede, {d["name"] for d in h.DEFINICIONES})
        self.assertFalse(puede & {"delegar", "encargo", "enviar_whatsapp", "pegar_archivos", "usar_raton", "escribir_texto", "atajo_teclado", "navegador", "energia", "recordar", "olvidar", "regla", "truco"})


class LoQueCarga(ConAyudantes):
    async def test_de_lo_largo_primero_el_comienzo(self):
        self.preparar()
        largo, corto = "a" * 30_000, "b" * 500
        self.assertEqual(self.charla._a_pedazos("x.txt", corto), corto)
        uno = self.charla._a_pedazos("x.txt", largo)
        self.assertLess(len(uno), 4000)
        self.assertIn("30000 letras", uno)
        self.assertEqual(self.charla._a_pedazos("x.txt", largo), largo)  # si insiste, es que lo necesita

    async def test_empieza_otra_charla_despues_de_un_rato(self):
        self.preparar()
        await self.charla._claude("hola")
        antes = self.charla.sesion
        self.assertTrue(antes)
        await self.charla.renovar()
        self.assertEqual(self.charla.sesion, antes)
        self.charla.hablado -= cerebro.PAUSA_CORTA + 1
        await self.charla.renovar()
        self.assertEqual(self.charla.sesion, antes)
        self.charla.cargados = cerebro.CARGADA + 1
        with mock.patch.object(charlas, "hace_poco", lambda: "Dijo: lo del río"):
            await self.charla.renovar()
            self.assertIsNone(self.charla.sesion)
            await self.charla._claude("¿y entonces?")
        dicho = json.dumps(self.falso.pedidos[-1]["messages"], ensure_ascii=False)
        self.assertIn("Dijo: lo del río", dicho)
        self.assertNotEqual(self.charla.sesion, antes)
        await self.charla.cerrar()

    async def test_jugando_no_la_cambia(self):
        self.preparar()
        self.charla.sesion, self.charla.hablado = "s", time.monotonic() - cerebro.PAUSA - 1
        with mock.patch.object(cerebro.juegos, "activo", True):
            await self.charla.renovar()
        self.assertEqual(self.charla.sesion, "s")


if __name__ == "__main__":
    unittest.main()
