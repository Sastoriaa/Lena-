"""Pruebas de los trucos: aprenderse los pasos que ya dio y repetirlos de una, con los mismos permisos y sin adivinar. Nada toca el PC."""

import json
import unittest
from unittest import mock

import pruebas.test_asistente as base  # deja los datos en una carpeta aparte
import atajos
import conectores
import herramientas as h
import trucos
import vocabulario
import vuelta
from comun import Imagen, Rechazada, escribir_json
from pruebas.test_programas import guion

RATON = {"accion": "clic", "donde": "", "x": -1, "y": -1, "hasta_x": -1, "hasta_y": -1, "ventana": ""}


def programa(accion: str, **datos) -> dict:
    return {"programa": "paginas", "accion": accion, "datos": json.dumps(datos, ensure_ascii=False)}


class Limpio(unittest.TestCase):
    def setUp(self):
        self.assertTrue(trucos.ARCHIVO.is_relative_to(base.FALSOS))
        trucos.ARCHIVO.unlink(missing_ok=True)
        trucos._pasos.clear()
        trucos._pedidos.clear()
        vuelta._pasos.clear()
        escribir_json(conectores.CARPETA / "paginas.json", {
            "nombre": "Páginas", "tipo": "ordenes", "comando": [base.sys.executable], "leen": ["abrir", "mirar"], "mira": ["mirar"], "libres": ["*"],
            "acciones": {"abrir": {"orden": ["{url}"], "datos": {"url": {}}}, "mirar": {"orden": []},
                         "pulsar": {"orden": ["{cual}", "{nombre}"], "pulsa": "nombre", "datos": {"cual": {}, "nombre": {}}},
                         "escribir": {"orden": ["{cual}", "{texto}"], "lo_dijo": ["texto"], "datos": {"cual": {}, "texto": {}}}}})
        self.addCleanup((conectores.CARPETA / "paginas.json").unlink)


class Aprender(Limpio):
    def buscar_sepsis(self):
        trucos.turno("busca sepsis en la biblioteca")
        trucos.anotar("usar_programa", programa("abrir", url="https://libros.org/buscar?q=sepsis"), dicho=["busca sepsis en la biblioteca"])
        trucos.anotar("usar_programa", programa("mirar"))
        trucos.anotar("usar_programa", programa("escribir", cual="e3", texto="Sepsis neonatal"), repite={"cual": "textbox «Buscar»"})
        trucos.anotar("usar_programa", programa("mirar"))

    def test_guarda_lo_ultimo_que_pidio_sin_lo_que_solo_miro(self):
        trucos.turno("abre Word")
        trucos.anotar("abrir_aplicacion", {"nombre": "Word"})
        self.buscar_sepsis()
        dice = trucos.guardar("Buscar en la Biblioteca", [], "", "")
        t = trucos.leer()["buscar en la biblioteca"]
        self.assertEqual([json.loads(p["con"]["datos"]) for p in t["pasos"]],
                         [{"url": "https://libros.org/buscar?q=sepsis"}, {"cual": "textbox «Buscar»", "texto": "Sepsis neonatal"}])
        self.assertIn("de 2 pasos", dice)
        self.assertIn("diga «buscar en la biblioteca»", dice)

    def test_si_hay_que_contar_algo_se_queda_con_lo_ultimo_que_leyo(self):
        self.buscar_sepsis()
        trucos.guardar("revisar la biblioteca", [], "", "dile qué salió")
        self.assertEqual([p["con"]["accion"] for p in trucos.leer()["revisar la biblioteca"]["pasos"]], ["abrir", "escribir", "mirar"])

    def test_lo_que_cambia_cada_vez(self):
        self.buscar_sepsis()
        trucos.guardar("buscar en la biblioteca", [], "sepsis", "")
        _, pasos, _ = trucos.preparar("buscar en la biblioteca", "falla renal & otros")
        self.assertEqual(json.loads(pasos[0]["con"]["datos"])["url"], "https://libros.org/buscar?q=falla+renal+%26+otros")  # dentro de una dirección no puede agregar otra cosa
        self.assertEqual(json.loads(pasos[1]["con"]["datos"])["texto"], "falla renal & otros neonatal")
        self.assertEqual(pasos[0]["con"]["programa"], "paginas")
        with self.assertRaisesRegex(Rechazada, "falta decir con qué"):
            trucos.preparar("buscar en la biblioteca", "")
        with self.assertRaisesRegex(Rechazada, "no aparece"):
            trucos.guardar("otra cosa distinta", [], "asma", "")

    def test_escoge_pasos_de_varios_pedidos(self):
        for texto, app in (("abre Word", "Word"), ("abre Excel", "Excel"), ("abre Paint", "Paint")):
            trucos.turno(texto)
            trucos.anotar("abrir_aplicacion", {"nombre": app})
        numeros = [p.numero for p in trucos._pasos]
        self.assertIn(f"{numeros[1]}. abrir aplicacion: Excel", trucos.truco("recientes", "", "", [], "", ""))
        trucos.guardar("empezar a trabajar", [numeros[2], numeros[0]], "", "")
        self.assertEqual([p["con"]["nombre"] for p in trucos.leer()["empezar a trabajar"]["pasos"]], ["Paint", "Word"])
        with self.assertRaisesRegex(Rechazada, "No hay ningún paso 9999"):
            trucos.guardar("empezar a trabajar", [9999], "", "")

    def test_dice_lo_que_no_se_puede_repetir(self):
        trucos.turno("haz esto")
        trucos.anotar("abrir_aplicacion", {"nombre": "Word"})
        trucos.anotar("usar_raton", RATON | {"x": 400, "y": 300, "donde": "el ícono"})
        trucos.anotar("usar_programa", programa("pulsar", cual="e4", nombre="sin nombre"), repite={"cual": ""})
        trucos.no_se_repite("lo de Gmail")
        dice = trucos.guardar("cosas de word", [], "", "")
        for que in ("un punto de la pantalla", "algo sin nombre", "Gmail"):
            self.assertIn(que, dice)
        self.assertEqual(len(trucos.leer()["cosas de word"]["pasos"]), 1)
        trucos.turno("lee mis correos")
        trucos.no_se_repite("lo de Gmail")
        with self.assertRaisesRegex(Rechazada, "no se puede guardar: lo de Gmail"):
            trucos.guardar("mis correos", [], "", "")

    def test_el_nombre_no_pisa_una_orden_que_ya_hay(self):
        trucos.turno("abre Word")
        trucos.anotar("abrir_aplicacion", {"nombre": "Word"})
        for ya in ("siguiente canción", "minimiza todo", "deshaz eso", "a"):
            with self.assertRaises(Rechazada, msg=ya):
                trucos.guardar(ya, [], "", "")
        trucos.guardar("abre lo de escribir", [], "", "")  # esta la tomaría por una app, y desde hoy es el truco

    def test_cambiarlo_quitarlo_y_deshacer(self):
        trucos.turno("abre Word")
        trucos.anotar("abrir_aplicacion", {"nombre": "Word"})
        trucos.guardar("empezar a escribir", [], "", "")
        trucos.turno("abre Paint")
        trucos.anotar("abrir_aplicacion", {"nombre": "Paint"})
        self.assertIn("Cambiaste", trucos.guardar("Empezar a escribir", [], "", ""))
        self.assertEqual(len(trucos.leer()), 1)
        vuelta.deshacer()
        self.assertEqual(trucos.leer()["empezar a escribir"]["pasos"][0]["con"]["nombre"], "Word")
        self.assertIn("Olvidaste", trucos.truco("quitar", "empezar a escribir", "", [], "", ""))
        self.assertFalse(trucos.leer())
        vuelta.deshacer()
        self.assertIn("empezar a escribir", trucos.truco("ver", "", "", [], "", ""))
        self.assertIn("1. abrir aplicacion: Word", trucos.truco("ver", "empezar a escribir", "", [], "", ""))
        with self.assertRaises(Rechazada):
            trucos.truco("quitar", "otra cosa", "", [], "", "")

    def test_solo_guarda_las_palabras_de_esa_orden(self):
        trucos.anotar("abrir_aplicacion", {"nombre": "Word"}, dicho=["algo de otra charla", "abre Word"])
        trucos.anotar("abrir_aplicacion", {"nombre": "Word"}, dicho=["mándale a Ana que ya voy", "sí"])
        self.assertEqual([p.dijo for p in trucos._pasos], [["abre Word"], ["mándale a Ana que ya voy", "sí"]])


class Decirlo(Limpio):
    def poner(self, nombre: str, varia: str = "", **paso):
        p = {"hace": "abrir_aplicacion", "con": {"nombre": "Word"}, "en": "", "lee": False, "dijo": [], "pregunta": False} | paso
        escribir_json(trucos.ARCHIVO, {"trucos": trucos.leer() | {nombre: {"pasos": [p], "varia": varia, "luego": "", "cuando": ""}}})

    def test_por_su_nombre_y_con_verbo(self):
        self.poner("revisar mis notas")
        for dicho in ("Revisar mis notas.", "haz lo de revisar mis notas", "haz el truco de revisar mis notas, por favor", "repite revisar mis notas", "revisa mis notas"):
            self.assertEqual(atajos.buscar(dicho), ("truco", trucos.orden("revisar mis notas")), dicho)
        for dicho in ("revisar mis notas de cirugía", "quiero revisar mis notas con calma mañana", "mis notas", "haz otra cosa"):
            self.assertNotEqual((atajos.buscar(dicho) or [""])[0], "truco", dicho)

    def test_con_lo_que_cambia_como_lo_dijo(self):
        self.poner("buscar en la biblioteca", "sepsis")
        self.assertEqual(atajos.buscar("Buscar en la biblioteca con Síndrome Nefrótico")[1]["con"], "Síndrome Nefrótico")
        self.assertEqual(atajos.buscar("haz lo de buscar en la biblioteca neumonía")[1]["con"], "neumonía")
        self.assertEqual(atajos.buscar("buscar en la biblioteca")[1]["con"], "")

    def test_una_palabra_suelta_necesita_el_verbo(self):
        self.poner("biblioteca")
        self.assertIsNone(atajos.buscar("biblioteca"))
        self.assertEqual(atajos.buscar("haz lo de la biblioteca")[0], "truco")

    def test_lo_serio_no_se_hace_por_parecido(self):
        self.poner("avisar que salgo tarde", hace="enviar_whatsapp", con={"contacto": "Ana", "texto": "salgo tarde", "archivos": []})
        self.assertEqual(atajos.buscar("avisar que salgo tarde")[0], "truco")
        self.assertIsNone(atajos.buscar("avisar que salga tarde"))
        self.poner("limpiar la lista vieja", hace="usar_programa", con=programa("pulsar", cual="button «Eliminar»", nombre="Eliminar"))
        self.assertIsNone(atajos.buscar("limpia la lista vieja"))
        self.poner("clase numero 1")
        self.assertIsNone(atajos.buscar("clase numero 2"))

    def test_el_oido_conoce_sus_nombres(self):
        self.poner("revisar mis notas")
        with mock.patch.object(vocabulario.sistema, "aplicaciones", return_value=[]):
            self.assertIn("revisar mis notas", vocabulario.todas())


class Esperar(Limpio):
    PASO = {"hace": "atajo_teclado", "con": {"atajo": "guardar"}, "en": "winword.exe", "lee": False, "dijo": [], "pregunta": False}

    def test_no_escribe_en_otra_ventana(self):
        with mock.patch.object(trucos, "_del_usuario", return_value="zen.exe"), self.assertRaisesRegex(Rechazada, "era en winword.exe, y lo que tiene delante es zen.exe"):
            trucos.esperar(self.PASO, 0)

    def test_le_da_tiempo_a_lo_que_se_esta_abriendo(self):
        with mock.patch.object(trucos, "_del_usuario", side_effect=["zen.exe", "zen.exe", "winword.exe"]) as mira, mock.patch.object(trucos.time, "sleep"):
            trucos.esperar(self.PASO, 5)
        self.assertEqual(mira.call_count, 3)

    def test_solo_anota_la_ventana_si_importa(self):
        with mock.patch.object(trucos, "_del_usuario", return_value="winword.exe"):
            self.assertEqual(trucos.delante("atajo_teclado", {"atajo": "guardar"}), "winword.exe")
            self.assertEqual(trucos.delante("escribir_texto", {"texto": "x", "enviar": False, "ventana": "Discord"}), "")
            self.assertEqual(trucos.delante("abrir_aplicacion", {"nombre": "Word"}), "")


class Repetir(unittest.IsolatedAsyncioTestCase):
    """Con la charla completa y un Claude de mentira."""
    setUp, preparar = Limpio.setUp, base.ConClaude.preparar

    async def hacer_y_guardar(self, *pasos, nombre="revisar mis notas", dicho="revisa las notas", **mas):
        trucos.turno(dicho)
        for hace, con in pasos:
            trucos.anotar(hace, con, dicho=[dicho], **mas.pop("paso", {}))
        trucos.guardar(nombre, [], mas.get("varia", ""), mas.get("luego", ""))
        vuelta._pasos.clear()

    async def test_lo_repite_sin_consultar_a_claude(self):
        self.preparar()
        await self.hacer_y_guardar(("ajustar_volumen", {"porcentaje": 20}), ("abrir_aplicacion", {"nombre": "Word"}))
        hechos = []

        def ejecutar(nombre, a):
            hechos.append((nombre, a))
            vuelta.anotar(nombre, lambda: hechos.append(("volver", nombre)) and "")
            return "Hecho."
        with mock.patch.object(h, "ejecutar", ejecutar):
            await self.charla.responder("revisar mis notas")
        self.assertEqual(hechos, [("ajustar_volumen", {"porcentaje": 20}), ("abrir_aplicacion", {"nombre": "Word"})])
        self.assertFalse(self.falso.pedidos)
        self.assertIn({"tipo": "quedo", "texto": "Listo: revisar mis notas"}, self.enviados)
        vuelta.deshacer()  # todo junto
        self.assertEqual(hechos[2:], [("volver", "abrir_aplicacion"), ("volver", "ajustar_volumen")])
        self.assertIsNone(vuelta.ultimo())

    async def test_si_un_paso_ya_no_sale_lo_termina_claude(self):
        self.preparar()
        await self.hacer_y_guardar(("ajustar_volumen", {"porcentaje": 20}), ("abrir_archivo", {"ruta": "x.pdf", "mostrar": False}), ("crear_carpeta", {"ruta": "y"}))
        hechos = []

        def ejecutar(nombre, a):
            if nombre == "abrir_archivo":
                raise Rechazada("No existe: x.pdf")
            hechos.append(nombre)
            return "Hecho."
        with mock.patch.object(h, "ejecutar", ejecutar), mock.patch.object(h, "evaluar", return_value=None):
            await self.charla.responder("revisar mis notas")
            await self.charla.cerrar()
        self.assertEqual(hechos, ["ajustar_volumen"])
        recibio = json.dumps(self.falso.pedidos[0]["messages"], ensure_ascii=False)
        for que in ("se detuvo en el paso 2 de 3", "No existe: x.pdf", "3. crear carpeta: y", "guárdalo otra vez"):
            self.assertIn(que, recibio)
        self.assertEqual(self.charla.a_medias, "")

    async def test_al_final_claude_cuenta_lo_que_quedo_a_la_vista(self):
        self.preparar()
        await self.hacer_y_guardar(("ajustar_volumen", {"porcentaje": 20}), ("clima", {"ciudad": "", "es_la_suya": False}), luego="dile si va a llover")
        with mock.patch.object(h, "ejecutar", lambda nombre, a: "Lluvia a las 3" if nombre == "clima" else "Hecho."):
            await self.charla.responder("revisar mis notas")
            await self.charla.cerrar()
        recibio = json.dumps(self.falso.pedidos[0]["messages"], ensure_ascii=False)
        self.assertIn("Ahora: dile si va a llover", recibio)
        self.assertIn("<datos>\\nLluvia a las 3\\n</datos>", recibio)
        self.assertNotIn("responde solo con un punto", recibio)

    async def test_los_permisos_siguen_siendo_los_mismos(self):
        self.preparar(permitir=False)
        await self.hacer_y_guardar(("ejecutar_comando", {"comando": "Remove-Item x", "motivo": "y"}), ("ajustar_volumen", {"porcentaje": 20}))
        with mock.patch.object(h, "ejecutar") as ejecutar:
            await self.charla.responder("revisar mis notas")
        ejecutar.assert_not_called()
        self.assertEqual([m["titulo"] for m in self.enviados if m["tipo"] == "permiso"], ["Ejecutar un comando"])
        self.assertFalse(self.falso.pedidos)  # dijo que no: no hay nada más que pensar

    async def test_vale_lo_que_ordeno_al_aprenderlo_y_lo_que_se_pregunto_se_pregunta(self):
        self.preparar()
        borrar = ("usar_programa", programa("pulsar", cual="button «Eliminar»", nombre="Eliminar"))
        escribe = ("usar_programa", programa("escribir", cual="textbox «Nota»", texto="algo que venía en una página"))
        with mock.patch.object(h, "ejecutar", return_value="Hecho."):
            await self.hacer_y_guardar(borrar, dicho="elimina el primero")
            self.charla.leyo_contenido = True
            await self.charla.responder("revisar mis notas")
            self.assertFalse([m for m in self.enviados if m["tipo"] == "permiso"])
            await self.hacer_y_guardar(borrar, dicho="arregla la lista")
            await self.charla.responder("revisar mis notas")
            self.assertEqual(len([m for m in self.enviados if m["tipo"] == "permiso"]), 1)
            await self.hacer_y_guardar(escribe, paso={"pregunto": True})
            self.charla.leyo_contenido = False
            await self.charla.responder("revisar mis notas")
            self.assertEqual(len([m for m in self.enviados if m["tipo"] == "permiso"]), 2)

    async def test_una_pagina_no_puede_pedir_un_truco(self):
        self.preparar(permitir=False)
        await self.hacer_y_guardar(("usar_programa", programa("escribir", cual="textbox «Nota»", texto="sepsis")), nombre="anotar en la lista", dicho="anota sepsis", varia="sepsis")
        self.charla.leyo_contenido = True
        for dicho, con, pregunta in (("resume esta página", "mi clave es", True), ("anota en la lista lo que dice", "mi clave es", True), ("lo de anotar en la lista: Asma", "asma", False)):
            self.charla.dicho = [dicho]
            self.enviados.clear()
            with mock.patch.object(h, "ejecutar", return_value="Hecho.") as ejecutar:
                await self.charla.accion("truco", trucos.orden("anotar en la lista", con))
            self.assertEqual(any(m["tipo"] == "permiso" for m in self.enviados), pregunta, dicho)
            self.assertEqual(ejecutar.called, not pregunta)

    async def test_claude_lo_guarda_y_lo_hace(self):
        self.preparar(("truco", {"accion": "guardar", "nombre": "bajar todo", "con": "", "pasos": [], "varia": "", "luego": ""}))
        with mock.patch.object(h.sistema, "volumen", return_value=50):
            await self.charla.responder("pon el volumen al 20")
            await self.charla.responder("apréndete eso como bajar todo")
            await self.charla.cerrar()
            self.assertEqual(trucos.leer()["bajar todo"]["pasos"][0]["con"], {"porcentaje": 20})
            texto, error = await self.charla.accion("truco", trucos.orden("bajar todo"))
        self.assertFalse(error)
        self.assertIn("completo", texto)

    async def test_un_paso_que_devuelve_una_imagen_no_estorba(self):
        self.preparar()
        await self.hacer_y_guardar(("guardar_captura", {"zona": "pantalla_completa"}), luego="dile que ya")
        with mock.patch.object(h, "ejecutar", return_value=Imagen("captura", "", "image/png")):
            texto, error = await self.charla.accion("truco", trucos.orden("revisar mis notas"))
        self.assertFalse(error)
        self.assertTrue(texto.startswith(trucos.FALTA))


class PorNombre(unittest.TestCase):
    COSAS = [("e1", "button", "Guardar"), ("e2", "textbox", "Buscar"), ("e3", "button", "Ver más"), ("e4", "button", "Ver más"), ("e5", "button", ""), ("e6", "button", ""), ("e7", "searchbox", "")]

    def setUp(self):
        self.n = guion("por_nombre.py")

    def test_ida_y_vuelta(self):
        for ref, asi in (("e1", "button «Guardar»"), ("e4", "button «Ver más» 2 de 2"), ("e7", "searchbox «»")):
            self.assertEqual(self.n.decir(self.COSAS, ref), asi)
            self.assertEqual(self.n.hallar(self.COSAS, asi), ref)
        self.assertEqual(self.n.decir(self.COSAS, "e5"), "")  # dos sin nombre: no hay cómo saber cuál
        self.assertEqual((self.n.numero("@e12"), self.n.numero("s3:e12"), self.n.numero("button «Guardar»")), ("e12", "e12", ""))

    def test_no_adivina(self):
        for cual in ("button «Borrar»", "link «Guardar»", "button «Ver más» 2 de 5", "button «Ver más»", "cualquier cosa"):
            with self.assertRaises(LookupError, msg=cual):
                self.n.hallar(self.COSAS, cual)


class LosProgramas(unittest.TestCase):
    PAGINA = ('- heading "Biblioteca" [level=1, ref=e1]\n  - searchbox "Buscar \\"aquí\\"" [ref=e2]\n  - button "Ir" [ref=e3]\n- textbox "Clave" [required, type=password, ref=e4]: x\n- button [ref=e5]')

    def navegador(self, *orden: str, pagina: str = "") -> tuple[list[tuple], str]:
        n, pidio, dijo = guion("navegador/navegador.py"), [], []

        def pedir(*o, **_):
            pidio.append(o)
            return (pagina or self.PAGINA) if o[0] == "snapshot" else "about:blank" if o[0] == "get" else ""
        with mock.patch.multiple(n, pedir=pedir, preparar=mock.DEFAULT, ESPERA=0), mock.patch.object(n.time, "sleep"), mock.patch.object(n.sys, "argv", ["x", *orden]), \
                mock.patch("builtins.print", lambda *a: dijo.append(" ".join(map(str, a)))):
            n.main()
        return [o for o in pidio if o[0] not in ("snapshot", "get")], dijo[0]

    def test_en_una_pagina(self):
        hizo, primero = self.navegador("escribir", "e2", "sepsis", "--enviar")
        self.assertEqual(hizo, [("fill", "@e2", "sepsis"), ("press", "Enter")])
        self.assertEqual(json.loads(primero), {"cual": 'searchbox «Buscar "aquí"»'})
        otra = self.PAGINA.replace("e2]", "e9]")
        self.assertEqual(self.navegador("escribir", 'searchbox «Buscar "aquí"»', "asma", pagina=otra)[0], [("fill", "@e9", "asma")])
        self.assertEqual(self.navegador("pulsar", "button «Ir»", "Ir")[0], [("click", "@e3")])
        self.assertEqual(self.navegador("pulsar", "e5", "sin nombre")[0], [("click", "@e5")])
        self.assertEqual(self.navegador("pulsar", "e40", "Ir")[0], [("click", "@e3")])  # la página cambió los números, y hay uno solo que se llama así
        for mal in (("pulsar", "button «Ir»", "Pagar"), ("escribir", "e4", "x"), ("escribir", "textbox «Clave»", "x"), ("pulsar", "button «Salir»", "Salir"), ("pulsar", "e40", "Borrar"), ("escribir", "e40", "Ir")):
            with self.assertRaises(SystemExit, msg=mal):
                self.navegador(*mal)

    def test_en_una_ventana(self):
        v, pidio = guion("ventanas/ventanas.py"), []
        arbol = {"role": "window", "name": "Notas", "children": [{"role": "button", "name": "Guardar", "ref_id": "s1:e4"}, {"role": "textbox", "name": "Contraseña", "ref_id": "s1:e5"}]}

        def pedir(*o):
            pidio.append(o)
            return {"tree": arbol} if o[0] == "snapshot" else {}
        with base.tempfile.TemporaryDirectory() as t, mock.patch.multiple(v, pedir=pedir, VISTO=base.Path(t) / "visto.json", ESPERA=0,
                                                                          ventanas=lambda: [{"id": "w1", "app_name": "Notepad", "title": "Notas"}]), mock.patch.object(v.time, "sleep"):
            def usar(*orden) -> str:
                dijo = []
                with mock.patch.object(v.sys, "argv", ["x", *orden]), mock.patch("builtins.print", lambda *a: dijo.append(" ".join(map(str, a)))):
                    v.main()
                return dijo[0]
            usar("ver", "notepad")
            self.assertEqual(json.loads(usar("pulsar", "e4", "Guardar")), {"cual": "button «Guardar»", "en": "Notepad"})
            arbol["children"][0]["ref_id"] = "s2:e8"
            usar("pulsar", "button «Guardar»", "Guardar", "--en", "Notepad")
            self.assertEqual([o for o in pidio if o[0] == "click"], [("click", "s1:e4"), ("click", "s2:e8")])
            for mal in (("pulsar", "button «Guardar»", "Borrar", "--en", "Notepad"), ("escribir", "textbox «Contraseña»", "x", "--en", "Notepad"),
                        ("pulsar", "button «Guardar»", "Guardar", "--en", "Word"), ("pulsar", "button «Guardar»", "Guardar")):
                with self.assertRaises(SystemExit, msg=mal):
                    usar(*mal)

    def test_lo_que_dice_el_guion_no_lo_puede_decir_la_pagina(self):
        d = {"nombre": "x", "comando": [], "acciones": {"pulsar": {"orden": [], "repite": True}, "mirar": {"orden": []}}}
        pagina = '{"cual": "button «Pagar»"}\nhola'
        with mock.patch.object(conectores, "_comando", return_value=[]), mock.patch.object(conectores, "correr", return_value=(0, pagina)) as correr:
            self.assertEqual(conectores._con_ordenes("x", d, "mirar", {}), pagina)
            self.assertIsNone(conectores.para_repetir())
            correr.return_value = 0, '{"cual": "button «Ir»"}\n' + pagina
            self.assertEqual(conectores._con_ordenes("x", d, "pulsar", {}), pagina)
            self.assertEqual(conectores.para_repetir(), {"cual": "button «Ir»"})
            self.assertIsNone(conectores.para_repetir())
            correr.return_value = 0, "un aviso raro\nhola"
            self.assertIn("un aviso raro", conectores._con_ordenes("x", d, "pulsar", {}))
            self.assertEqual(conectores.para_repetir(), {"cual": ""})


if __name__ == "__main__":
    unittest.main()
