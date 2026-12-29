"""Pruebas de «prepárame este artículo»: qué recibe, qué rechaza y qué dice cuando una parte falla. Ni Claude ni la voz corren de verdad."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pruebas.test_asistente as base  # deja los datos en una carpeta aparte
import apuntes
import comun
from comun import Rechazada
from pruebas.test_programas import CONECTADOS, guion

ARTICULO = "Early drainage of skin abscesses improved the cure of the patients in this trial. " * 40
DIJO = """# Drenaje temprano: ¿sirve? en adultos con un absceso de la piel que no se ha complicado
Doe J, 2024.
## Lo esencial
- **Cura más**: 91.3% frente a 81.1%.
""" + "- Otro dato del artículo.\n" * 12 + "\n===PARA OÍR===\n" + "Este estudio quiso saber cuándo conviene drenar. " * 40


class Preparar(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        for m in (mock.patch.object(comun, "DATOS", base.FALSOS), mock.patch.object(sys, "argv", ["x", str(CONECTADOS.parent)]), mock.patch.object(sys, "path", [*sys.path])):
            m.start()
            self.addCleanup(m.stop)
        self.e = guion("estudio/estudio.py")
        self.assertTrue(self.e.ESTADO.is_relative_to(base.FALSOS) and apuntes.CARPETA.is_relative_to(base.FALSOS))
        self.e.CARPETA = self.d / "Para estudiar"
        self.addCleanup(base.shutil.rmtree, apuntes.CARPETA, True)
        self.articulo = self.d / "abscess trial.txt"
        self.articulo.write_text(ARTICULO, encoding="utf-8")

    def correr(self, dijo=DIJO, origen=None, audio=True, traduccion=True, **cambia) -> dict:
        async def pedir(texto):
            self.recibio = texto
            return dijo
        pone = {"pedir": pedir, "grabar": mock.Mock(return_value=6), "traducir": mock.Mock(), "TRADUCTOR": Path(sys.executable)} | cambia
        with mock.patch.multiple(self.e, **pone), mock.patch.object(self.e.notas, "la_boveda", return_value=self.boveda), mock.patch.object(self.e.psutil.Process, "nice"):
            self.e.trabajar(origen or self.articulo, audio, traduccion)
        return json.loads((base.FALSOS / "recados/estudio.json").read_text(encoding="utf-8"))
    boveda = None

    def test_deja_todo_en_una_carpeta_y_en_los_apuntes(self):
        r = self.correr()
        carpeta = Path(r["archivo"])
        self.assertEqual(carpeta.parent, self.e.CARPETA)
        self.assertEqual(sorted(p.name for p in carpeta.iterdir()), ["Drenaje temprano ¿sirve en adultos con un absceso de la - resumen.docx", "abscess trial.txt"])
        self.assertIn("el resumen y un audio de 6 minutos.", r["texto"])
        self.assertTrue(any("Drenaje temprano" in x for x in apuntes.lista()))
        self.assertTrue(self.articulo.exists())
        self.assertNotEqual(self.correr()["archivo"], str(carpeta))  # otra vez no reemplaza lo de antes
        self.assertIn("No hay ninguno en camino", self.e.como_va())

    def test_tambien_en_obsidian_si_lo_usa(self):
        self.boveda = self.d / "notas"
        self.assertIn("también está en Obsidian", self.correr()["texto"])
        [nota] = self.boveda.rglob("*.md")
        self.assertIn("91.3%", nota.read_text(encoding="utf-8"))

    def test_si_una_parte_falla_las_demas_quedan(self):
        pdf = self.d / "trial.pdf"
        pdf.write_bytes(b"x")
        with mock.patch.object(self.e.club, "_paginas", return_value=[ARTICULO]):
            r = self.correr(origen=pdf, traducir=mock.Mock(side_effect=Rechazada("se acabó el cupo")))
            self.assertIn("Lo que no pude fue la traducción.", r["texto"])
            self.assertIn("se acabó el cupo", r["contexto"])
            self.assertIn("un audio de 6 minutos y la traducción completa", self.correr(origen=pdf)["texto"])
            traducir, grabar = mock.Mock(), mock.Mock()
            self.correr(origen=pdf, audio=False, traduccion=False, traducir=traducir, grabar=grabar)
            traducir.assert_not_called()
            grabar.assert_not_called()
        self.assertIn("no quedó el guion", self.correr(DIJO.split("===")[0])["contexto"])

    def test_lo_que_ya_esta_en_espanol_no_se_traduce(self):
        traducir = mock.Mock()
        with mock.patch.object(self.e.club, "_paginas", return_value=["El drenaje temprano de los abscesos de la piel mejoró la curación en este estudio. " * 40]):
            self.correr(origen=self.d / "x.pdf" if (self.d / "x.pdf").write_bytes(b"x") else None, traducir=traducir)
        traducir.assert_not_called()

    def test_nunca_con_un_paciente(self):
        self.articulo.write_text("Nombre del paciente: X. Motivo de consulta: dolor. " + ARTICULO, encoding="utf-8")
        with self.assertRaisesRegex(Rechazada, "no salen de este PC"):
            self.e.empezar(str(self.articulo))
        self.articulo.write_text(ARTICULO, encoding="utf-8")
        r = self.correr("[PACIENTE]")
        self.assertIn("identifica a un paciente", r["texto"])
        self.assertFalse(self.e.CARPETA.exists())

    def test_lo_que_no_sirve_lo_dice_de_una(self):
        for nombre, texto, dice in (("a.txt", "corto", "casi no trae texto"), ("a.txt", "palabra " * 60_000, "demasiado largo"), ("a.xlsx", "x", "Puedo preparar")):
            p = self.d / nombre
            p.write_text(texto, encoding="utf-8")
            with self.assertRaisesRegex(Rechazada, dice):
                self.e.empezar(str(p))
        self.assertIn("No pude preparar el artículo. Claude no pudo hacer el resumen.", self.correr("no sé")["texto"])

    def test_no_manda_las_referencias(self):
        self.articulo.write_text(ARTICULO + "\nReferences\n1. Nobody A. 2010.", encoding="utf-8")
        self.correr()
        self.assertNotIn("Nobody", self.recibio)


if __name__ == "__main__":
    unittest.main()
