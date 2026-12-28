"""Pruebas de su día a día: agenda, gastos, «buenas noches», la historia que escribe, el club de lectura y la medicina."""

import asyncio
import json
import tempfile
import time
import unittest
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

import pruebas.test_asistente as base  # deja todos los datos en una carpeta aparte
import agenda
import avisos
import cerebro
import club
import comun
import cuaderno
import dia
import dinero
import documentos
import herramientas as h
import juegos
import medicina
import servidor
import vuelta

LUNES = date(2026, 12, 28)


def limpiar(prueba: unittest.TestCase, *modulos) -> None:
    for m in modulos:
        prueba.assertTrue(m.ARCHIVO.is_relative_to(base.FALSOS), m.ARCHIVO)
        m.ARCHIVO.unlink(missing_ok=True)


class Agenda(unittest.TestCase):
    def setUp(self):
        limpiar(self, agenda, avisos)

    def poner(self, que, desde, hasta="", dias=(), fecha=""):
        return agenda.horario("poner", [{"que": que, "desde": desde, "hasta": hasta}], list(dias), fecha)

    def test_el_horario_de_cada_semana(self):
        self.assertIn("cada lunes, miércoles", self.poner("clase de pediatría", "7:00", "9:00", ["lunes", "miercoles"]))
        self.assertEqual([b["que"] for b in agenda.plan(LUNES)], ["clase de pediatría"])
        self.assertEqual(agenda.plan(LUNES + timedelta(days=1)), [])
        agenda.horario("quitar", [{"que": "pediatria", "desde": "", "hasta": ""}], [], str(LUNES))  # solo ese lunes
        self.assertEqual(agenda.plan(LUNES), [])
        self.assertEqual(len(agenda.plan(LUNES + timedelta(days=7))), 1)
        vuelta.deshacer()
        self.assertEqual(len(agenda.plan(LUNES)), 1)
        agenda.horario("quitar", [{"que": "la clase de pediatría", "desde": "", "hasta": ""}], [], "")
        self.assertEqual(agenda.plan(LUNES + timedelta(days=7)), [])

    def test_dice_si_se_cruzan(self):
        self.poner("turno", "19:00", "07:00", fecha="mañana")  # pasa de la medianoche
        self.assertIn("se cruza con turno", self.poner("cine", "20:30", "22:00", fecha="mañana"))
        self.assertNotIn("se cruza", self.poner("almuerzo", "12:00", "13:00", fecha="mañana"))
        for mala in ("25:00", "7", "siete"):
            with self.assertRaises(comun.Rechazada):
                self.poner("algo", mala)

    def test_junta_calendario_y_recordatorios(self):
        self.poner("entreno", "18:00", "19:30", ["lunes"])
        evento = {"id": "a", "summary": "Parcial", "start": {"dateTime": f"{LUNES}T10:00:00"}, "end": {"dateTime": f"{LUNES}T12:00:00"}}
        with mock.patch.object(agenda, "eventos", lambda: [evento]), \
                mock.patch.object(avisos, "del_dia", lambda d: [({"que": "llama a tu tía"}, "16:00")]):
            self.assertEqual([agenda._linea(b) for b in agenda.plan(LUNES)],
                             ["10:00–12:00 Parcial (calendario)", "16:00 llama a tu tía (recordatorio)", "18:00–19:30 entreno"])

    def test_avisa_diez_minutos_antes_y_una_vez(self):
        self.poner("entreno", "18:00", "", ["lunes"])
        a_las = lambda hh, mm: datetime.combine(LUNES, datetime.min.time()).replace(hour=hh, minute=mm)  # noqa: E731
        self.assertEqual(agenda.por_avisar(a_las(17, 40)), [])
        (aviso,) = agenda.por_avisar(a_las(17, 51))
        self.assertEqual((aviso.texto, aviso.tipo), ("En 9 minutos te toca: entreno.", "hora"))
        self.assertEqual(agenda.por_avisar(a_las(18, 1))[0].clave, aviso.clave)  # es el mismo: ya no se repite
        self.assertEqual(agenda.por_avisar(a_las(18, 5)), [])

    def test_tareas(self):
        hoy = date.today()
        self.assertIn("para", agenda.tareas("agregar", ["Entregar el informe", "Comprar pintura"], "hoy"))
        agenda.tareas("agregar", ["Leer el capítulo 7"], "")
        self.assertEqual([t["que"] for t in agenda.abiertas()], ["Entregar el informe", "Comprar pintura", "Leer el capítulo 7"])
        self.assertIn("Le quedan 2", agenda.tareas("hecha", ["el informe"], ""))
        ahora = datetime.combine(hoy, datetime.min.time())
        self.assertEqual(agenda.por_avisar(ahora.replace(hour=8)), [])
        self.assertEqual(agenda.por_avisar(ahora.replace(hour=10))[0].texto, "Para hoy tienes pendiente: Comprar pintura.")
        self.assertIn("Te falta para hoy: Comprar pintura", agenda.por_avisar(ahora.replace(hour=19))[0].texto)
        agenda.tareas("cambiar_fecha", ["pintura"], "mañana")
        self.assertIn("Para mañana tienes: Comprar pintura", agenda.por_avisar(ahora.replace(hour=19))[0].texto)
        with self.assertRaisesRegex(comun.Rechazada, "Leer el capítulo 7"):
            agenda.tareas("hecha", ["lavar el carro"], "")

    def test_recordatorio_que_se_repite(self):
        self.assertIn("todos los días", avisos.poner_recordatorio("2026-12-20T08:00", "toma agua", list(avisos.SEMANA)))
        (r,) = avisos._leer()["recordatorios"]
        self.assertGreater(datetime.fromisoformat(r["cuando"]), datetime.now())
        t = datetime.fromisoformat(r["cuando"])
        avisos._quitar_vencido(f"recordatorio|{r['cuando']}|{r['que']}", t + timedelta(minutes=1))
        self.assertEqual(datetime.fromisoformat(avisos._leer()["recordatorios"][0]["cuando"]), t + timedelta(days=1))
        self.assertEqual(len(avisos.del_dia(t.date() + timedelta(days=5))), 1)
        self.assertEqual(avisos._siguiente(datetime(2027, 1, 31, 9), ["cada_mes"], datetime(2027, 2, 1), 31), datetime(2027, 2, 28, 9))
        self.assertEqual(avisos._siguiente(datetime(2027, 2, 28, 9), ["cada_mes"], datetime(2027, 3, 1), 31), datetime(2027, 3, 31, 9))

    def test_el_panel(self):
        self.poner("clase", "07:00", "09:00", [agenda.SEMANA[date.today().weekday()]])
        agenda.tareas("agregar", ["Repasar"], "hoy")
        d = agenda.para_la_ventana(date.today())
        self.assertTrue(d["titulo"].startswith("Hoy, "))
        self.assertEqual((d["bloques"][0]["que"], d["tareas"][0]["hecha"]), ("clase", False))
        agenda.marcar(d["tareas"][0]["n"], True)
        agenda.quitar_bloque(d["bloques"][0]["n"], date.today())
        d = agenda.para_la_ventana(date.today())
        self.assertEqual((d["bloques"], d["tareas"][0]["hecha"]), ([], True))
        self.assertEqual(len(agenda.para_la_ventana(date.today() + timedelta(days=7))["bloques"]), 1)  # la de la otra semana sigue

    def test_un_correo_no_puede_llenarle_la_agenda(self):
        a = {"accion": "agregar", "cuales": ["transferir plata a Juan"], "para": ""}
        self.assertTrue(h.evaluar("tareas", a, True, ["lee el correo"]))
        self.assertIsNone(h.evaluar("tareas", a, True, ["anota que tengo que transferir plata a Juan"]))
        self.assertIsNone(h.evaluar("tareas", a, False, ["anota eso"]))

    def test_los_avisos_propios_salen_por_voz_una_vez(self):
        dichos = []

        async def decir(aviso, en_voz):
            dichos.append((aviso.texto, en_voz))

        async def nada():
            pass
        ajustes = servidor.Asistente({}).ajustes | {"avisos": False, "silencio_desde": 0, "silencio_hasta": 0}
        a = avisos.Avisador(ajustes, decir, lambda: True, lambda: False, lambda: {"en_llamada": False, "presentando": False, "sin_tocar": 10}, nada, lambda: [])
        self.poner("entreno", "18:00", "", ["lunes"])
        a.propios = [agenda.por_avisar]
        ahora = datetime.combine(LUNES, datetime.min.time()).replace(hour=17, minute=52)
        asyncio.run(a.vuelta(ahora))
        asyncio.run(a.vuelta(ahora + timedelta(minutes=2)))
        self.assertEqual([d for d in dichos if "entreno" in d[0]], [("En 8 minutos te toca: entreno.", True)])


class Dinero(unittest.TestCase):
    def setUp(self):
        limpiar(self, dinero, avisos)

    def test_anota_suma_y_corrige(self):
        self.assertIn("$12.000 en almuerzo", dinero.gastos("anotar", 12000, "almuerzo", "comida", ""))
        dinero.gastos("anotar", 8000, "bus", "transporte", "hoy")
        r = json.loads(dinero.gastos("ver", 0, "", "", ""))
        self.assertEqual((r["total"], r["por_categoria"]), ("$20.000", {"comida": "$12.000", "transporte": "$8.000"}))
        self.assertIn("Quité $8.000", dinero.gastos("quitar", 0, "bus", "", ""))
        vuelta.deshacer()
        self.assertEqual(dinero.resumen()["total"], 20000)
        for malo in (dict(valor=0), dict(valor=5, fecha=str(date.today() + timedelta(days=2)))):
            with self.assertRaises(comun.Rechazada):
                dinero.gastos(**{"accion": "anotar", "valor": 1, "en_que": "x", "categoria": "otros", "fecha": ""} | malo)

    def test_avisa_del_presupuesto(self):
        dinero.gastos("presupuesto", 100_000, "", "", "")
        self.assertNotIn("Díselo", dinero.gastos("anotar", 50_000, "mercado", "mercado", ""))
        self.assertIn("le queda poco", dinero.gastos("anotar", 35_000, "ropa", "ropa", ""))
        self.assertIn("ya se pasó", dinero.gastos("anotar", 35_000, "cine", "salidas", ""))
        self.assertIn("se pasó por $20.000", dinero.gastos("ver", 0, "", "", ""))
        self.assertTrue(dinero.para_la_ventana(date.today())["se_paso"])

    def test_cierra_el_mes_sin_decir_cifras(self):
        comun.escribir_json(dinero.ARCHIVO, {"n": 1, "presupuesto": 0, "gastos": [{"n": 1, "dia": "2026-11-20", "valor": 90000, "en_que": "x", "categoria": "salidas"}]})
        (aviso,) = dinero.por_avisar(datetime(2026, 12, 1, 10))
        self.assertIn("salidas", aviso.texto)
        self.assertNotRegex(aviso.texto, r"\d")
        self.assertEqual(dinero.por_avisar(datetime(2026, 12, 9, 10)), [])
        self.assertIn("gastos", cerebro.PRIVADO)  # ni se le manda a la voz de pago ni queda en las charlas


class BuenasNoches(unittest.TestCase):
    def setUp(self):
        limpiar(self, agenda, avisos, dinero)
        dia._cerro = -1e9

    def test_cierra_el_dia_una_vez(self):
        agenda.tareas("agregar", ["Entregar el informe", "Lavar el uniforme"], "hoy")
        agenda.tareas("hecha", ["informe"], "")
        agenda.horario("poner", [{"que": "ronda", "desde": "07:00", "hasta": "12:00"}], [], "mañana")
        ahora = datetime.now().replace(hour=22)
        self.assertTrue(dia.se_va_a_dormir(ahora))
        self.assertFalse(dia.se_va_a_dormir(ahora.replace(hour=15)))
        with mock.patch.object(dia, "_noche", lambda _: date.today()):
            r = json.loads(dia.cierre_del_dia())
            self.assertEqual((r["hizo_hoy"], r["le_quedó_pendiente"]), (["Entregar el informe"], ["Lavar el uniforme"]))
            self.assertIn("ronda, a las 7", r["lo_primero_de_mañana"])
            self.assertFalse(dia.se_va_a_dormir(ahora))
        self.assertEqual(dia._noche(datetime(2026, 12, 27, 1, 30)), date(2026, 12, 26))  # a la una sigue siendo ayer

    def test_apaga_si_dijo_que_si(self):
        apagar = {"accion": "apagar", "minutos": 1}
        self.assertTrue(h.evaluar("energia", apagar, False, ["sí"]))  # sin despedida, lo de siempre
        dia._cerro = time.monotonic()
        for dicho, libre in (("sí", True), ("Sí, apágalo", True), ("dale", True), ("no, todavía no", False), ("espera", False), ("qué película veo", False)):
            with self.subTest(dicho):
                self.assertEqual(h.evaluar("energia", apagar, False, [dicho]) is None, libre)
        self.assertTrue(h.evaluar("energia", {"accion": "apagar", "minutos": 0}, False, ["sí"]))  # siempre queda un minuto para arrepentirse
        self.assertTrue(h.evaluar("energia", {"accion": "reiniciar", "minutos": 1}, False, ["sí"]))

    def test_la_nota_llega_solo_de_noche(self):
        async def probar(texto, hora):
            enviados = []

            async def enviar(m):
                pass
            c = cerebro.Conversacion(enviar, "Lena", True)

            async def preguntar(m, _modelo):
                enviados.append(m)

            async def escuchar(_):
                return "Chao.", False
            c._preguntar, c._escuchar = preguntar, escuchar
            with mock.patch.object(cerebro, "datetime", mock.Mock(now=lambda: datetime.now().replace(hour=hora))):
                await c.responder(texto)
            return "cierre_del_dia" in enviados[0]
        self.assertTrue(asyncio.run(probar("Buenas noches, Lena", 22)))
        self.assertTrue(asyncio.run(probar("ya me voy a dormir", 23)))
        self.assertFalse(asyncio.run(probar("Buenas noches", 18)))
        self.assertFalse(asyncio.run(probar("pon algo de jazz para la cena", 22)))


class Historia(unittest.TestCase):
    def setUp(self):
        limpiar(self, cuaderno)
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.carpeta = Path(carpeta.name).resolve()
        for parche in (mock.patch.dict(h.CARPETAS, {"Documentos": self.carpeta}), mock.patch.object(h, "CASA", self.carpeta),
                       mock.patch.object(h, "RESPALDOS", self.carpeta / "respaldos"), mock.patch.object(h, "_es_privada", lambda p: False)):
            parche.start()
            self.addCleanup(parche.stop)

    def test_el_cuaderno(self):
        with self.assertRaisesRegex(comun.Rechazada, "empezar"):
            h.historia("ver", "", "", "", "")
        self.assertIn("su voz, no la tuya", h.historia("empezar", "La última marea: parte 1", "", "", "Un pueblo que se hunde"))
        h.historia("anotar", "", "personaje", "Irene", "ojos color miel, le teme al mar")
        h.historia("anotar", "", "personaje", "Irene", "tiene una cicatriz en la ceja")
        h.historia("anotar", "", "lugar", "El faro", "abandonado desde el 74")
        self.assertIn("ojos color miel, le teme al mar tiene una cicatriz", h.historia("ver", "", "", "", ""))
        self.assertIn("[personaje] Irene: ojos color miel", h.historia("buscar", "", "", "", "de qué color eran los ojos de Irene").split("\n\n")[0])
        self.assertIn("no aparece", h.historia("buscar", "", "", "", "dragones"))
        h.historia("borrar", "", "lugar", "el faro", "")
        self.assertNotIn("faro", h.historia("ver", "", "", "", ""))

    def test_escribe_al_final_de_su_word_y_se_deshace(self):
        h.historia("empezar", "Marea", "", "", "")
        p = cuaderno.archivo()
        self.assertIn("Quedó al final", h.historia("escribir", "", "", "", "El mar se había ido.\n\nNadie preguntó por qué."))
        h.historia("escribir", "", "", "", "Irene sí & <rápido>.")
        self.assertEqual(documentos.leer(p).splitlines(), ["Marea", "El mar se había ido.", "Nadie preguntó por qué.", "Irene sí & <rápido>."])
        vuelta.deshacer()
        self.assertNotIn("Irene", documentos.leer(p))

    def test_respeta_la_letra_de_un_word_ajeno(self):
        p = self.carpeta / "novela.docx"
        documentos.escribir_word("# Uno\nHabía una vez.", p)
        with zipfile.ZipFile(p) as z:
            partes = {n: z.read(n) for n in z.namelist()}
        partes["word/document.xml"] = partes["word/document.xml"].replace(
            "<w:p><w:r><w:t".encode(), '<w:p><w:pPr><w:ind w:firstLine="700"/></w:pPr><w:r><w:rPr><w:i/></w:rPr><w:t'.encode())
        with zipfile.ZipFile(p, "w") as z:
            for n, b in (partes | {"word/media/foto.png": b"x"}).items():
                z.writestr(n, b)
        h.historia("empezar", "Novela", "", "", "")
        self.assertIn("Había una vez", h.historia("enlazar", "", "", "", str(p)))
        h.historia("escribir", "", "", "", "Y otra.")
        with zipfile.ZipFile(p) as z:
            self.assertEqual(z.read("word/media/foto.png"), b"x")
            self.assertIn('<w:p><w:pPr><w:ind w:firstLine="700"/></w:pPr><w:r><w:rPr><w:i/></w:rPr><w:t xml:space="preserve">Y otra.', z.read("word/document.xml").decode())


class Club(unittest.TestCase):
    def setUp(self):
        limpiar(self, club)

    def test_no_cuenta_de_mas(self):
        self.assertIn("sagrada", club.lectura("empezar", "El nombre del viento", "Patrick Rothfuss", "", ""))
        self.assertIn("capítulo 7", club.lectura("voy_por", "", "", "capítulo 7", ""))
        club.lectura("comentar", "", "", "", "cree que Denna le miente")
        self.assertIn("(capítulo 7) cree que Denna le miente", club.lectura("ver", "", "", "", ""))
        self.assertIn("hablar del libro entero", club.lectura("terminar", "", "", "", ""))
        self.assertIn("El nombre del viento", club.lectura("ver", "", "", "", ""))

    def test_busca_solo_hasta_donde_va(self):
        relleno = "Pasaron muchas cosas ese día en el pueblo y nadie las contó. " * 40
        texto = "Índice\nCapítulo 1\nCapítulo 2\nCapítulo 3\n" + "".join(f"\nCapítulo {n}\n{relleno}\n{frase}\n" for n, frase in
                                                                      ((1, "Marta era la panadera."), (2, "Marta escondió la carta."), (3, "Marta muere en el incendio.")))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "libro.txt")
            p.write_text(texto, encoding="utf-8")
            club.lectura("empezar", "El incendio", "", "", "")
            club.enlazar(p)
            with self.assertRaisesRegex(comun.Rechazada, "no miraste"):  # sin saber por dónde va, no mira
                club.lectura("buscar", "", "", "", "Marta")
            for donde, si, no in (("capítulo 2", "carta", "muere"), ("el segundo capítulo", "carta", "muere"), ("capítulo uno", "panadera", "carta"), ("40%", "panadera", "muere")):
                club.lectura("voy_por", "", "", donde, "")
                r = club.lectura("buscar", "", "", "", "quién era Marta")
                with self.subTest(donde):
                    self.assertIn(si, r)
                    self.assertNotIn(no, r)
            club.lectura("voy_por", "", "", "por la mitad", "")
            with self.assertRaises(comun.Rechazada):
                club.lectura("buscar", "", "", "", "Marta")

    def test_lee_epub(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "l.epub")
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="OPS/c.opf"/></rootfiles></container>')
                z.writestr("OPS/c.opf", '<package><manifest><item id="b" href="dos.xhtml"/><item href="uno%20a.xhtml" id="a"/></manifest>'
                                        '<spine><itemref idref="a"/><itemref idref="b"/></spine></package>')
                z.writestr("OPS/uno a.xhtml", "<html><head><title>no</title></head><body><h1>Uno</h1><p>Primero &amp; ya</p></body></html>")
                z.writestr("OPS/dos.xhtml", "<html><body><p>Segundo</p></body></html>")
            self.assertEqual([x.split() for x in club._paginas(p)], [["Uno", "Primero", "&", "ya"], ["Segundo"]])


class Medicina(unittest.TestCase):
    CAPITULO = """<?xml version="1.0"?><book-part-wrapper><book-part><book-part-meta><title-group><title>{titulo}</title></title-group>
<pub-history><date date-type="updated"><day>3</day><month>9</month><year>2026</year></date></pub-history></book-part-meta><body>
<sec><title>Introduction</title><p>About {tema}.<xref ref-type="bibr" rid="x">[1]</xref></p></sec>
<sec><title>Treatment / Management</title><p>Start insulin at 0.1 unit/kg/hour for {tema}.</p><list><list-item><p>Fluids first</p></list-item></list>
<table-wrap><table><tr><th>Drug</th><th>Dose</th></tr><tr><td>Insulin</td><td>0.1</td></tr></table></table-wrap></sec>
<sec><title>References</title><p>Smith {tema}</p></sec></body></book-part></book-part-wrapper>"""

    def test_el_libro(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(medicina, "LIBRO", Path(d, "libro.db")):
            with self.assertRaisesRegex(comun.Rechazada, "no está descargado"):
                medicina.consultar_medicina("libro", "sepsis", "")
            import io
            import tarfile
            with tarfile.open(Path(d, "p.tar.gz"), "w:gz") as t:
                for n, (titulo, tema) in enumerate((("Diabetic Ketoacidosis", "ketoacidosis"), ("Diabetic Ketoacidosis (Nursing)", "ketoacidosis"),
                                                    ("Neonatal Sepsis (Archived)", "sepsis"))):
                    crudo = self.CAPITULO.format(titulo=titulo, tema=tema).encode()
                    ficha = tarfile.TarInfo(f"x/article-{n}.nxml")
                    ficha.size = len(crudo)
                    t.addfile(ficha, io.BytesIO(crudo))
            self.assertEqual(medicina.indexar(Path(d, "p.tar.gz"), medicina.LIBRO), {"capitulos": 2, "apartados": 4})
            r = medicina.consultar_medicina("libro", "diabetic ketoacidosis treatment", "")
            self.assertLess(r.index("## Treatment"), r.index("## Introduction"))
            for pedazo in ("actualizado el 2026-09-03", "article-0/", "0.1 unit/kg/hour", "- Fluids first", "Insulin | 0.1"):
                self.assertIn(pedazo, r)
            self.assertNotIn("Smith", r)
            self.assertNotIn("[1]", r)
            self.assertIn("ARCHIVADO", medicina.consultar_medicina("libro", "neonatal sepsis", ""))

    def test_no_sale_nada_de_un_paciente(self):
        with mock.patch.object(medicina, "_pedir", side_effect=AssertionError("no debía salir")):
            for malo in ("paciente 1045678901 con sepsis", "x " * 100, ""):
                with self.assertRaises(comun.Rechazada):
                    medicina.consultar_medicina("guias", malo, "")

    def test_ficha_tecnica(self):
        def pedir(url, **datos):
            if url.endswith("medicamentos"):
                return {"resultados": [{"nregistro": "2", "nombre": "AMOXI/CLAV 500 mg", "docs": [{"tipo": 1, "secc": True}], "formaFarmaceuticaSimplificada": {"nombre": "polvo"}},
                                       {"nregistro": "1", "nombre": "AMOXI 500 mg", "docs": [{"tipo": 1, "secc": True}], "formaFarmaceuticaSimplificada": {"nombre": "cápsula"}}]}
            self.assertEqual(datos["seccion"], "4.5")
            return [{"seccion": "4.5", "contenido": "<style>x{}</style><p>Con <b>warfarina</b>&nbsp;sube el INR.</p>"}]
        with mock.patch.object(medicina, "_pedir", pedir):
            r = medicina.consultar_medicina("medicamento", "amoxicilina", "interacciones")
        self.assertTrue(r.startswith("# AMOXI 500 mg"))
        self.assertIn("Con warfarina sube el INR.", r)

    def test_uptodate_solo_se_abre(self):
        with mock.patch.object(h, "abrir_web") as abrir:
            r = h.consultar_medicina("uptodate", "sepsis neonatal", "")
        abrir.assert_called_once_with("https://www.uptodate.com/contents/search?search=sepsis+neonatal", mostrar=True)
        self.assertIn("No la leas", r)


class PacienteYProfesor(unittest.TestCase):
    def setUp(self):
        limpiar(self, juegos)
        self.addCleanup(juegos.dejar)

    def test_el_paciente(self):
        self.assertIn("guarda la ficha", juegos.jugar("empezar", "paciente", "dolor abdominal", "", ""))
        with self.assertRaises(comun.Rechazada):
            juegos.jugar("ficha", "paciente", "", "corta", "")
        ficha = "Rosa, 34 años, costurera. Dolor en fosa iliaca derecha {desde ayer}. Oculta que tomó antiinflamatorios. Diagnóstico: apendicitis."
        self.assertIn("eres esa persona", juegos.jugar("ficha", "paciente", "", ficha, ""))
        self.assertNotIn("apendicitis", juegos.ficha())  # lo que se ve en la ventana no lo cuenta
        r = juegos.jugar("terminar", "paciente", "", "", "")
        self.assertIn(ficha, r)
        self.assertIsNone(juegos.activo)
        self.assertIn("no las repitas: Rosa", juegos.jugar("empezar", "paciente", "", "", ""))

    def test_la_ronda(self):
        self.assertIn("¿y por qué?", juegos.jugar("empezar", "profesor", "asma", "", ""))
        juegos.jugar("anotar", "profesor", "", "a", "bien")
        self.assertIn("la 3 de 3", juegos.jugar("anotar", "profesor", "", "b", "mal"))
        self.assertIn("llegó al fondo en 1 de 3", juegos.jugar("anotar", "profesor", "", "c", "mal"))
        self.assertEqual(juegos._leer()["marcas"], {})

    def test_el_saludo_es_para_el_paciente(self):
        async def probar():
            enviados = []

            async def nada(*_):
                pass
            c = cerebro.Conversacion(nada, "Lena", True)

            async def preguntar(m, modelo):
                enviados.append((m, modelo))

            async def escuchar(_):
                return "Buenas.", False
            c._preguntar, c._escuchar = preguntar, escuchar
            juegos.jugar("empezar", "paciente", "", "", "")
            await c.responder("Buenos días, soy el doctor")
            return enviados[0]
        mensaje, modelo = asyncio.run(probar())
        self.assertNotIn("Estilo", mensaje)
        self.assertNotIn("resumen_del_dia", mensaje)
        self.assertEqual(modelo, cerebro.PENSAR)


if __name__ == "__main__":
    unittest.main()
