"""Pruebas de los guiones propios de `conectados/`: el diario de entrenos, la actividad, las películas, el celular, el micrófono y Norbanner. Todo de mentira."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import numpy as np

import pruebas.test_asistente  # noqa: F401  (deja los datos en una carpeta aparte)
import oido

CONECTADOS = Path(__file__).resolve().parent.parent / "conectados"


def guion(nombre: str):
    e = importlib.util.spec_from_file_location(f"guion_{Path(nombre).stem}", CONECTADOS / nombre)
    m = importlib.util.module_from_spec(e)
    e.loader.exec_module(m)
    return m


class Entrenos(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.e = guion("entrenos/entrenos.py")
        self.e.ARCHIVO = Path(t.name) / "entrenos.json"

    def test_anota_y_ve_la_marca(self):
        e = self.e
        ayer = (date.today() - timedelta(days=1)).isoformat()
        self.assertNotIn("Marca nueva", e.anotar("pecho", "60", "press de banca 3x8 60; fondos 3x10", "", ayer))
        self.assertIn("Marca nueva en Press de Bánca, 3x8 con 62,5 kg", e.anotar("pecho", "0", "Press de Bánca 3x8 con 62,5 kg", "", "hoy"))
        self.assertNotIn("Marca nueva", e.anotar("pecho", "0", "press de banca 5x5 50", "", "hoy"))
        self.assertIn("La última vez, hoy: 5x5 con 50 kg. Su mejor marca: 3x8 con 62,5 kg", e.progreso("banca"))
        self.assertIn("2 días entrenados, 1 h 00 min: pecho 3", e.ver("7"))
        e.borrar_ultimo()
        self.assertEqual(len(e.leer()), 2)

    def test_libras_dias_y_lo_que_no_entiende(self):
        e = self.e
        e.anotar("pierna", "0", "sentadilla 5 por 5 225 lb", "", "hoy")
        self.assertAlmostEqual(e.leer()[0]["ejercicios"][0]["peso"], 102.1)
        for mal in (("x", "0", "press fuerte", "", "hoy"), ("x", "0", "", "", "2999-01-01"), ("x", "0", "", "", "algún día")):
            with self.assertRaises(SystemExit):
                e.anotar(*mal)
        self.assertEqual(len(e.leer()), 1)
        self.assertEqual(e.el_dia("lunes").weekday(), 0)
        self.assertLessEqual(e.el_dia("domingo"), date.today())

    def test_un_archivo_danado_no_se_pisa(self):
        self.e.ARCHIVO.write_text("{roto", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.e.anotar("x", "0", "", "", "hoy")
        self.assertEqual(self.e.ARCHIVO.read_text(encoding="utf-8"), "{roto")


class Actividad(unittest.TestCase):
    def setUp(self):
        self.a = guion("actividad/actividad.py")

    def test_suma_por_programa(self):
        with mock.patch.object(self.a, "usado", return_value=[("zen", "Apuntes", 3000), ("Showdown", "Battle", 2400), ("zen", "Otra", 60), ("nada", "", 5)]):
            r = self.a.resumen("ayer")
            self.assertTrue(r.startswith("Ayer: 1 h 31 min en el PC.\n- zen: 51 min — Apuntes (50 min)\n- Showdown: 40 min"))
            self.assertNotIn("nada", r)
            self.assertEqual(self.a.cuanto("apunt, battle", "ayer"), "Ayer, con «apunt, battle»: 1 h 30 min.")
        with self.assertRaises(SystemExit):
            self.a.periodo("el otro día")

    def test_si_la_apago_no_se_prende_sola(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(self.a, "APAGADA", Path(t) / "a.json"), mock.patch.object(self.a.psutil, "process_iter", return_value=[]), \
                mock.patch.object(self.a, "prendida", return_value=False), mock.patch.object(self.a.subprocess, "Popen") as abre:
            self.a.apagar()
            self.assertIn("apagada", self.a.prender(True))
            abre.assert_not_called()


class Peliculas(unittest.TestCase):
    def test_lo_que_le_pide_al_reproductor(self):
        p, pedidos = guion("peliculas/pelicula.py"), []
        with mock.patch.object(p, "pedir", lambda *o, si_cerrado=True: pedidos.append(o) or 1), mock.patch.object(p, "estado", return_value="así va"), mock.patch.object(p.time, "sleep"):
            for a in (("adelantar", "-10"), ("ir_al_minuto", "2.5"), ("volumen", "500"), ("pausar",), ("ver_subtitulos", "no")):
                self.assertEqual(p.main(*a), "así va")
            self.assertIn("Cerrada", p.main("cerrar"))
        self.assertEqual([x for x in pedidos if x != ("get_property", "pid")], [
            ("seek", -10.0, "relative"), ("seek", 150.0, "absolute"), ("set_property", "volume", 130), ("set_property", "pause", True), ("set_property", "sub-visibility", False), ("quit-watch-later",)])
        self.assertEqual((p.reloj(3725), p.reloj(65)), ("1:02:05", "1:05"))

    def test_si_no_cuadra_deja_el_subtitulo_como_estaba(self):
        p = guion("peliculas/pelicula.py")
        with tempfile.TemporaryDirectory() as t, mock.patch.object(p, "pedir"), mock.patch.object(p.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "")):
            s = Path(t) / "a.srt"
            s.write_text("uno", encoding="utf-8")
            self.assertIn("lo dejé como vino", p.cuadrar("a.mkv", str(s)))
            self.assertEqual([x.name for x in Path(t).iterdir()], ["a.srt"])


class Celular(unittest.TestCase):
    def test_sin_instalar_dice_como(self):
        c = guion("celular/celular.py")
        with mock.patch.object(c.shutil, "which", return_value=None), mock.patch.object(c.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")), \
                mock.patch.object(Path, "exists", return_value=False), self.assertRaises(SystemExit) as e:
            c.main("sonar")
        self.assertIn("Microsoft Store", str(e.exception))

    def test_usa_el_que_esta_cerca(self):
        c, ordenes = guion("celular/celular.py"), []

        def falso(o, **_):
            ordenes.append(o[1:])
            return subprocess.CompletedProcess(o, 0, "abc\n" if "--id-only" in o else "", "")
        with mock.patch.object(c, "programa", return_value="x"), mock.patch.object(c.subprocess, "run", falso):
            c.main("sms", "300", "hola")
            self.assertEqual(ordenes[-1], ["--device", "abc", "--send-sms", "hola", "--destination", "300"])
        d = json.loads((CONECTADOS / "celular.json").read_text(encoding="utf-8"))
        self.assertNotIn("sms", d["libres"])  # cuesta plata y le llega a otra persona: pregunta


@unittest.skipIf(sys.platform != "win32", "es de Windows")
class Norbanner(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.n, self.mando, self.abierto = guion("norbanner/norbanner.py"), [], True
        self.n.ARCHIVO, self.n.ANTES = Path(t.name) / "shell.json", Path(t.name) / "antes/norbanner.json"
        self.n.prendido, self.n.mandar = lambda: 1 if self.abierto else None, self.mando.append
        self.n.ARCHIVO.write_text(json.dumps({"version": 4, "theme": {"mode": "dark", "source": "wallpaper", "sourceColor": "#9ccbfb"}, "bar": {"side": "left", "pins": ["a"]},
                                              "desktop": {"widgets": [{"kind": "clock", "style": "stacked", "x": 0.03, "y": 0.01, "tilt": 5}]}}), encoding="utf-8")

    def lee(self):
        return json.loads(self.n.ARCHIVO.read_text(encoding="utf-8"))

    def test_cambia_solo_lo_que_se_le_pide_y_lo_devuelve(self):
        antes = self.lee()
        self.n.main("ajustar", "bar.side", "Bottom")
        self.n.main("ajustar", "appearance.neonFrame", "no")
        self.n.main("colores", "#FF4D6D")
        d = self.lee()
        self.assertEqual((d["bar"], d["appearance"], d["theme"]["source"], d["theme"]["sourceColor"]), ({"side": "bottom", "pins": ["a"]}, {"neonFrame": False}, "custom", "#ff4d6d"))
        self.assertEqual(self.mando, ["reload"] * 3)
        d["bar"]["pins"] = ["a", "b"]  # él fijó otro programa después
        self.n.ARCHIVO.write_text(json.dumps(d), encoding="utf-8")
        for _ in range(3):
            self.n.main("deshacer")
        d = self.lee()
        self.assertEqual((d["bar"]["side"], d["bar"]["pins"], d["theme"]), ("left", ["a", "b"], antes["theme"]))
        with self.assertRaises(SystemExit):
            self.n.main("deshacer")

    def test_no_guarda_lo_que_no_existe(self):
        antes = self.n.ARCHIVO.read_text(encoding="utf-8")
        for clave, valor, dice in (("bar.side", "diagonal", "left, right"), ("bar.sid", "left", "bar.side"), ("border.thickness", "900", "de 2 a 60"), ("theme.sourceColor", "color hormiga", "#rrggbb"),
                                   ("appearance.neonFrame", "quizás", "sí o no"), ("general.autoUpdate", "si", "No conozco")):
            with self.assertRaises(SystemExit) as e:
                self.n.main("ajustar", clave, valor)
            self.assertIn(dice, str(e.exception))
        self.assertEqual((self.n.ARCHIVO.read_text(encoding="utf-8"), self.mando), (antes, []))
        self.n.ARCHIVO.write_text("{dañado", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.n.main("modo", "claro")
        self.assertEqual(self.n.ARCHIVO.read_text(encoding="utf-8"), "{dañado")

    def test_colores_por_su_nombre(self):
        self.n.main("ajustar", "appearance.neonFrame", "no")
        self.n.main("ajustar", "appearance.neonColor", "Morado")
        self.assertEqual(self.lee()["appearance"], {"neonFrame": True, "neonColor": "#9b4dff"})  # pedir un color es querer verlo
        self.n.main("colores", "azul")
        self.assertEqual(self.lee()["theme"]["sourceColor"], "#2f6bff")

    def test_widgets(self):
        self.n.main("poner", "texto", "--lugar", "izquierda", "--texto", "Repasar sepsis\nLlamar al dentista")
        self.n.main("poner", "reloj", "--estilo", "neon")
        reloj, texto = self.lee()["desktop"]["widgets"]
        self.assertEqual((reloj["style"], reloj["x"], reloj["tilt"], reloj["width"]), ("neon", 0.03, 5, 340))  # sigue donde él lo puso
        self.assertEqual((texto["kind"], texto["x"], texto["height"]), ("text", .05, 92))
        self.assertIn("quité", self.n.main("quitar", "texto"))
        self.assertIn("No había", self.n.main("quitar", "mascota"))
        self.assertEqual(len(self.lee()["desktop"]["widgets"]), 1)
        for mal in (("poner", "texto"), ("poner", "reloj", "--estilo", "raro"), ("poner", "nevera")):
            with self.assertRaises(SystemExit):
                self.n.main(*mal)

    def test_ordenes(self):
        for orden, llega in ((("panel", "menu", "abrir"), "launcher open"), (("panel", "mezclador", "abrir"), "osd mixer"), (("cerrar",), "drawers close"), (("ir", "2"), "workspace 2"),
                             (("editar", "si"), "desktop edit on"), (("editar", "no"), "desktop edit off"), (("fondo", "C:/a b.png"), f"wallpaper set {Path('C:/a b.png')}")):
            self.n.main(*orden)
            self.assertEqual(self.mando.pop(), llega)
        self.abierto = False  # cerrado, los ajustes se guardan para cuando abra
        self.n.main("modo", "claro")
        self.assertEqual((self.lee()["theme"]["mode"], self.mando), ("light", []))
        self.assertIn("bar.side", self.n.main("ajustes", "lado"))

    def test_poner_el_que_trae_a_lena_y_volver(self):
        casa = self.n.ARCHIVO.parent
        self.n.PROGRAMA, self.n.CON_LENA, self.n.OFICIAL = casa / "norbanner.exe", casa / "mio.exe", casa / "oficial/norbanner.exe"
        self.n.quien = lambda exe: (exe.read_text().startswith("lena"), tuple(map(int, exe.read_text().split()[1].split("."))))
        self.n.PROGRAMA.write_text("oficial 0.2.42")
        abre, self.n.time = [True], mock.Mock(monotonic=iter(range(10_000)).__next__)

        def abrir():
            self.abierto = abre.pop(0) if abre else True
        self.n.abrir = abrir
        self.n.mandar = lambda orden: (self.mando.append(orden), setattr(self, "abierto", orden != "quit"))
        with self.assertRaises(SystemExit):  # todavía no se ha construido
            self.n.main("version", "lena")
        self.n.CON_LENA.write_text("lena 0.2.42")
        self.assertIn("a mí", self.n.main("version", "lena"))
        self.assertEqual((self.n.PROGRAMA.read_text(), self.n.OFICIAL.read_text(), self.mando, self.abierto), ("lena 0.2.42", "oficial 0.2.42", ["quit"], True))
        self.assertIn("Ya estaba", self.n.main("version", "lena"))
        self.assertIn("volvió", self.n.main("version", "oficial"))
        self.assertIn("el oficial", self.n.main("version"))
        abre[:] = [False]  # el mío no abre: vuelve el que había
        with self.assertRaises(SystemExit) as e:
            self.n.main("version", "lena")
        self.assertIn("dejé el que había", str(e.exception))
        self.assertEqual((self.n.PROGRAMA.read_text(), self.abierto), ("oficial 0.2.42", True))
        self.n.PROGRAMA.write_text("oficial 0.3.0")  # salió uno nuevo: poner el mío sería devolverlo
        with self.assertRaises(SystemExit) as e:
            self.n.main("version", "lena")
        self.assertIn("rehacer", str(e.exception))
        self.assertEqual(sorted(x.name for x in casa.glob("norbanner.*")), ["norbanner.exe"])

    def test_lo_que_dice_el_archivo_lo_entiende_el_guion(self):
        d = json.loads((CONECTADOS / "norbanner.json").read_text(encoding="utf-8"))["acciones"]
        self.assertEqual(set(d["poner"]["datos"]["tipo"]["entre"]), set(self.n.WIDGETS))
        self.assertEqual(set(d["poner"]["datos"]["lugar"]["entre"]), set(self.n.LUGARES))
        self.assertEqual(set(d["panel"]["datos"]["cual"]["entre"]), {*self.n.PANELES, "mezclador"})


class MicrofonoLimpio(unittest.TestCase):
    def setUp(self):
        self.m = guion("microfono/limpio.py")

    def pasar(self, cada: int, trozos: int = 3000):
        """Un micrófono y un cable con relojes distintos: el cable pide uno de más o de menos cada tanto."""
        paso, voz, salio = self.m.Paso(lambda x: x.copy()), np.sin(np.arange(480 * trozos) * .05).astype(np.float32), []
        for i in range(trozos):
            paso.entra(voz[i * 480:(i + 1) * 480, None])
            for _ in range(0 if cada < 0 and i % -cada == 0 else 2 if cada > 0 and i % cada == 0 else 1):
                hueco = np.empty((480, 2), np.float32)
                paso.sale(hueco, 480)
                salio.append(hueco[:, 0].copy())
        return paso, np.concatenate(salio)

    def test_relojes_distintos_no_cortan_la_voz(self):
        for cada in (700, -700):  # mucho más de lo que se corren dos aparatos de verdad
            with self.subTest(cada):
                paso, salio = self.pasar(cada)
                self.assertEqual(paso.cortes, 0)
                self.assertLess(np.abs(np.diff(salio[480 * 20:])).max(), .06)  # sin saltos
                self.assertLess(len(paso.cola), self.m.COLCHON * 4)  # ni se va atrasando

    def test_si_falta_voz_calla_y_sigue(self):
        paso, _ = self.pasar(0, 20)
        hueco = np.ones((480, 2), np.float32)
        for _ in range(5):
            paso.sale(hueco, 480)
        self.assertEqual((paso.cortes, np.abs(hueco).max()), (1, 0))
        for _ in range(5):
            paso.entra(np.ones((480, 1), np.float32))
        paso.sale(hueco, 480)
        self.assertEqual(hueco.min(), 1)

    def test_apagar_solo_devuelve_lo_que_el_puso(self):
        with tempfile.TemporaryDirectory() as t:
            self.m.AJUSTES = Path(t) / "a.json"
            self.m.guardar(encendido=True, microfono="Mic A")
            hay = {"Mic A": "a", "Mic B": "b", self.m.SALIDA: "v"}
            for usa, pone in (("v", ["a"]), ("b", [])):  # si ya escogió otro, se queda ese
                puestos = []
                with mock.patch.multiple(self.m, microfonos=lambda: hay, predeterminado=lambda: usa, poner=puestos.append, _acceso=lambda: Path(t) / "no.lnk"):
                    self.m.apagar()
                self.assertEqual(puestos, pone)
            self.assertFalse(self.m.ajustes()["encendido"])

    def test_ella_oye_el_de_verdad(self):
        sd = mock.Mock(query_devices=lambda: [{"name": n, "max_input_channels": c} for n, c in (
            ("Asignador de sonido", 2), ("CABLE Output (VB-Audio Virtual ", 2), ("Micrófono (TONOR TD510 Dynamic ", 2))])
        with tempfile.TemporaryDirectory() as t, mock.patch.object(oido, "LIMPIO", Path(t) / "a.json"):
            self.assertIsNone(oido.el_de_verdad(sd))
            for encendido, cual in ((True, 2), (False, None)):
                oido.LIMPIO.write_text(json.dumps({"encendido": encendido, "microfono": "Micrófono (TONOR TD510 Dynamic Mic)"}), encoding="utf-8")
                self.assertEqual(oido.el_de_verdad(sd), cual)


if __name__ == "__main__":
    unittest.main()
