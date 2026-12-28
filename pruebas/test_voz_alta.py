"""Pruebas del modo lectura: abrir el libro, seguirlo, y guardar solo lo que se entendió bien."""

import asyncio
import threading
import unittest
import wave
import zipfile
from pathlib import Path
from unittest import mock

import numpy as np

import pruebas.test_asistente as base  # deja todos los datos en una carpeta aparte
import atajos
import club
import cuaderno
import entrenar
import escucha
import herramientas as h
import iniciativa
import oido
import quien
import servidor
import voz_alta as v

UNO = ["La lluvia llegó temprano aquella mañana, y con ella el rumor de que el puente viejo no aguantaría otra noche.",
       "—¿Tú crees que se caiga? —preguntó Inés, sin soltar la taza.",
       "Tomás miró el río un buen rato. Venía crecido, color de barro, arrastrando ramas y hasta una silla.",
       "—Si no se cae hoy, se cae mañana —dijo al fin—. Pero nadie nos va a creer."]
DOS = ["En el pueblo decían que el alcalde había firmado los papeles sin leerlos, y que por eso el arreglo nunca llegó."]
AUDIO = np.full(oido.MUESTRAS * 2, 0.1, np.float32)


def epub(p: Path, capitulos, titulo: str = "El puente viejo") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    ids = range(len(capitulos))
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("META-INF/container.xml", '<rootfile full-path="o.opf"/>')
        z.writestr("o.opf", f"<dc:title>{titulo}</dc:title><dc:creator>Ana Prueba</dc:creator>" + "".join(f'<item id="c{i}" href="c{i}.html"/>' for i in ids)
                   + "".join(f'<itemref idref="c{i}"/>' for i in ids))
        for i, (nombre, parrafos) in enumerate(capitulos):
            z.writestr(f"c{i}.html", f"<h1>{nombre}</h1>" + "".join(f"<p>{x}</p>" for x in parrafos))
    return p


class Limpio(unittest.TestCase):
    def setUp(self):
        self.assertTrue(v.CARPETA.is_relative_to(base.FALSOS), v.CARPETA)
        v.borrar()
        for p in (v.CARPETA / "libros.json", club.ARCHIVO, cuaderno.ARCHIVO):
            p.unlink(missing_ok=True)
        self.libro = epub(base.FALSOS / "libros/puente.epub", [("Índice", ["Capítulo 1", "Capítulo 2"]), ("Capítulo 1", UNO * 3), ("Capítulo 2", DOS * 8)])


class ElLibro(Limpio):
    def test_epub_por_capitulos(self):
        libro = v.abrir(self.libro)
        self.assertEqual((libro.titulo, libro.autor), ("El puente viejo", "Ana Prueba"))
        self.assertEqual([c for c, _ in libro.capitulos], ["Capítulo 1", "Capítulo 2"])  # el índice no cuenta
        self.assertEqual(" ".join(libro.palabras[libro.capitulos[1][1]:][:6]), "Capítulo 2 En el pueblo decían")
        tramo = libro.tramo(libro.capitulos[0][1] + 5)
        self.assertEqual(" ".join(tramo[0]), UNO[0])  # desde el comienzo del párrafo

    def test_renglones_partidos(self):
        self.assertEqual(v.parrafos("La lluvia llegó tem-\nprano aquella mañana, y con ella el rumor\nde que el puente.\n12\nTomás miró el río."),
                         ["La lluvia llegó temprano aquella mañana, y con ella el rumor de que el puente.", "Tomás miró el río."])

    def test_sin_texto_y_parrafo_eterno(self):
        vacio = base.FALSOS / "libros/vacio.txt"
        vacio.write_text("Hola.", encoding="utf-8")
        with self.assertRaises(h.Rechazada):
            v.abrir(vacio)
        libro = v.Libro(vacio, "x", ["palabra"] * 1000, [0])
        self.assertEqual(sum(map(len, libro.tramo(0))), v.TRAMO)

    def test_cuales_puede_leer(self):
        carpeta = base.FALSOS / "bajadas"
        epub(carpeta / "Otra_novela.epub", [("Uno", UNO)])
        cuento = base.FALSOS / "libros/cuento.txt"
        cuento.write_text(" ".join(UNO), encoding="utf-8")
        cuaderno.historia("empezar", "Mi cuento", "", "", "", base.FALSOS / "libros")
        cuaderno.enlazar(cuento)
        with mock.patch.object(v.sistema, "carpetas", lambda: {"Descargas": carpeta, "Documentos": carpeta / "no", "Escritorio": carpeta / "no"}):
            self.assertEqual([(x["nombre"], x["nota"]) for x in v.libros()], [("Mi cuento", "Tu historia"), ("Otra novela", "Descargas")])
            lector = v.Lector(v.abrir(self.libro), 0)
            lector.va = len(lector.libro.palabras) // 2
            lector.anotar()
            self.assertEqual((v.libros()[0]["nombre"], v.libros()[0]["nota"]), ("El puente viejo", "Vas por el 49 %"))
        self.assertEqual(v.va_en(self.libro), lector.va)
        self.assertTrue(v.es_suya(cuento))
        self.assertFalse(v.es_suya(self.libro))


class Seguir(Limpio):
    def setUp(self):
        super().setUp()
        self.palabras = " ".join(UNO + DOS).split()

    def dice(self, oyo: str, va: int = 0) -> tuple[str, float]:
        a, b, parecido = v.ubicar(oyo, self.palabras, va)
        return " ".join(self.palabras[a:b]), parecido

    def test_como_habla_en_la_costa(self):
        dicho, parecido = self.dice("la lluvia llegó temprano aquella mañana y con ella el rumo de que el puente viejo no aguantaría otra noche")
        self.assertEqual(dicho, UNO[0])
        self.assertGreater(parecido, 0.95)
        dicho, parecido = self.dice("tú cree que se caiga preguntó iné sin soltá la tasa", 20)
        self.assertEqual(dicho.strip("— "), UNO[1].strip("— "))
        self.assertGreater(parecido, v.SEGURO)

    def test_se_salta_o_se_devuelve(self):
        self.assertEqual(self.dice("venía crecido color de barro", 20)[0], "Venía crecido, color de barro,")
        self.assertEqual(self.dice("de que el puente viejo no aguantaría", 30)[0], "de que el puente viejo no aguantaría")

    def test_lo_que_no_es_del_libro(self):
        for otra in ("voy a pedir una pizza porque tengo hambre", "mamá ya voy bajando espérame un momentico", ""):
            self.assertLess(self.dice(otra, 20)[1], v.SIRVE, otra)

    def test_solo_guarda_lo_que_entendio(self):
        lector = v.Lector(v.Libro(self.libro, "El puente viejo", self.palabras, [0]), 0)
        self.assertTrue(lector.oyo(AUDIO, UNO[0]))
        self.assertFalse(lector.oyo(AUDIO, "voy a pedir una pizza porque tengo hambre"))
        va = lector.va
        self.assertTrue(lector.oyo(AUDIO, "tú"))  # una palabra suelta espera a lo que siga
        self.assertEqual(lector.va, va)
        self.assertTrue(lector.oyo(AUDIO, "crees que se caiga preguntó Inés sin soltar la taza"))
        filas = v.guardadas()
        self.assertEqual([f["texto"].strip("— ") for f in filas], [UNO[0], UNO[1].strip("— ")])
        self.assertEqual([f["segundos"] for f in filas], [2.0, 4.0])
        with wave.open(str(v.CARPETA / filas[1]["audio"])) as w:
            self.assertEqual((w.getframerate(), w.getnframes()), (oido.MUESTRAS, 4 * oido.MUESTRAS))
        self.assertEqual(v.segundos(), {"es": 6.0, "en": 0.0})
        with (v.CARPETA / "indice.jsonl").open("a", encoding="utf-8") as f:
            f.write('{"audio": "a med')  # se fue la luz
        self.assertEqual(len(v.guardadas()), 2)
        lector.anotar()
        v.borrar()
        self.assertEqual((v.guardadas(), list(v.CARPETA.glob("*.wav"))), ([], []))
        self.assertEqual(v.va_en(self.libro), lector.va)  # por dónde iba no se borra

    def test_idioma(self):
        self.assertEqual(v.idioma("I don't know what you want from me and that is the truth".split()), "en")
        self.assertEqual(v.idioma(self.palabras), "es")


class ElOido(unittest.TestCase):
    def pedazo(self, segundos: float, callados: int, parecido=None, suena: bool = False):
        o = oido.Oido(None, lambda: False, None, dueno=mock.Mock(umbral=0.4, parecido=lambda _: parecido), suena=lambda: suena)
        o.seguir, oidos = (lambda a: oidos.append(len(a) / oido.MUESTRAS)), []
        resto = o._pedazo_leido([np.full(oido.BLOQUE, 0.1, np.float32)] * round(segundos * oido.MUESTRAS / oido.BLOQUE), callados)
        return [round(x, 1) for x in oidos], sum(map(len, resto)) / oido.MUESTRAS

    def test_corta_y_sigue(self):
        self.assertEqual(self.pedazo(5.12, oido.RESPIRO), ([5.1], 0))
        oidos, resto = self.pedazo(15.36, 0)  # leyó 15 segundos de corrido: nada se pierde
        self.assertAlmostEqual(oidos[0] + resto, 15.36, delta=0.06)
        self.assertGreater(resto, 0)

    def test_solo_su_voz(self):
        self.assertEqual(self.pedazo(5.12, oido.RESPIRO, parecido=0.05)[0], [])  # otra persona
        self.assertEqual(self.pedazo(5.12, oido.RESPIRO, suena=True)[0], [])     # ella misma
        self.assertEqual(self.pedazo(5.12, oido.RESPIRO, parecido=quien.ALTO + 0.2)[0], [5.1])


class LeerleUnLibro(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        Limpio.setUp(self)
        self.a = servidor.Asistente({"microfono": True})
        self.a.ciclo = asyncio.get_running_loop()
        self.a.oido.listo = lambda: True
        self.a.charla.conectada = True
        self.salio = []

        async def enviar(m):
            self.salio.append(m)
        self.a.enviar = enviar
        self.a.interrumpir = self.a.estado = mock.AsyncMock()
        parche = mock.patch.object(h, "ruta_permitida", Path)
        parche.start()
        self.addCleanup(parche.stop)

    def ultima(self) -> dict:
        return [m for m in self.salio if m["tipo"] == "leyendo"][-1]

    async def test_escoge_lee_y_comenta(self):
        await self.a.recibir({"tipo": "lectura", "orden": "empezar"})
        self.assertIn("libros", self.ultima())
        self.assertIsNone(self.a.lector)
        await self.a.recibir({"tipo": "lectura", "orden": "empezar", "libro": str(self.libro)})
        caps = self.ultima()["capitulos"]
        self.assertEqual([c["nombre"] for c in caps], ["Capítulo 1", "Capítulo 2"])
        await self.a.recibir({"tipo": "lectura", "orden": "empezar", "libro": str(self.libro), "desde": caps[0]["desde"]})
        self.assertEqual(self.ultima()["parrafos"][:2], ["Capítulo 1", UNO[0]])
        self.assertEqual(self.a.oido.seguir, self.a._al_seguir)
        self.assertFalse(self.a._libre())  # que un aviso no le hable encima
        for texto in ("capítulo uno", *UNO * 3):
            await self.a._leido(AUDIO, texto)
        self.assertGreater(self.ultima()["va"], caps[0]["desde"] + 150)
        await self.a._leido(AUDIO, "Lena, hasta aquí.")
        fin = self.ultima()
        self.assertTrue(fin["fin"])
        self.assertGreaterEqual(fin["leido"], 24)
        self.assertIsNone(self.a.lector)
        self.assertIsNone(self.a.oido.seguir)
        self.assertEqual(club.leyendo()["titulo"], "El puente viejo")
        self.assertRegex(club.leyendo()["donde"], r"^\d+ %$")
        tema = self.a.pedidos.get_nowait()
        self.assertIsInstance(tema, iniciativa.Tema)
        self.assertIn("arrastrando ramas", tema.nota)
        self.assertNotIn("alcalde", tema.nota)  # lo que no ha leído no va
        await self.a.recibir({"tipo": "lectura", "orden": "empezar", "libro": str(self.libro)})  # otro día sigue donde quedó
        self.assertGreater(self.ultima()["va"], caps[0]["desde"] + 150)
        await self.a.recibir({"tipo": "lectura", "orden": "dejar"})
        self.assertTrue(self.ultima()["cerrada"])
        self.assertTrue(self.a.pedidos.empty())

    async def test_salta_se_pierde_y_acaba(self):
        await self.a.leer_en_voz_alta("empezar", str(self.libro), 0)
        va = self.a.lector.va
        await self.a.leer_en_voz_alta("saltar")
        self.assertGreater(self.a.lector.va, va)
        for _ in range(2):
            await self.a._leido(AUDIO, "voy a pedir una pizza porque tengo hambre")
        self.assertTrue(self.ultima()["perdido"])
        self.a.lector.va = len(self.a.lector.libro.palabras) - len(DOS[0].split())
        self.a.tramo = (0, [self.a.lector.libro.palabras])
        await self.a._leido(AUDIO, DOS[0])  # el final del libro
        self.assertTrue(self.ultima()["fin"])

    async def test_no_puede(self):
        self.a.ajustes["microfono"] = False
        await self.a.leer_en_voz_alta("empezar")
        self.assertIn("micrófono", self.ultima()["error"])
        self.a.ajustes["microfono"] = True
        await self.a.leer_en_voz_alta("empezar", str(base.FALSOS / "no-hay.epub"))
        self.assertIn("No existe", self.ultima()["error"])
        await self.a.leer_en_voz_alta("saltar")
        await self.a.leer_en_voz_alta("dejar")

    async def test_borrar_se_lleva_todo(self):
        self.a.entrena = mock.Mock()
        (entrenar.TALLER / "trabajo").mkdir(parents=True)
        v.guardar(AUDIO, DIEZ, DIEZ, "es", 1.0, "x")
        await self.a.leer_en_voz_alta("borrar")
        self.a.entrena.cancelar.assert_called_once()
        self.assertFalse((entrenar.TALLER / "trabajo").exists() or v.guardadas())

    async def test_entrena_y_avisa(self):
        self.a.oido.cambiar, self.a.avisar = mock.Mock(), mock.AsyncMock()
        with mock.patch.object(entrenar.Entrenamiento, "hacer", return_value={"mejoro": True, "antes": 0.3, "despues": 0.12}), \
                mock.patch.object(self.a, "_libre", return_value=True), mock.patch.object(self.a, "_situacion", return_value={"en_llamada": True, "presentando": False, "sin_tocar": 9}):
            await self.a._entrenar()
        self.a.oido.cambiar.assert_called_once()
        aviso, en_voz = self.a.avisar.await_args.args
        self.assertIn("te entendía 70, y ahora 88", aviso.texto)
        self.assertFalse(en_voz)
        self.assertIsNone(self.a.entrena)

    async def test_por_voz(self):
        for dice in ("modo lectura", "te voy a leer un capítulo", "quiero leerte un libro", "sigamos leyéndote"):
            self.assertEqual(atajos.buscar(dice)[1]["accion"], "en_voz_alta", dice)
        self.assertIsNone(atajos.buscar("voy a leer un libro"))
        await asyncio.to_thread(h.ejecutar, *atajos.buscar("modo lectura"))
        await asyncio.sleep(0.2)
        self.assertIn("libros", self.ultima())


class OidoFalso:
    """Un oído que se equivoca en una de cada `cada` palabras."""

    def __init__(self, palabras=(), nombre="Lena", carpeta=None, hilos=4):
        self.cada = OidoFalso.cada[(carpeta or escucha.CARPETA).name]
        self._guia = {"es": [1, 2], "en": [1, 3]}

    def _pedazos(self, texto):
        return list(range(len(texto.split())))

    def rasgos(self, audio):
        return np.zeros((1, len(audio) // 160, 128), np.float32)

    def preparar(self, audio):
        return audio

    def leer_rapido(self, audio, idioma="es"):
        n = 10  # todas las frases de estas pruebas tienen diez palabras
        return " ".join("mal" if self.cada and i % self.cada == 0 else f"palabra{i}" for i in range(n - 1))


DIEZ = " ".join(f"palabra{i}" for i in range(10))


class Entrenar(Limpio):
    def setUp(self):
        super().setUp()
        self.assertTrue(entrenar.TALLER.is_relative_to(base.FALSOS) and escucha.SUYA.is_relative_to(base.FALSOS))
        entrenar.volver()
        (entrenar.TALLER / "ultimo.json").unlink(missing_ok=True)
        for n in range(40):
            v.guardar(np.zeros(16 * oido.MUESTRAS, np.float32), DIEZ.replace("9", f"9{n}"), DIEZ, "es", 1.0, "x")
        for objeto, nombre, valor in ((escucha, "Escucha", OidoFalso), (entrenar, "se_puede", lambda: True), (entrenar, "lo_de_siempre", lambda _: [(AUDIO, DIEZ, "es")])):
            parche = mock.patch.object(objeto, nombre, valor)
            parche.start()
            self.addCleanup(parche.stop)

    def entrena(self, cohere: int, nuevo: int, aprende: bool = True) -> dict:
        OidoFalso.cada = {"cohere": cohere, "cohere-suya": cohere, "nuevo": nuevo}

        def ajustar(_yo, trabajo, salida):
            with np.load(trabajo / "datos.npz") as d:
                self.assertEqual((len(d["partes"]), d["r0"].shape, d["g0"].tolist(), len(d["t0"])), (36, (1600, 128), [1, 2], 10))
            salida.mkdir(parents=True)
            for f in ("encoder_int8h.onnx", "decoder_int8.onnx", "tokenizer.json"):
                (salida / f).write_text("nuevo", encoding="utf-8")
            return aprende
        with mock.patch.object(entrenar.Entrenamiento, "_ajustar", ajustar):
            return entrenar.Entrenamiento(lambda _: None, None).hacer()

    def test_se_queda_con_el_mejor(self):
        self.assertEqual(escucha.cual(), escucha.CARPETA)
        r = self.entrena(cohere=2, nuevo=5)
        self.assertEqual((r["mejoro"], r["antes"], r["despues"]), (True, 0.6, 0.3))  # la última palabra nunca la oye
        self.assertEqual(escucha.cual(), escucha.SUYA)
        self.assertEqual(entrenar.ultimo()["leido"], 640)
        self.assertFalse((entrenar.TALLER / "trabajo").exists())
        entrenar.volver()
        self.assertEqual(escucha.cual(), escucha.CARPETA)

    def test_si_no_mejora_no_se_usa(self):
        self.assertFalse(self.entrena(cohere=5, nuevo=5)["mejoro"])
        self.assertFalse(self.entrena(cohere=5, nuevo=2)["mejoro"])
        self.assertFalse(self.entrena(cohere=2, nuevo=5, aprende=False)["mejoro"])
        with mock.patch.object(entrenar, "errar", side_effect=[0.5, 0.1, 0.1, 0.3]):  # a él le entiende más, pero olvidó lo demás
            self.assertFalse(self.entrena(cohere=2, nuevo=5)["mejoro"])
        self.assertEqual(escucha.cual(), escucha.CARPETA)

    def test_poco_o_sin_programa(self):
        v.borrar()
        with self.assertRaisesRegex(h.Rechazada, "10 minutos"):
            entrenar.Entrenamiento(lambda _: None, None).hacer()
        with mock.patch.object(entrenar, "se_puede", lambda: False), self.assertRaisesRegex(h.Rechazada, "descargar"):
            entrenar.Entrenamiento(lambda _: None, None).hacer()

    def test_la_prueba_no_se_mezcla(self):
        filas = [{"audio": str(n), "texto": f"frase {n % 60}", "idioma": "en" if n % 3 == 0 else "es"} for n in range(100)]
        partes = entrenar.repartir(filas)
        self.assertEqual(sorted(int(f["audio"]) for p in partes.values() for f in p), list(range(100)))
        self.assertTrue(all({f["idioma"] for f in p} == {"es", "en"} for p in partes.values()))
        textos = [{f["texto"] for f in p} for p in partes.values()]
        self.assertFalse(textos[0] & textos[1] or textos[0] & textos[2] or textos[1] & textos[2])  # lo que leyó dos veces, junto

    def test_cuenta_los_errores(self):
        self.assertEqual(entrenar.fallas("Los correos de hoy", "lo correo hoy"), (3, 4))
        self.assertEqual(entrenar.fallas("¿Qué más?", "que mas"), (0, 2))
        self.assertEqual(entrenar.fallas("hola", ""), (1, 1))

    def programa(self, lineas: str, cancelar: bool = False):
        guion = base.FALSOS / "ajuste_falso.py"
        guion.write_text(lineas, encoding="utf-8")
        dicho = []
        e = entrenar.Entrenamiento(dicho.append, None)
        real = entrenar.subprocess.Popen
        with mock.patch.object(entrenar.subprocess, "Popen", lambda orden, **k: real([entrenar.sys.executable, "-X", "utf8", str(guion)], **k)):
            if cancelar:
                threading.Timer(0.5, e.cancelar).start()
            return e._ajustar(Path("a"), Path("b")), dicho

    def test_cuenta_en_que_va(self):
        aprendio, dicho = self.programa("""print('ruido'); print('@{"que": "va", "parte": 0.5, "segundos": 600}'); print('@{"que": "convierte"}')""")
        self.assertEqual((aprendio, dicho), (True, ["Entrenando mi oído · 50%, faltan unos 10 min", "Guardando lo que aprendí"]))
        self.assertFalse(self.programa("""print('@{"que": "no_aprendio"}')""")[0])
        with self.assertRaisesRegex(h.Rechazada, "falló"), self.assertLogs(level="ERROR"):
            self.programa("raise SystemExit(3)")
        with self.assertRaisesRegex(h.Rechazada, "Paré"):
            self.programa("import time; time.sleep(30)", cancelar=True)
        e = entrenar.Entrenamiento(lambda _: None, None)  # lo para antes de que arranque
        e.cancelar()
        with mock.patch.object(entrenar.subprocess, "Popen") as abre, self.assertRaisesRegex(h.Rechazada, "Paré"):
            e._ajustar(Path("a"), Path("b"))
        abre.assert_not_called()


if __name__ == "__main__":
    unittest.main()
