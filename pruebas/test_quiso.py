"""Pruebas de entender lo que quiso decir: los nombres por cómo suenan, varias canciones en un pedido y lo que le llega a Claude.
El oído, la gente y Claude son de mentira."""

import json
import unittest
from unittest import mock

import pruebas.test_asistente as base  # deja todos los datos en una carpeta aparte
import canciones
import catalogo
import cerebro
import herramientas as h
import mensajes
import quiso
from comun import Rechazada, escribir_json

GENTE = ["Mafe Consuegra", "Mafe Ruiz", "Maicol", "Maicol Gym", "Keyla Cancha", "Kevin Gym", "Pipe Altamar", "Dra. Paola Visbal"]


class Oreja:
    """Un oído que ya oyó: `suena` dice cuánto peor suena cada nombre y qué siguió después."""
    nombre = "Lena"

    def __init__(self, *versiones, suena=()):
        self.oidas, self.suena = list(versiones), dict(suena)

    def oyo(self, orden):
        return True

    def versiones(self, orden):
        return self.oidas

    def en_su_sitio(self, orden, comienzos, nombres, **como):
        return sorted(((self.suena[n][0], v, self.suena[n][1]) for n, v in nombres if n in self.suena), key=lambda x: -x[0])


class ConOreja(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for donde, que, falso in ((quiso, "OIDO", None), (canciones, "OIDO", None), (quiso, "_listas", {}), (quiso, "_ultimas", []), (quiso, "_vistos", 1e12),
                                  (mensajes, "LISTA", base.FALSOS / "quiso.json"), (mensajes, "_agenda", lambda: {}), (mensajes, "recientes", {}),
                                  (h, "_apps", {a: a for a in ("Slicer", "Steam", "HandBrake", "Excel")})):
            p = mock.patch.object(donde, que, falso)
            p.start()
            self.addCleanup(p.stop)
        escribir_json(mensajes.LISTA, {"fecha": "2026-12-28", "contactos": GENTE, "grupos": ["Rotación de cirugía"]})

    def oye(self, *versiones, **suena):
        quiso.OIDO = canciones.OIDO = Oreja(*versiones, suena=suena.get("suena", {}))
        return versiones[0].removeprefix("Lena, ")

    def busca(self, *versiones, **suena):
        return quiso.buscar(self.oye(*versiones, **suena))


class Nombres(ConOreja):
    def test_la_persona_aunque_se_oiga_otra_cosa(self):
        p, = self.busca("Lena, escríbele a Mafe con suegra que ya voy.", suena={"Mafe": (-1, "con suegra que ya voy."), "Mafe Consuegra": (-4, "que ya voy."), "Mafe Ruiz": (-26, "que ya voy.")})
        self.assertEqual(p, ("contacto", ["Mafe Consuegra"], True))

    def test_si_hay_dos_no_escoge(self):
        p, = self.busca("Lena, escríbele a Mafe que ya voy.", suena={"Mafe": (-1, "que ya voy.")})
        self.assertFalse(p.seguro)
        self.assertEqual(set(p.nombres), {"Mafe Consuegra", "Mafe Ruiz"})
        mensajes.recientes["Mafe Ruiz"] = 5.0
        p, = self.busca("Lena, escríbele a Mafe que ya voy.", suena={"Mafe": (-1, "que ya voy.")})
        self.assertEqual(p.nombres[0], "Mafe Ruiz")  # a quien le escribió hace poco, primero

    def test_cual_de_los_que_se_llaman_igual(self):
        p, = self.busca("Lena, dile a Michael, el del gym, que ya voy.", suena={"Maicol": (-8, ", el del gym, que ya voy.")})
        self.assertEqual(p, ("contacto", ["Maicol Gym"], True))
        p, = self.busca("Lena, dile a Michael que voy para el gym.", suena={"Maicol": (-3, "que voy para el gym.")})
        self.assertEqual(p.nombres, ["Maicol"])  # el gimnasio era el mensaje

    def test_no_se_inventa_a_quien_no_esta(self):
        self.assertEqual(self.busca("Lena, escríbele a Rosalía que ya voy.", suena={"Paola": (-20, "que ya voy.")}), [])
        for p in self.busca("Lena, dile a Kevin Escorcia que hola.", suena={"Kevin": (-1, "Escorcia que hola."), "Kevin Gym": (-40, "que hola.")}):
            self.assertFalse(p.seguro)

    def test_lo_que_ya_se_entiende_no_se_mide(self):
        with mock.patch.object(Oreja, "en_su_sitio", side_effect=AssertionError):
            self.assertEqual(self.busca("Lena, dile a Pipe Altamar que hola."), [("contacto", ["Pipe Altamar"], True)])

    def test_apps_y_verbo_pegado(self):
        self.assertEqual(self.busca("Lena, abrestín.", suena={"Steam": (-3, ".")}), [("app", ["Steam"], True)])
        self.assertTrue(quiso.abre_algo("abres la hice"))
        self.assertFalse(quiso.abre_algo("quiero que abras la ventana del cuarto"))

    def test_archivos(self):
        quiso._listas["archivo"] = None, quiso.Lista(quiso.agrupar([("Bronquiolitis taller", "Bronquiolitis taller.pptx")]))
        self.assertEqual(self.busca("Lena, ábreme el archivo bronco litis taller.", suena={"Bronquiolitis taller": (-5, ".")}), [("archivo", ["Bronquiolitis taller.pptx"], True)])
        self.assertEqual([p.que for p in self.busca("Lena, mándale este archivo a Pipe Altamar.")], ["contacto"])

    def test_lo_escrito_no_trae_pistas(self):
        self.assertEqual(quiso.buscar("escríbele a Mafe"), [])
        quiso.OIDO = Oreja()
        self.assertEqual(quiso.buscar("escríbele a Mafe"), [])

    def test_reconocido_por_la_voz_no_pide_permiso_y_el_dudoso_si(self):
        a = {"contacto": "Mafe Consuegra", "texto": "ya voy", "archivos": []}
        dicho = ["escríbele a Mafe con suegra que ya voy"]
        self.assertTrue(h.evaluar("enviar_whatsapp", a, False, dicho))
        quiso._ultimas[:] = [(quiso.time.monotonic(), quiso.Pista("contacto", ["Mafe Consuegra"], True))]
        self.assertIsNone(h.evaluar("enviar_whatsapp", a, False, dicho))
        self.assertTrue(h.evaluar("enviar_whatsapp", a | {"contacto": "Mafe Ruiz"}, False, dicho))
        quiso._ultimas[:] = [(quiso.time.monotonic(), quiso.Pista("contacto", ["Mafe Consuegra", "Mafe Ruiz"], False))]
        self.assertTrue(h.evaluar("enviar_whatsapp", a, False, dicho))
        self.assertIsNone(h.evaluar("enviar_whatsapp", a, False, [*dicho, "sí"]))  # «¿a Mafe Consuegra?»


class VariasCanciones(ConOreja):
    def test_donde_termina_cada_una(self):
        for texto, van in (("pon Pride de Kendrick Lamar y después Creep de Radiohead", ["Pride de Kendrick Lamar", "Creep de Radiohead"]),
                           ("Pon Provenza, luego Hawái y después Tití me preguntó", ["Provenza", "Hawái", "Tití me preguntó"]),
                           ("ponpride de Kendrick Lamar y después Creep de Radiohead", ["pride de Kendrick Lamar", "Creep de Radiohead"]),
                           ("pon música y después pausa", []), ("pon HUMBLE y después abre Discord", []), ("pon algo de Feid y luego sube el volumen", []),
                           ("pon Antes y Después de Kany García", []), ("dile a Juan que ponga eso y después me avise", []), ("pon Creep de Radiohead", [])):
            self.assertEqual(canciones.partes(texto), van, texto)

    def test_por_el_titulo_y_no_por_la_que_se_parezca(self):
        suyas = [canciones.Cancion(t, "System of A Down", t) for t in ("Psycho", "Chop Suey!", "Toxicity")]
        self.oye("Lena, ponchap sui de System of a Down.", suena={"Chop Suey": (-12, "de System of a Down."), "Psycho": (-14, "de System of a Down.")})
        self.assertEqual(canciones._pronunciada("ponchap sui de System of a Down", suyas), ("canción", [suyas[1]], True))

    async def pide(self, *halladas, texto="pon Pride de Kendrick Lamar y después Crip de Radiohead"):
        hechas, dichas = [], []

        async def accion(nombre, argumentos):
            hechas.append((nombre, argumentos.get("busqueda") or argumentos.get("cuales")))
            return "Listo.", False

        async def enviar(m):
            dichas.append(m.get("texto"))
        c = cerebro.Conversacion(enviar, "Lena", True)
        with mock.patch.object(c, "accion", accion), mock.patch.object(canciones, "varias", return_value=iter(halladas)):
            return await c._atajo(texto), hechas, dichas, c

    async def test_la_primera_suena_y_la_segunda_va_detras(self):
        pride, creep = canciones.Cancion("PRIDE.", "Kendrick Lamar", "p"), canciones.Cancion("Creep", "Radiohead", "c")
        hecho, hechas, dichas, _ = await self.pide((pride, []), (creep, []))
        self.assertTrue(hecho)
        self.assertEqual(hechas, [("poner_musica", "PRIDE. de Kendrick Lamar"), ("cola_de_musica", ["Creep de Radiohead"])])
        self.assertEqual(dichas, ["Después va Creep de Radiohead."])

    async def test_la_que_no_se_sabe_la_decide_claude(self):
        pride = canciones.Cancion("PRIDE.", "Kendrick Lamar", "p")
        hecho, hechas, _, c = await self.pide((pride, []), (None, ["Creep de Radiohead", "Ripcord de Radiohead"]))
        self.assertFalse(hecho)
        self.assertEqual(len(hechas), 1)  # la primera ya suena
        self.assertEqual(c.sospechas, ["la que falta: Creep de Radiohead o Ripcord de Radiohead"])
        self.assertIn("se puso PRIDE.", c.hecho[-1])

    def test_de_una_en_una_y_sin_inventar(self):
        self.oye("Lena, pon Creep de Radiohead y después Zzz de Nadie.")
        creep = canciones.Cancion("Creep", "Radiohead", "c")

        def buscar(q, la_que_sea=False):
            if "Creep" in q:
                return creep, True
            raise Rechazada("no")
        with mock.patch.object(canciones, "buscar", buscar), mock.patch.object(canciones, "conocidas", lambda: []), \
                mock.patch.object(catalogo, "nombre_de_artista", side_effect=Rechazada("no")), mock.patch.object(canciones, "_recientes", {}):
            texto = "pon Creep de Radiohead y después Zzz de Nadie"
            self.assertEqual(list(canciones.varias(texto, canciones.partes(texto))), [(creep, []), (None, [])])


class LoQueLlegaAClaude(ConOreja):
    preparar = base.ConClaude.preparar

    def mensaje(self):
        return json.dumps(self.falso.pedidos[0]["messages"], ensure_ascii=False)

    async def test_los_nombres_van_con_el_mensaje_y_con_una_visita_no(self):
        for suya, va in ((True, True), (False, False)):
            self.preparar(("estado_pc", {}))
            orden = self.oye("Lena, escríbele a Mafe con suegra que ya voy.", suena={"Mafe": (-1, "con suegra que ya voy."), "Mafe Consuegra": (-4, "que ya voy.")})
            await self.charla.responder(orden, suya=suya)
            await self.charla.cerrar()
            self.assertEqual("[Por cómo sonó: contacto «Mafe Consuegra»]" in self.mensaje(), va)

    async def test_abre_la_app_que_sono_sin_consultar(self):
        c, hechas = cerebro.Conversacion(mock.AsyncMock(), "Lena", True), []

        async def accion(nombre, argumentos):
            hechas.append((nombre, argumentos))
            return "Listo.", False
        with mock.patch.object(c, "accion", accion):
            self.assertTrue(await c._atajo(self.oye("Lena, abre jambraque.", suena={"HandBrake": (-6, ".")})))
            self.assertTrue(await c._atajo(self.oye("Lena, abrestín.", suena={"Steam": (-3, ".")})))
        self.assertEqual([a["nombre"] for _, a in hechas], ["HandBrake", "Steam"])

    async def test_ponte_por_encima_es_ella(self):
        c, hechas = cerebro.Conversacion(mock.AsyncMock(), "Lena", True), []
        with mock.patch.object(h, "ejecutar", side_effect=lambda n, a: hechas.append((n, a)) or "Listo."):
            await c.accion("controlar_ventana", {"accion": "traer_al_frente", "nombre": "lena"})
            await c.accion("controlar_ventana", {"accion": "minimizar", "nombre": "Lena"})
        self.assertEqual(hechas, [("arreglarse", {"accion": "aparecer"}), ("arreglarse", {"accion": "esconderse"})])


if __name__ == "__main__":
    unittest.main()
