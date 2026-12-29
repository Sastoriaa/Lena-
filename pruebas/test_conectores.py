"""Pruebas de los programas conectados: uno que trae conexión y uno de órdenes, los dos de mentira. Nada sale del PC."""

import json
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import psutil

import pruebas.test_asistente as base  # deja todos los datos en una carpeta aparte
import apuntes
import atajos
import cerebro
import charlas
import conectores
import herramientas as h
import sentido
from comun import Imagen, Rechazada, escribir_json


class Solos(unittest.TestCase):
    def test_lo_que_se_hace_solo(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            base_ = {"nombre": "Prueba", "tipo": "ordenes", "comando": ["{python}"], "acciones": {"a": {"orden": []}, "b": {"orden": []}}}
            for clave, mas in {"copia": {"libres": ["*"], "cada": {"horas": 24, "accion": "a"}, "al_abrir": "b"}, "pide": {"cada": {"horas": 24, "accion": "a"}}}.items():
                (t / f"{clave}.json").write_text(json.dumps(base_ | mas), encoding="utf-8")
            hechas = []
            with mock.patch.object(conectores, "CARPETA", t), mock.patch.object(conectores, "HORARIOS", t / "h.json"), mock.patch.object(conectores, "_abrio", set()), \
                    mock.patch.object(conectores, "_con_ordenes", lambda c, d, accion, v: hechas.append((c, accion))), self.assertLogs(level="INFO"):
                conectores.a_su_hora(1000)
                self.assertEqual(hechas, [("copia", "b"), ("copia", "a")])  # la que pide permiso no se hace sola
                conectores.a_su_hora(1000 + 23 * 3600)
                self.assertEqual(len(hechas), 2)
                conectores.a_su_hora(1000 + 25 * 3600)
                self.assertEqual(hechas[2:], [("copia", "a")])

    def test_lo_pesado_espera_a_que_no_use_el_pc(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "indice.json").write_text(json.dumps({"nombre": "I", "tipo": "ordenes", "comando": ["x"], "libres": ["*"], "acciones": {"a": {"orden": []}},
                                                       "cada": {"horas": 3, "accion": "a", "quieto": 5}}), encoding="utf-8")
            hechas = []
            with mock.patch.object(conectores, "CARPETA", t), mock.patch.object(conectores, "HORARIOS", t / "h.json"), mock.patch.object(conectores, "_con_ordenes", lambda *a: hechas.append(a[2])):
                for ahora, quieto, van in ((1000, 20, 0), (1300, 301, 1), (1600, 600, 1), (1300 + 3 * 3600, 299, 1), (1400 + 3 * 3600, 301, 2)):
                    conectores.a_su_hora(ahora, quieto)
                    self.assertEqual(len(hechas), van, (ahora, quieto))

    def test_los_recados_se_cuentan_una_vez_y_solo_de_los_conectados(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "libro.json").write_text(json.dumps({"nombre": "Libro", "tipo": "ordenes", "comando": ["x"], "acciones": {}}), encoding="utf-8")
            with mock.patch.object(conectores, "CARPETA", t), mock.patch.object(conectores, "RECADOS", t / "r"):
                self.assertEqual(conectores.recados(), [])
                escribir_json(t / "r/libro.json", {"texto": "Ya está.", "contexto": "terminó"})
                escribir_json(t / "r/otro.json", {"texto": "Hola"})
                self.assertEqual(conectores.recados(), [{"texto": "Ya está.", "contexto": "terminó", "archivo": "", "privado": True}])
                self.assertEqual(conectores.recados(), [])


class PorSignificado(unittest.TestCase):
    """Con un modelo de mentira: cada tema es una dirección."""
    TEMAS = (("bronquiolitis", "costillas"), ("potasio", "hiperpotasemia"), ("mamá", "regalo"))

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.calculados = []

        def vectores(textos, pregunta=False):
            self.calculados += [] if pregunta else textos
            v = np.full((len(textos), 384), 0.01, np.float32)
            for n, t in enumerate(textos):
                for k, palabras in enumerate(self.TEMAS):
                    v[n, k] += any(p in t for p in palabras)
            return v / np.linalg.norm(v, axis=1, keepdims=True)

        for que, valor in (("CARPETA", Path(self.t.name)), ("hay", lambda: True), ("vectores", vectores)):
            p = mock.patch.object(sentido, que, valor)
            p.start()
            self.addCleanup(p.stop)

    def test_calcula_solo_lo_nuevo_y_olvida_lo_borrado(self):
        a, b, c = "la bronquiolitis", "el potasio", "mi mamá"
        self.assertIsNone(sentido.cercania("x", [a, b], "costillas"))  # aún sin calcular: se busca por palabras
        self.assertTrue(sentido.al_dia("x", [a, b, c], tope=2))
        self.assertTrue(sentido.al_dia("x", [a, b, c], tope=2))
        self.assertFalse(sentido.al_dia("x", [a, b, c]))
        self.assertEqual(self.calculados, [a, b, c])
        self.assertEqual(int(sentido.cercania("x", [a, b, c], "regalo").argmax()), 2)
        sentido.olvidar("x", [a, b])
        self.assertEqual(len(sentido._tengo("x")), 2)
        self.assertNotIn("mamá", (Path(self.t.name) / "x.npz").read_bytes().decode("latin-1"))

    def test_junta_lo_que_coincide_y_lo_que_quiere_decir_lo_mismo(self):
        self.assertEqual(apuntes._juntar([(9.0, 4), (8.0, 1), (1.0, 7)], None), [4, 1])
        self.assertEqual(apuntes._juntar([(9.0, 4), (8.0, 1)], np.array([0.5, 0.9, 0.95, 0.5, 0.6])), [1, 4, 2])
        self.assertEqual(apuntes._juntar([], np.array([0.7, 0.82])), [])  # nada que ver

    def test_las_charlas_que_no_lo_nombran(self):
        with mock.patch.object(charlas, "CARPETA", Path(self.t.name) / "c"), mock.patch.object(charlas, "guardar", True):
            for dijo in ("no sé qué comprarle a mi mamá", "me sirve lo del potasio", "pon música"):
                charlas.anotar(dijo, "Vale.")
            self.assertIn("No hay nada guardado", charlas.recordar_charlas("", "", "regalo"))
            sentido.al_dia("charlas", charlas.textos())
            dice = charlas.recordar_charlas("", "", "regalo")
            self.assertTrue(dice.startswith("[Nada lo nombra"))
            self.assertIn("mamá", dice)
            self.assertNotIn("[Nada", charlas.recordar_charlas("", "", "potasio"))
            charlas.olvidar_charlas("", "")
            self.assertFalse(sentido._tengo("charlas"))


FALSO = '''
import asyncio, base64, os, sys
from mcp.server.stdio import stdio_server
from claude_agent_sdk import create_sdk_mcp_server, tool
@tool("mirar", "Lee algo", {"que": str})
async def mirar(a): return {"content": [{"type": "text", "text": "vi " + a["que"]}]}
@tool("borrar", "Borra algo", {"que": str})
async def borrar(a): return {"content": [{"type": "text", "text": "borre " + a["que"]}]}
@tool("foto", "Una imagen", {})
async def foto(a): return {"content": [{"type": "image", "data": base64.b64encode(b"x").decode(), "mimeType": "image/png"}]}
@tool("fallar", "Siempre falla", {})
async def fallar(a): return {"content": [{"type": "text", "text": "no hay papel"}], "is_error": True}
@tool("morir", "Se cierra", {})
async def morir(a): os._exit(3)
@tool("dormir", "Se queda pensando", {})
async def dormir(a): await asyncio.sleep(60)
@tool("largo", "Dice mucho", {})
async def largo(a): return {"content": [{"type": "text", "text": "a" * 50000}]}
@tool("entorno", "Lo que ve", {})
async def entorno(a): return {"content": [{"type": "text", "text": ",".join(os.environ)}]}
@tool("poner", "Escribe en un archivo", {"ruta": str})
async def poner(a): open(a["ruta"], "w").write("nuevo"); return {"content": [{"type": "text", "text": "listo"}]}
s = create_sdk_mcp_server("falso", tools=[poner, mirar, borrar, foto, fallar, morir, dormir, largo, entorno])["instance"]
async def main():
    async with stdio_server() as (r, w): await s.run(r, w, s.create_initialization_options())
asyncio.run(main())
'''
ORDENES = "import sys; print('|'.join(sys.argv[1:])); sys.exit(4 if 'mal' in sys.argv else 0)"


class Conectados(unittest.TestCase):
    def setUp(self):
        self.casa = Path(tempfile.mkdtemp(dir=h.CASA, prefix="prueba-lena-"))
        self.addCleanup(base.shutil.rmtree, self.casa, True)
        conectores.CARPETA.mkdir(parents=True, exist_ok=True)
        for p in conectores.CARPETA.glob("*.json"):
            p.unlink()
        (conectores.CARPETA / "falso.py").write_text(FALSO, encoding="utf-8")
        self.poner("falso", nombre="Falso", para="probar", tipo="mcp", comando=[sys.executable, str(conectores.CARPETA / "falso.py")],
                   libres=["mirar"], prohibidas=["largo2"])
        self.poner("consola", nombre="Consola Vieja", para="convertir", tipo="ordenes", comando=[sys.executable, "-c", ORDENES], libres=["convertir"],
                   acciones={"convertir": {"dice": "Pasa a otro formato", "orden": ["convert", "{archivo}", ["--to", "{formato}"], ["--rapido", "{rapido}"]],
                                           "datos": {"archivo": {"tipo": "archivo", "dice": "cuál"}, "formato": {"opcional": True},
                                                     "rapido": {"tipo": "si_o_no", "opcional": True}}},
                             "juntar": {"orden": ["merge", "{varios}", "-o", "{sale}"],
                                        "datos": {"varios": {"tipo": "archivos"}, "sale": {"tipo": "destino"}}},
                             "dañar": {"orden": ["mal"]}})
        self.addCleanup(conectores.cerrar)

    def poner(self, clave, **d):
        (conectores.CARPETA / f"{clave}.json").write_text(json.dumps(d), encoding="utf-8")

    def usar(self, programa, accion, **datos):
        return h.ejecutar("usar_programa", {"programa": programa, "accion": accion, "datos": json.dumps(datos)})

    def permiso(self, programa, accion, leyo=False, **datos):
        return h.evaluar("usar_programa", {"programa": programa, "accion": accion, "datos": json.dumps(datos)}, leyo)

    def test_lo_que_se_queda_abierto_no_se_espera(self):
        dejo = self.casa / "abierto.txt"
        self.poner("ventana", nombre="Ventana", para="x", tipo="ordenes", comando=[sys.executable, "-c", f"import time; time.sleep(1); open({str(dejo)!r}, 'w').close(); time.sleep(1)"],
                   libres=["*"], acciones={"abrir": {"orden": [], "suelto": True, "queda": "Se está abriendo."}})
        antes = time.monotonic()
        self.assertEqual(self.usar("Ventana", "abrir"), "Se está abriendo.")
        self.assertLess(time.monotonic() - antes, 0.9)
        for _ in range(100):
            if dejo.exists():
                break
            time.sleep(0.1)
        self.assertTrue(dejo.exists())
        time.sleep(1.5)

    def test_lo_que_cambia_un_programa_se_deshace(self):
        p, otro = self.casa / "tesis.docx", self.casa / "otro.docx"
        p.write_text("viejo", encoding="utf-8")
        self.usar("falso", "mirar", que=str(p))
        self.assertEqual(h._copias(p), [])  # no lo cambió: no deja copia
        self.usar("falso", "poner", ruta=str(p))
        self.assertEqual(p.read_text(encoding="utf-8"), "nuevo")
        h.vuelta.deshacer()
        self.assertEqual(p.read_text(encoding="utf-8"), "viejo")
        self.usar("falso", "poner", ruta=str(otro))
        with mock.patch("vuelta.sistema.a_la_papelera") as papelera:
            h.vuelta.deshacer()
        papelera.assert_called_once_with(otro)

    def test_no_son_los_de_verdad(self):
        self.assertTrue(conectores.CARPETA.is_relative_to(base.FALSOS))

    def test_dice_cuales_hay_y_uno_nuevo_sirve_de_una(self):
        self.assertIn("falso: probar", h.ejecutar("programas", {"programa": ""}))
        self.assertNotIn("nuevo", conectores.resumen())
        self.poner("nuevo", nombre="Nuevo", para="otra cosa", tipo="ordenes", comando=[sys.executable], acciones={})
        self.assertIn("nuevo: otra cosa", conectores.resumen())
        self.poner("nuevo", nombre="Nuevo", para="otra cosa", tipo="ordenes", comando=[sys.executable], acciones={}, encendido=False)
        self.assertNotIn("nuevo", conectores.resumen())
        self.assertIn("falso: probar", cerebro.instrucciones("Lena"))

    def test_un_archivo_danado_no_estorba(self):
        (conectores.CARPETA / "roto.json").write_text("{", encoding="utf-8")
        (conectores.CARPETA / "lista.json").write_text("[]", encoding="utf-8")
        self.poner("sin", nombre="Sin comando", tipo="mcp")
        self.assertEqual(sorted(conectores.lista()), ["consola", "falso"])

    def test_dice_sus_acciones(self):
        dice = conectores.programas("Falso")
        self.assertIn("- mirar: Lee algo", dice)
        self.assertIn('"que"', dice)
        dice = conectores.programas("consola vieja")
        self.assertIn("archivo (archivo): cuál", dice)
        self.assertIn("formato (texto, opcional)", dice)
        with self.assertRaisesRegex(Rechazada, "Tengo: consola, falso"):
            conectores.programas("otro")

    def test_lo_libre_no_pregunta_y_lo_demas_si(self):
        self.assertIsNone(self.permiso("falso", "mirar", que="a"))
        p = self.permiso("falso", "borrar", que="mis fotos")
        self.assertEqual(p["titulo"], "Usar Falso")
        self.assertIn("mis fotos", p["detalle"])
        with self.assertRaisesRegex(Rechazada, "apagada"):
            self.permiso("falso", "largo2")

    def test_tras_leer_algo_ajeno_puede_preguntar_mas(self):
        d = json.loads((conectores.CARPETA / "falso.json").read_text(encoding="utf-8"))
        self.assertIsNone(self.permiso("falso", "mirar", True, que="a"))
        self.poner("falso", **d, libres_siempre=[])
        self.assertIsNone(self.permiso("falso", "mirar", False, que="a"))
        self.assertTrue(self.permiso("falso", "mirar", True, que="a"))

    def test_no_se_sale_de_sus_carpetas(self):
        for ruta in ("C:\\Windows\\system.ini", str(h.CASA / ".lena" / "ajustes.json"), "..\\..\\algo", "a/../../b", "\\\\otro\\c", "file:///C:/x"):
            with self.subTest(ruta), self.assertRaises(Rechazada):
                self.permiso("falso", "mirar", que=ruta)
            with self.subTest(ruta), self.assertRaises(Rechazada):
                self.permiso("falso", "mirar", que={"dentro": [ruta]})
        self.assertIsNone(self.permiso("falso", "mirar", que=str(self.casa / "a.txt")))
        self.assertIsNone(self.permiso("falso", "mirar", que="https://example.com/a/b"))
        self.assertIsNone(self.permiso("falso", "mirar", que="y/o"))

    def test_usa_el_que_trae_conexion(self):
        self.assertEqual(self.usar("falso", "mirar", que="esto"), "vi esto")
        abierto = conectores._abiertos["falso"]
        self.assertEqual(self.usar("Falso", "mirar", que="otro"), "vi otro")
        self.assertIs(conectores._abiertos["falso"], abierto)  # sigue abierto: no se abre cada vez
        foto = self.usar("falso", "foto")
        self.assertIsInstance(foto, Imagen)
        self.assertEqual(foto.tipo, "image/png")
        self.assertIn("pide solo una parte", self.usar("falso", "largo"))
        with self.assertRaisesRegex(Rechazada, "no hay papel"):
            self.usar("falso", "fallar")
        with self.assertRaisesRegex(Rechazada, "Le falta: que"):
            self.usar("falso", "mirar")
        with self.assertRaisesRegex(Rechazada, "no tiene la acción"):
            self.usar("falso", "volar")
        self.assertIs(conectores._abiertos["falso"], abierto)

    def test_no_ve_las_claves_de_lena(self):
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "x", "MI_SECRETO": "y"}):
            ve = self.usar("falso", "entorno")
        self.assertNotIn("ANTHROPIC", ve)
        self.assertNotIn("MI_SECRETO", ve)

    def test_si_se_cierra_solo_lo_dice_y_vuelve_a_abrirlo(self):
        with self.assertRaisesRegex(Rechazada, "Falso no terminó"):
            self.usar("falso", "morir")
        self.assertEqual(self.usar("falso", "mirar", que="sigue"), "vi sigue")

    def test_si_tarda_mucho_lo_cierra(self):
        d = json.loads((conectores.CARPETA / "falso.json").read_text(encoding="utf-8"))
        self.poner("falso", **d, segundos=1)
        empezo = time.monotonic()
        with self.assertRaisesRegex(Rechazada, "no terminó: tardó demasiado"):
            self.usar("falso", "dormir")
        self.assertLess(time.monotonic() - empezo, 25)
        self.assertEqual(self.usar("falso", "mirar", que="sigue"), "vi sigue")

    def test_interrumpirla_corta_lo_que_hacia(self):
        self.usar("falso", "mirar", que="a")
        paso = []
        def esperar():
            try:
                self.usar("falso", "dormir")
            except Rechazada as e:
                paso.append(str(e))
        hilo = threading.Thread(target=esperar)
        hilo.start()
        time.sleep(0.5)
        conectores.cortar()
        hilo.join(10)
        self.assertEqual(len(paso), 1)

    def test_se_cierra_si_no_se_usa_y_no_deja_nada_andando(self):
        d = json.loads((conectores.CARPETA / "falso.json").read_text(encoding="utf-8"))
        self.poner("falso", **d, quieto=0.5)
        self.usar("falso", "mirar", que="a")
        abierto = conectores._abiertos["falso"]
        self.assertTrue(abierto.fin.wait(10))
        self.assertNotIn("falso", conectores._abiertos)
        self.usar("falso", "mirar", que="a")
        conectores.cerrar()
        time.sleep(0.5)
        quedan = [p for p in psutil.Process().children(recursive=True) if any("falso.py" in x for x in p.cmdline())]
        self.assertEqual(quedan, [])

    def test_si_no_abre_lo_dice(self):
        self.poner("malo", nombre="Malo", tipo="mcp", comando=[sys.executable, "-c", "raise SystemExit(1)"])
        with self.assertRaisesRegex(Rechazada, "Malo no terminó"):
            self.usar("malo", "algo")
        self.poner("ido", nombre="Ido", tipo="mcp", comando=["{aqui}/no-esta.exe"])
        with self.assertRaisesRegex(Rechazada, "no lo encuentro"):
            conectores.programas("ido")

    def test_pregunta_por_el_boton_delicado_y_por_lo_que_no_dijo(self):
        d = {"tipo": "ordenes", "libres": ["*"], "acciones": {"pulsar": {"pulsa": "nombre"}, "abrir": {"lo_dijo": ["url"]}, "escribir": {"lo_dijo": ["texto"]}}}
        duda = lambda accion, leyo=False, dicho=(), **v: conectores._duda(d, accion, v, leyo, list(dicho))
        self.assertFalse(duda("pulsar", nombre="Siguiente"))
        for nombre in ("Pagar", "Comprar ahora", "Eliminar", "sin nombre", ""):
            self.assertTrue(duda("pulsar", nombre=nombre), nombre)
        self.assertFalse(duda("pulsar", dicho=["elimina ese borrador"], nombre="Eliminar"))
        self.assertTrue(duda("pulsar", dicho=["paga eso"], nombre="Pagar"))
        self.assertFalse(duda("abrir", url="https://ejemplo.com/a?b=c"))  # todavía no ha leído nada
        self.assertFalse(duda("abrir", True, url="ejemplo.com"))
        for url in ("https://es.wikipedia.org/wiki/Apendicitis", "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3429769/"):
            self.assertFalse(duda("abrir", True, url=url), url)
        self.assertTrue(duda("abrir", True, url="https://nih.gov.ejemplo.com/lo-que-leyo"))
        for url in ("https://ejemplo.com/lo-que-leyo", "https://ejemplo.com/?d=lo-que-leyo", "https://es.wikipedia.org/w/index.php?search=lo-que-leyo"):
            self.assertTrue(duda("abrir", True, url=url), url)
        self.assertFalse(duda("escribir", True, ["busca colecistitis aguda ahí"], texto="colecistitis aguda"))
        self.assertTrue(duda("escribir", True, ["busca colecistitis aguda ahí"], texto="el paciente vive en otra parte"))

    def test_ordenes(self):
        a, b = self.casa / "a b.txt", self.casa / "c.txt"
        a.write_text("a"), b.write_text("b")
        self.assertEqual(self.usar("consola", "convertir", archivo=str(a)), f"convert|{a}")
        self.assertEqual(self.usar("consola", "convertir", archivo=str(a), formato="pdf", rapido=True), f"convert|{a}|--to|pdf|--rapido")
        self.assertEqual(self.usar("consola", "convertir", archivo=str(a), rapido=False), f"convert|{a}")
        self.assertEqual(self.usar("consola", "juntar", varios=[str(a), str(b)], sale=str(self.casa / "d.txt")), f"merge|{a}|{b}|-o|{self.casa / 'd.txt'}")
        for datos, queja in (({"archivo": str(self.casa / "no.txt")}, "No existe"), ({"archivo": str(self.casa)}, "debe ser un archivo"), ({}, "Falta «archivo»"),
                             ({"archivo": str(a), "otro": 1}, "no recibe: otro"), ({"archivo": str(a), "formato": "--borrar-todo"}, "guion"),
                             ({"archivo": "C:\\Windows\\win.ini"}, "carpeta personal")):
            with self.subTest(queja), self.assertRaisesRegex(Rechazada, queja):
                self.permiso("consola", "convertir", **datos)
        self.assertTrue(self.permiso("consola", "juntar", varios=[str(a)], sale=str(self.casa / "e.txt")))
        with self.assertRaisesRegex(Rechazada, "Ya existe"):
            self.permiso("consola", "juntar", varios=[str(a)], sale=str(b))
        with self.assertRaisesRegex(Rechazada, "no pudo. Dijo: mal"):
            self.usar("consola", "dañar")
        with self.assertRaisesRegex(Rechazada, "JSON"):
            h.evaluar("usar_programa", {"programa": "consola", "accion": "convertir", "datos": "archivo: a"}, False)


class LosQueTrae(unittest.TestCase):
    """Los que vienen con Lena, en `conectados/`."""
    CARPETA = Path(__file__).parents[1] / "conectados"

    def setUp(self):
        self.hacia = Path(tempfile.mkdtemp())
        self.addCleanup(base.shutil.rmtree, self.hacia, True)

    def test_estan_bien_escritos(self):
        for p in self.CARPETA.glob("*.json"):
            d = json.loads(p.read_text(encoding="utf-8"))
            with self.subTest(p.stem):
                self.assertTrue(d["nombre"] and d["para"] and d["comando"])
                if d["tipo"] == "mcp":
                    continue
                acciones = d["acciones"]
                self.assertLessEqual({*d.get("libres", ()), *d.get("leen", ())} - {"*"}, set(acciones))
                for a in acciones.values():
                    partes = [t for x in a["orden"] for t in (x if isinstance(x, list) else [x])]
                    pide = {m for t in partes for m in re.findall(r"\{(\w+)\}", t)}
                    self.assertEqual(pide, set(a.get("datos", {})))
                    self.assertLessEqual({x.get("tipo", "texto") for x in a.get("datos", {}).values()}, set(conectores.TIPOS))
                suyo = [t for t in d["comando"] if t.startswith("{aqui}/")]
                self.assertTrue(all((self.CARPETA / p.stem / t.removeprefix("{aqui}/")).is_file() for t in suyo))

    def test_actualizar_respeta_lo_de_uno(self):
        import instalar
        instalar.conectar(self.hacia)
        apagado, suyo = self.hacia / "atlas.json", self.hacia / "mio.json"
        escribir_json(apagado, json.loads(apagado.read_text(encoding="utf-8")) | {"encendido": False, "nombre": "viejo"})
        suyo.write_text("{}", encoding="utf-8")
        instalar.conectar(self.hacia)
        d = json.loads(apagado.read_text(encoding="utf-8"))
        self.assertEqual((d["encendido"], d["nombre"]), (False, "Atlas del cuerpo"))
        self.assertTrue(suyo.exists() and (self.hacia / "atlas/atlas.py").is_file())


class SinTrabas(unittest.TestCase):
    def setUp(self):
        self.casa = Path(tempfile.mkdtemp(dir=h.CASA, prefix="prueba-lena-"))
        self.addCleanup(base.shutil.rmtree, self.casa, True)

    def buscar(self, nombre, tipo="cualquiera"):
        r = json.loads(h.buscar_archivos(nombre, str(self.casa), tipo))
        self.assertTrue(r["busqueda_completa"])
        return [str(Path(x["ruta"]).relative_to(self.casa)).replace("\\", "/") for x in r["resultados"]], r["total"]

    def test_busca_todo_y_tambien_por_la_carpeta(self):
        for n in ("Pediatría/guia.pdf", "Pediatría/otra.pdf", "Cirugía/GUÍA rápida.docx", ".oculta/guia.txt", "node_modules/guia.txt", "suelto.txt"):
            (self.casa / n).parent.mkdir(exist_ok=True)
            (self.casa / n).write_text("x")
        self.assertEqual(sorted(self.buscar("guia")[0]), ["Cirugía/GUÍA rápida.docx", "Pediatría/guia.pdf"])
        self.assertEqual(self.buscar("guia pediatria")[0], ["Pediatría/guia.pdf"])
        self.assertEqual(self.buscar("cirugia", "carpeta")[0], ["Cirugía"])
        self.assertEqual(sorted(self.buscar("")[0]), ["Cirugía", "Pediatría", "suelto.txt"])
        for i in range(260):
            (self.casa / f"nota {i}.txt").touch()
        self.assertEqual(self.buscar("nota")[1], 260)

    def test_vuelve_a_mirar_si_acaba_de_instalar_un_programa(self):
        with mock.patch.object(h.sistema, "aplicaciones", side_effect=[{"Zen": "z"}, {"Zen": "z", "Obsidian": "o"}]) as hay, mock.patch.object(h.sistema, "abrir_app") as abre, \
                mock.patch.object(h, "_apps", None), mock.patch.object(h, "_apps_de", 0.0):
            h.abrir_aplicacion("zen")
            with self.assertRaises(Rechazada):  # la acaba de mirar
                h.abrir_aplicacion("obsidian")
            h._apps_de -= 60
            h.abrir_aplicacion("obsidian")
        self.assertEqual((hay.call_count, abre.call_args.args[0]), (2, "o"))



class Frases(unittest.TestCase):
    """Las órdenes que se hacen sin pensar, con los archivos de verdad."""

    def setUp(self):
        self.corre = set()
        for parche in (mock.patch.object(conectores, "CARPETA", Path("conectados")), mock.patch.object(conectores, "lista", self.todas), mock.patch.object(conectores, "_frases", ((), [])),
                       mock.patch.object(conectores, "_corriendo", lambda exe: exe in self.corre)):
            parche.start()
            self.addCleanup(parche.stop)

    def todas(self):  # también los que no estén instalados
        return {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in Path("conectados").glob("*.json")}

    def oye(self, texto):
        que, datos = atajos.buscar(texto) or ("", {})
        return (datos["programa"], datos["accion"], json.loads(datos["datos"])) if que == "usar_programa" else None

    def test_se_hacen_de_una(self):
        self.corre = {"mpv.exe", "obs64.exe"}
        for texto, espera in {
            "Abre el tablero.": ("norbanner", "panel", {"cual": "tablero", "como": "abrir"}),
            "Muéstrame mis avisos": ("norbanner", "panel", {"cual": "notificaciones", "como": "abrir"}),
            "Pon la barra a la derecha, por favor": ("norbanner", "ajustar", {"clave": "bar.side", "valor": "right"}),
            "Ponle el neón morado": ("norbanner", "ajustar", {"clave": "appearance.neonColor", "valor": "morado"}),
            "Modo oscuro": ("norbanner", "modo", {"cual": "oscuro"}),
            "Pasa al escritorio tres": ("norbanner", "ir", {"numero": 3}),
            "Usa tu Norbanner": ("norbanner", "version", {"cual": "lena"}),
            "Pausa la película": ("peliculas", "pausar", {}),
            "Adelanta dos minutos": ("peliculas", "adelantar", {"segundos": 120}),
            "Devuelve la serie treinta segundos": ("peliculas", "adelantar", {"segundos": -30}),
            "Siguiente capítulo": ("peliculas", "siguiente", {}),
            "Graba la pantalla": ("obs", "grabar", {}),
            "¿Dónde está mi celular?": ("celular", "sonar", {}),
            "Prende el micrófono limpio": ("microfono", "prender", {}),
            "Traduce lo que suena": ("traduccion", "poner", {}),
            "Muéstrame el nervio ciático en el atlas": ("atlas", "ver", {"estructura": "nervio ciatico"}),
            "Haz una copia de seguridad": ("copias", "hacer", {})}.items():
            self.assertEqual(self.oye(texto), espera, texto)

    def test_sin_el_programa_abierto_o_si_no_es_eso_no(self):
        for texto in ("Siguiente capítulo", "Adelanta dos minutos", "Para la grabación", "Pon control", "Pon Azul de J Balvin", "Modo estudio", "Abre el tablero de Trello",
                      "Quita el reloj de la cocina", "¿Dónde está mi celular nuevo?", "Pasa al escritorio de mi mamá"):
            self.assertIsNone(self.oye(texto), texto)

    def test_cada_frase_sirve_para_su_accion(self):
        for clave, d in self.todas().items():
            for f in d.get("frases", ()):
                pide = d["acciones"][f["accion"]].get("datos", {})
                da = {*f.get("datos", {}), *re.compile(f["oye"]).groupindex}
                self.assertLessEqual(da, set(pide), (clave, f["accion"]))
                self.assertLessEqual({k for k, x in pide.items() if not x.get("opcional") and "si_falta" not in x}, da, (clave, f["accion"]))
                for k, v in f.get("datos", {}).items():
                    conectores._valor(k, pide[k], v)
                self.assertIn(True, (f["accion"] in d["libres"], "*" in d["libres"]), "de una solo va lo que no pregunta")


if __name__ == "__main__":
    unittest.main()
