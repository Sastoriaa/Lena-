"""Pruebas del simulador de Pokémon: que le cuente bien la partida y que Lena use lo que contesta."""

import random
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import pruebas.test_vgc as base
import simulador
import vgc

DE_VERDAD = Path.home() / ".lena/programas/motor-pokemon/jugada.exe"


class Simulador(base.Vgc):
    # las de `Vgc` ya corren en su archivo
    for _n in [n for n in dir(base.Vgc) if n.startswith("test_")]:
        locals()[_n] = None

    def setUp(self):
        super().setUp()
        simulador._listo.clear()
        vgc._dado = (None, -1)

    def test_le_cuenta_la_partida(self):
        vgc.vgc("guardar_equipo", "", "", lambda: base.EQUIPO)
        m = self.mirar(base.PREVIA, base.EMPIEZA, base.TURNO1)
        m.recibir("battle-f-1", "|-sidestart|p1: Rival Malo|move: Tailwind\n|-fieldstart|move: Trick Room|[of] p1b: Gato\n|upkeep\n|turn|3\n")
        p = m.partida
        t = simulador.mundo(p, random.Random(1)).split("\n")
        self.assertEqual(t[:4], ["mundo", "turno\t3", "clima\tsunnyday:3", "raro\ttrickroom:4"])
        self.assertIn("lado\t1\ttailwind:3", t)
        suyo = next(x for x in t if x.startswith("mon\t0\tGarchomp"))
        for pedazo in ("vida=100", "puntos=2,32,0,0,0,32", "objeto=Clear Amulet", "movimientos=Earthquake,Protect,Dragon Claw,Rock Slide", "cambios=-1,0,0,0,0,0,0"):
            self.assertIn(pedazo, suyo.split("\t"))
        self.assertNotIn("recien=si", suyo)  # ya se movió: Fake Out no le serviría
        fuego = next(x for x in t if "Charizard-Mega-Y" in x).split("\t")
        self.assertIn("habilidad=Drought", fuego)
        self.assertEqual(set(next(x for x in fuego if x.startswith("movimientos="))[12:].split(",")), {"Heat Wave", "Protect"})
        gato = next(x for x in t if x.startswith("mon\t0\tIncineroar")).split("\t")
        self.assertIn("estado=brn", gato)
        self.assertNotIn("recien=si", gato)  # lo hicieron retroceder: ya gastó su turno

    def test_pañuelo_y_proteger(self):
        m = self.mirar(base.PREVIA, base.EMPIEZA)
        p = m.partida
        g = p.campo["p2a"]
        g.objeto = "Choice Scarf"
        p.leer("|move|p2a: Chompi|Rock Slide|p1a: Fuego|[spread] p1a,p1b\n|upkeep\n|turn|2")
        self.assertIn("choicelock:::Rock Slide", simulador.mundo(p, random.Random(1)))
        g.protegido = 2
        self.assertIn("stall:2:9", simulador.mundo(p, random.Random(1)))
        p.leer("|switch|p2a: Otro|Incineroar, L50|100/100")
        self.assertEqual((g.ultimo, g.protegido), ("", 0))

    def test_lo_usa_al_aconsejar(self):
        sale = "mundos\t8\t120345\nyo\t62\t70\tGarchomp Earthquake + Incineroar Fake Out a Charizard\tCharizard Heat Wave\nyo\t58\t30\tGarchomp Protect\t\nrival\t40\t100\tCharizard Heat Wave\t\n"
        with mock.patch.object(simulador, "PROGRAMA", Path(__file__)), mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, sale, "")) as corre:
            self.mirar(base.PREVIA, base.EMPIEZA)
            r = vgc.contexto()
            self.assertIn("El simulador probó 120.345 jugadas", r)
            self.assertIn("- Garchomp Earthquake + Incineroar Fake Out a Charizard: 62, usarla 70 % de las veces; lo que peor le va: Charizard Heat Wave", r)
            self.assertIn("Lo que más le conviene al rival: Charizard Heat Wave (100 %).", r)
            self.assertEqual(corre.call_count, 1)  # empezó al llegar el turno: preguntar no lo repite
            self.assertEqual(corre.call_args.kwargs["input"].count("mundo\n"), simulador.MUNDOS)
            corre.return_value = subprocess.CompletedProcess([], 1, "", "BadState")
            vgc.mirador.partida.leer("|turn|2")
            self.assertNotIn("simulador probó", vgc.contexto())  # si no puede, lo demás sale igual

    def test_sin_el_programa_o_en_individuales(self):
        self.mirar(base.PREVIA, base.EMPIEZA)
        self.assertNotIn("simulador", vgc.analizar(vgc.mirador.partida))
        with mock.patch.object(simulador, "PROGRAMA", Path(__file__)):
            vgc.mirador.partida.campo.pop("p1b")
            self.assertEqual(simulador.consejo(vgc.mirador.partida), "")

    @unittest.skipUnless(DE_VERDAD.exists(), "sin el motor")
    def test_de_verdad(self):
        vgc.vgc("guardar_equipo", "", "", lambda: base.EQUIPO)
        with mock.patch.object(simulador, "PROGRAMA", DE_VERDAD), mock.patch.object(simulador, "SEGUNDOS", 0.2):
            m = self.mirar(base.PREVIA, base.EMPIEZA, base.TURNO1)
            m.partida.campo["p2a"].objeto = "Soft Sand"  # el de `EQUIPO` no existe en Champions
            m.partida.cambio += 1
            r = simulador.consejo(m.partida, 15)
        self.assertRegex(r, r"El simulador probó [\d.]+ jugadas")
        self.assertIn("Garchomp", r)
        self.assertIn("Charizard-Mega-Y", r)


if __name__ == "__main__":
    unittest.main()
