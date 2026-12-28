"""Pruebas de cómo aprende la manera de pronunciar de su dueño, y de cómo la usa para entenderlo."""

import asyncio
import json
import unittest
from unittest import mock

import pruebas.test_asistente as base  # deja todos los datos en una carpeta aparte
import atajos
import cerebro
import herramientas as h
import oido
import pronuncia as p
import servidor
import vocabulario

CONOCIDOS = ["PRIDE", "Kendrick Lamar", "The Weeknd", "Creep", "Radiohead", "Feid", "Drake", "Taylor Swift", "Samuel", "Maná", "Discord", "Carlos Vives"]
EN_PARTIDA = ["Rillaboom", "Tailwind", "Garchomp"]


def frase(trozo: str) -> str:
    return next(f for g in p.TEXTOS.values() for f in g if trozo in f)


class Pronuncia(unittest.TestCase):
    def setUp(self):
        self.assertTrue(p.ARCHIVO.is_relative_to(base.FALSOS), p.ARCHIVO)
        p.ARCHIVO.unlink(missing_ok=True)
        p._sabe = p._oreja = None

    def entiende(self, texto: str, jugando: bool = False) -> list[str]:
        return p.arreglar([texto], EN_PARTIDA if jugando else CONOCIDOS, jugando, lambda v: atajos.buscar(v) is not None)

    def test_los_sonidos_no_son_las_letras(self):
        lejos = lambda a, b: min(p.Oreja().comparar(x, y) / len(x) for x in p.lecturas(a) for y in p.lecturas(b))
        self.assertLess(lejos("Pride", "prai"), 0.15)
        self.assertLess(lejos("Discord", "discor"), 0.15)
        self.assertGreater(lejos("Pride", "Praga"), 0.2)
        self.assertGreater(lejos("Feid", "Fito"), 0.3)

    def test_aprende_leyendo_y_despues_entiende(self):
        self.assertEqual(self.entiende("Lena, pon prai")[0], "Lena, pon prai")  # sin haberle leído, solo lo propone
        self.assertIn("Lena, pon PRIDE", self.entiende("Lena, pon prai"))
        self.assertIn(("PRIDE", "prai"), p.aprender_de(frase("{PRIDE}"), ["Lena, pon prai de Kendrick Lamar."], CONOCIDOS))
        self.assertEqual(self.entiende("Lena, pon prai")[0], "Lena, pon PRIDE")
        self.assertEqual(self.entiende("pon práid de kendri lamá")[0], "pon PRIDE de Kendrick Lamar")  # ni siquiera lo dijo igual
        self.assertIn("Lena, pon prai", self.entiende("Lena, pon prai"))  # lo que oyó no se pierde

    def test_la_orden_pegada_al_nombre(self):
        p.aprender_de(frase("{PRIDE}"), ["Lena Pompey de Kendrick Lamar."], CONOCIDOS)
        self.assertEqual(p._leer()["palabras"], {"pon PRIDE": {"pompey": 1}})
        self.assertEqual(self.entiende("Lena Pompey.")[0], "Lena pon PRIDE.")
        self.assertEqual(self.entiende("Me gusta Pompey")[0], "Me gusta Pompey")
        self.assertNotIn("pon PRIDE", p.nombres())

    def test_no_dana_lo_que_ya_estaba_bien(self):
        for t in p.TEXTOS["Canciones y apps"]:
            p.aprender_de(t, [p.limpia(t)], CONOCIDOS)
        for t in ("Escríbele a mi mamá que ya voy.", "pon Humble", "Pon algo tranquilo para estudiar", "Lena, busca los signos del dengue grave", "Pon la canción que te dije ayer",
                  "Lena, ¿qué tengo mañana?", "Pon algo de Taylor Swift", "Abre la carpeta de descargas", "ponte a leer un libro", ""):
            with self.subTest(t):
                self.assertEqual(self.entiende(t)[0], t)
        self.assertEqual(p.arreglar([], CONOCIDOS), [])

    def test_no_aprende_de_lo_que_no_se_entendio(self):
        self.assertEqual(p.aprender_de(frase("{PRIDE}"), ["el perro come mucho en la cocina"], CONOCIDOS), [])
        self.assertEqual(p.aprender_de(frase("{Tailwind}"), ["Si pone Trick Room, yo le tiro Taylor Swift con Whimsicott."], CONOCIDOS), [])  # ella ya es otra
        self.assertEqual(p.aprender_de("Hola.", ["", " "]), [])
        # Una oración en inglés enseña sonidos, no que «miguel» sea «window».
        p.aprender_de(frase("old window"), ["chi cheins de lai an clous di ol windou"], CONOCIDOS)
        self.assertFalse([x for x in p._leer()["palabras"] if x in ("window", "light", "old")])
        self.assertTrue(p._leer()["sonidos"])

    def test_las_palabras_en_ingles_arman_titulos(self):
        p.aprender_de(next(f for f in p.TEXTOS["Inglés diario"] if "all night" in f), ["uí cud bi tuguede ol nai jas laik dat."], CONOCIDOS)
        self.assertEqual(p._leer()["ingles"]["night"], {"nai": 1})
        self.assertFalse(p._leer()["palabras"])
        self.assertEqual(self.entiende("pon nai trein")[0], "pon nai trein")  # solo lo propone
        self.assertIn("pon night trein", self.entiende("pon nai trein"))
        self.assertEqual(self.entiende("abre la nai"), ["abre la nai"])

    def test_los_textos_traen_lo_mas_usado(self):
        dichas = {w.lower() for f in (*p.TEXTOS["Español diario"], *p.TEXTOS["Inglés diario"]) for w in f.replace("{", " ").replace("}", " ").split()}
        self.assertLessEqual({"que", "no", "una", "tengo", "todo", "verdad", "the", "you", "night", "love", "with", "right"}, {w.strip(".,¿?") for w in dichas})
        self.assertTrue(all(len(p.limpia(f)) < 70 for fs in p.TEXTOS.values() for f in fs))

    def test_lo_tuyo_se_arma_con_lo_que_usa(self):
        usa = ["Laura Pausini", "Skyfall (Remastered)", "HUMBLE.", "PRIDE", "laura pausini", "¥€$", "ab", "Los Diablitos", "Adele feat. X"]
        self.assertEqual(p.textos(usa)["Lo tuyo"], ("Lena, pon {Laura Pausini} y después {Skyfall}.", "Quiero escuchar {HUMBLE} y también {Los Diablitos}.", "Lena, pon {Adele}."))
        self.assertEqual(p.avance(usa)[0], ("Lo tuyo", 0, 5))
        self.assertNotIn("Lo tuyo", p.textos())
        # No se sabe en qué idioma está cada nombre: sirve cualquiera de los dos.
        self.assertGreater(p.parecido(p.textos(usa)["Lo tuyo"][0], "Lena, pon Laura Pausini y después Skyfall."), 0.99)
        p.aprender_de(p.textos(usa)["Lo tuyo"][0], ["Lena, pon Laura Pausini y depué eskai fol."], CONOCIDOS)
        self.assertEqual(p.avance(usa)[0], ("Lo tuyo", 2, 5))
        self.assertEqual(p.textos(usa)["Lo tuyo"][0], "Lena, pon {HUMBLE} y después {Los Diablitos}.")  # sigue con lo que falta
        self.assertEqual(self.entiende("pon eskai fol")[0], "pon Skyfall")
        self.assertIn("Laura Pausini", p.nombres())

    def test_lo_de_pokemon_solo_en_partida(self):
        p.aprender_de(frase("{Rillaboom}"), ["Yo creo que aquí es Protect con rilabun y Fake Out con Incineroar."], CONOCIDOS)
        self.assertEqual(self.entiende("pon algo de rilabun")[0], "pon algo de rilabun")
        self.assertEqual(self.entiende("salió el rilabun", jugando=True)[0], "salió el Rillaboom")
        self.assertNotIn("Rillaboom", p.nombres())
        self.assertIn("Rillaboom", p.nombres(jugando=True))

    def test_una_palabra_corriente_solo_si_la_orden_no_tenia_sentido(self):
        p.aprender_de("Súbele al volumen.", ["Suele al volumen."])
        self.assertEqual(self.entiende("suele al volumen")[0], "Súbele al volumen")
        self.assertEqual(self.entiende("eso suele pasar")[0], "eso suele pasar")

    def test_los_sonidos_que_suaviza(self):
        self.assertEqual(p.resumen(), "")
        for t, oyo in (("El doctor va a comprar el mejor calor.", "El doctó va a comprá el mejó caló."), ("Quiero entrenar y estudiar.", "Quiero entrená y estudiá.")):
            p.aprender_de(t, [oyo])
        self.assertIn("la r", p.habitos())
        p.corregir("Feid", "Fate")
        dice = p.resumen()
        self.assertIn("«fate» cuando dijo Feid", dice)
        with mock.patch.object(p, "resumen", return_value=dice):
            self.assertIn(dice, cerebro.instrucciones("Lena"))

    def test_aprende_cuando_la_corrige(self):
        self.assertEqual(h.aprender_palabra("Feid", "Fate"), "Aprendida.")
        self.assertEqual(self.entiende("pon algo de Fate")[0], "pon algo de Feid")
        h.aprender_palabra("Drake", "la que sonaba en la fiesta")  # cambió de idea: no es que lo pronuncie así
        self.assertNotIn("Drake", p._leer()["palabras"])
        self.assertIn("Feid", vocabulario.todas())

    def test_aprovecha_lo_que_ya_habia_leido(self):
        lectura = base.FALSOS / "lectura_pron.json"
        lectura.write_text(json.dumps([{"frase": "Lena, pon PRIDE de Kendrick Lamar.", "oyo": "Lena pon Parade de Kendrick Lamar."}, "basura"]), encoding="utf-8")
        p.empezar_con(lectura)
        self.assertEqual(p._leer()["palabras"], {"PRIDE": {"parade": 1}})
        p.olvidar()
        p.empezar_con(lectura)  # si pidió olvidarlo, no vuelve
        self.assertEqual(p._leer()["palabras"], {})

    def test_solo_guarda_palabras_y_cuentas(self):
        p.aprender_de(frase("{PRIDE}"), ["Lena, pon prai de Kendrick Lamar."])
        guardado = json.loads(p.ARCHIVO.read_text(encoding="utf-8"))
        self.assertEqual(set(guardado), {"palabras", "ingles", "sonidos", "leidas", "nombres"})
        self.assertLess(p.ARCHIVO.stat().st_size, 4000)

    def test_los_textos(self):
        self.assertGreaterEqual(len(p.TEXTOS["Órdenes"]), 10)
        for g, f in p.faltan():
            with self.subTest(f):
                self.assertEqual(p.parecido(f, p.limpia(f)), 1)
                self.assertNotIn("{", p.limpia(f))
        p.aprender_de(p.TEXTOS["Órdenes"][0], [p.TEXTOS["Órdenes"][0]])
        self.assertNotIn(p.TEXTOS["Órdenes"][0], [f for _, f in p.faltan()])

    def test_si_falla_queda_lo_que_se_oyo(self):
        o = oido.Oido(None, lambda: False, None)
        with mock.patch.object(p, "arreglar", side_effect=ValueError), self.assertLogs(level="ERROR"):
            self.assertEqual(o._como_lo_dice(["pon algo"]), ["pon algo"])


class LeerleLosTextos(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        p.ARCHIVO.unlink(missing_ok=True)
        p._sabe = p._oreja = None
        self.a = servidor.Asistente({"microfono": True})
        self.a.ciclo = asyncio.get_running_loop()
        self.a.oido.listo = lambda: True
        self.salio = []

        async def enviar(m):
            self.salio.append(m)
        self.a.enviar = enviar
        self.a._usa = lambda: []
        self.a.interrumpir = self.a.estado = mock.AsyncMock()

    def ultima(self) -> dict:
        return [m for m in self.salio if m["tipo"] == "clase"][-1]

    async def test_lee_salta_y_sigue_otro_dia(self):
        await self.a.recibir({"tipo": "pronunciacion", "orden": "empezar"})
        self.assertEqual([(g["nombre"], g["leidas"]) for g in self.ultima()["grupos"]], [(g, 0) for g in p.TEXTOS])
        self.assertIsNone(self.a.clase)  # todavía está escogiendo
        await self.a.recibir({"tipo": "pronunciacion", "orden": "empezar", "grupo": "Canciones y apps"})
        self.assertEqual((self.ultima()["grupo"], self.ultima()["n"], self.ultima()["de"]), ("Canciones y apps", 1, 10))
        self.assertEqual(self.a.oido.leer, self.a._al_pronunciar)
        await self.a._pronunciada(["Lena, pon prai de Kendrick Lamar."])
        self.assertEqual(self.ultima()["n"], 2)
        await self.a.recibir({"tipo": "pronunciacion", "orden": "saltar"})
        await self.a._pronunciada([self.ultima()["frase"]])
        await self.a.recibir({"tipo": "pronunciacion", "orden": "dejar"})
        fin = self.ultima()
        self.assertEqual((fin["fin"], fin["leidas"], fin["faltan"], fin["fallas"]), (True, 2, 8, [{"frase": "PRIDE", "oyo": "prai"}]))
        self.assertIsNone(self.a.clase)
        self.assertIsNone(self.a.oido.leer)
        await self.a.recibir({"tipo": "pronunciacion", "orden": "empezar", "grupo": "Canciones y apps"})
        self.assertEqual((self.ultima()["n"], self.ultima()["de"], self.ultima()["frase"][:18]), (1, 8, "Lena, pon Blinding"))

    async def test_lo_tuyo(self):
        self.a._usa = lambda: ["Adele", "Skyfall", "Los Diablitos"]
        await self.a.aprender_pronunciacion("empezar")
        self.assertEqual(self.ultima()["grupos"][0], {"nombre": "Lo tuyo", "leidas": 0, "de": 3})
        await self.a.aprender_pronunciacion("empezar", "Lo tuyo")
        self.assertEqual((self.ultima()["frase"], self.ultima()["de"]), ("Lena, pon Adele y después Skyfall.", 2))
        await self.a._pronunciada(["Lena, pon Adel y después eskai fol."])
        await self.a.aprender_pronunciacion("dejar")
        self.assertEqual((self.ultima()["faltan"], {f["frase"] for f in self.ultima()["fallas"]}), (1, {"Adele", "Skyfall"}))
        await self.a.aprender_pronunciacion("empezar", "Lo tuyo")
        self.assertEqual(self.ultima()["frase"], "Lena, pon Los Diablitos.")
        await self.a.aprender_pronunciacion("dejar")

    async def test_en_pedazos_y_mal_oida(self):
        with mock.patch.object(servidor, "LE_FALTA", 0.05):
            await self.a.aprender_pronunciacion("empezar", "Órdenes")
            await asyncio.gather(self.a._pronunciada(["Lena, súbele un poquito al volumen"]), self.a._pronunciada(["y después pausa la canción."]))
            self.assertEqual((self.ultima()["n"], self.a.clase["leidas"]), (2, 1))
            await self.a._pronunciada(["nada que ver"])
            self.assertEqual((self.ultima()["n"], self.ultima()["nota"]), (2, "No la oí bien. Léela otra vez."))
            await self.a._pronunciada(["nada que ver"])  # a la segunda sigue, sin aprender de eso
            self.assertEqual((self.ultima()["n"], self.a.clase["leidas"]), (3, 1))

    async def test_sin_microfono(self):
        self.a.ajustes["microfono"] = False
        await self.a.aprender_pronunciacion("empezar", "Órdenes")
        self.assertIn("micrófono", self.ultima()["error"])
        self.assertIsNone(self.a.clase)
        await self.a.aprender_pronunciacion("saltar")  # sin haber empezado no pasa nada

    async def test_por_voz(self):
        for dice in ("aprende cómo hablo", "aprende cómo pronuncio", "quiero enseñarte cómo pronuncio", "aprende mi acento"):
            self.assertEqual(atajos.buscar(dice), ("reconocer_voz", {"accion": "como_pronuncio"}), dice)
        self.assertEqual(atajos.buscar("aprende mi voz"), ("reconocer_voz", {"accion": "aprender"}))
        await asyncio.to_thread(self.a._al_reconocer, "como_pronuncio")
        await asyncio.sleep(0.2)
        self.assertEqual(len(self.ultima()["grupos"]), len(p.TEXTOS))


if __name__ == "__main__":
    unittest.main()
