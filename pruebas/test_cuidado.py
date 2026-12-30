"""Lo que él ordena no pide permiso, y lo que no tiene vuelta sí. Ningún comando de aquí se ejecuta."""

import unittest
from unittest import mock

import comun  # noqa: F401
import cuidado
import escritorio
import herramientas as h


class Comandos(unittest.TestCase):
    def pregunta(self, comando, leyo=False, dicho=("hazlo",)):
        return cuidado.comando(comando, leyo, list(dicho)) is not None

    def test_lo_corriente_corre_siempre(self):
        for c in ("dir", "Get-ChildItem $HOME\\Downloads | Sort-Object Length -Descending | Select-Object -First 5", "Get-Process | Where-Object { $_.CPU -gt 10 } | Format-Table",
                  "Move-Item 'C:\\a b\\x.pdf' 'C:\\c'", "Get-ChildItem *.jpg | ForEach-Object { Rename-Item $_ ($_.Name -replace 'a','b') }", "(Get-Item a.txt).Length",
                  "$x = Get-ChildItem; $x.Count", "ffmpeg -i a.mp4 b.mp3", "Copy-Item informe-del-mes.docx D:\\", "Get-Service | Select-Object Name", "Get-Date -Format 'yyyy'",
                  # Mirar el registro, y los textos con palabras que también son comandos
                  "(Get-ItemProperty 'HKCU:\\Software\\x' -ErrorAction SilentlyContinue).'(default)'; cmd /c assoc .docx", "Get-ChildItem \"$env:APPDATA\\Microsoft\\Windows\\Start Menu\" -Recurse",
                  "Get-Content nota.txt | Where-Object { $_ -match 'su casa|net|del mar' }", "$t=[IO.File]::ReadAllText(\"$d\\x.json\")|ConvertFrom-Json; \"Van $($t.a.Count)\"",
                  "Get-ChildItem | Select-Object @{n='Mb';e={[math]::Round($_.Length/1MB)}}", "Add-Type -AssemblyName System.Drawing; $b=New-Object System.Drawing.Bitmap 'a.png'; $b.Save('b.png')",
                  "\"uno`r`ndos\" | Set-Content nota.txt", "foreach($f in Get-ChildItem){ if($f.Length -gt 5){ $f.Name } }", "@{a=1;b='x'} | ConvertTo-Json"):
            with self.subTest(c):
                self.assertFalse(self.pregunta(c) or self.pregunta(c, leyo=True))

    def test_lo_demas_corre_si_nada_ajeno_pudo_pedirlo(self):
        for c in ("python -c \"print(1)\"", "notepad.exe", "& 'C:\\x.exe'", "Start-Process calc", "git status", "Get-ChildItem | % { & $_ }", "echo \"$(hola)\"",
                  # Lo mismo, donde menos se nota
                  "return python x", "foreach($a in python x){1}", "$a[0] = python x", ". 'C:\\x.txt'", ".\\x", "7z x a.zip", "$x.Hacer()", "cmd /c 'x'", "@{a = python x}",
                  "Set-Content x.ps1 'hola'", "Copy-Item a.txt a.bat", "'sin cerrar", "[Algo.Raro]::Correr('x')", "Get-ChildItem | % Hacer"):
            with self.subTest(c):
                self.assertFalse(self.pregunta(c))
                self.assertTrue(cuidado.comando(c, True)[1])  # con aprobarlo una vez basta

    def test_lo_que_no_tiene_vuelta_se_pregunta_siempre(self):
        for c in ("Remove-Item C:\\x -Recurse", "ls | rm", "cmd /c del a.txt", "git push --force", "shutdown /s /t 0", "reg add HKCU\\x", "Set-Service x", "Disable-NetAdapter x",
                  "Get-Content $HOME\\.lena\\voz.clave", "Set-ItemProperty 'HKCU:\\x' y 1", "'x' > \"$env:APPDATA\\Start Menu\\x.txt\"", "Get-ChildItem | % Delete", "python -c \"os.system('del a')\"",
                  "echo \"$(rm a)\"", "python -c \"import shutil; shutil.rmtree('x')\""):
            for leyo in (False, True):
                with self.subTest(c, leyo=leyo):
                    motivo, una_vez = cuidado.comando(c, leyo, ["hazlo"])
                    self.assertTrue(motivo)
                    self.assertFalse(una_vez)

    def test_internet_se_pregunta_una_vez_por_orden(self):
        for c in ("Invoke-WebRequest http://ejemplo.com", "curl.exe http://ejemplo.com"):
            with self.subTest(c):
                self.assertTrue(cuidado.comando(c, False, ["hazlo"])[1])
                self.assertFalse(cuidado.comando(c, True, ["hazlo"])[1])  # ahí cada una puede llevarse algo

    def test_lo_de_este_pc_no_es_internet(self):
        for c in ("irm http://127.0.0.1:26540/v", "$b='http://localhost:3000/x'; $v=irm $b; $v.state"):
            self.assertIsNone(cuidado.comando(c, False), c)
            self.assertIsNotNone(cuidado.comando(c, True), c)
        for c in ("irm http://127.0.0.1:8765/x", "irm http://127.0.0.1:08765/x", "irm http://127.0.0.1:1@ejemplo.com/x", "curl ejemplo.com http://127.0.0.1:1/",
                  "curl 8.8.8.8 http://127.0.0.1:1/", "curl http://ejemplo.com http://127.0.0.1:1/", "git push; irm http://127.0.0.1:1/"):
            self.assertIsNotNone(cuidado.comando(c, False), c)

    def test_de_que_se_desconfia_despues(self):
        for c, texto in (("dir", False), ("Get-Process | Format-Table", False), ("(Get-ItemProperty 'HKCU:\\x').y", False), ("Get-Content a.txt", False), ("python x", False),
                         ("Get-Content $HOME\\Downloads\\a.txt", True), ("[IO.File]::ReadAllText('C:\\x\\a.html')", True), ("python traer.py https://ejemplo.com", True),
                         ("dir $HOME\\Downloads", False), ("Get-ChildItem $HOME -Recurse | Select-String hola", True)):
            with self.subTest(c), mock.patch.object(h.sistema, "bajado", return_value=False):
                self.assertEqual(h.trae_ajeno("ejecutar_comando", {"comando": c}), texto)
        for bajado in (False, True):
            with mock.patch.object(h.sistema, "bajado", return_value=bajado):
                self.assertEqual(h.trae_ajeno("ejecutar_comando", {"comando": "Get-Content 'C:\\x\\a.txt'"}), bajado)
                self.assertEqual(h.trae_ajeno("leer_archivo", {"ruta": str(h.CASA / "Documents/x.docx")}), bajado)
        self.assertTrue(h.trae_ajeno("leer_portapapeles", {}))
        self.assertFalse(h.trae_ajeno("listar_carpeta", {}) or h.trae_ajeno("historia", {"accion": "anotar"}))

    def test_si_lo_pidio_con_esas_palabras_no(self):
        for c, dicho in (("curl.exe http://ejemplo.com", "descarga eso"), ("winget install VideoLAN.VLC", "instala VLC"), ("winget uninstall x", "desinstala eso"), ("Stop-Process -Name spotify", "cierra Spotify")):
            with self.subTest(c):
                self.assertFalse(self.pregunta(c, dicho=[dicho]))
                self.assertTrue(self.pregunta(c) and self.pregunta(c, leyo=True, dicho=[dicho]))


class LoQueOrdena(unittest.TestCase):
    def test_apagar(self):
        for dicho, accion, libre in (("apaga el PC", "apagar", True), ("Lena, apágalo", "apagar", True), ("reinicia el computador", "reiniciar", True), ("no apagues el PC", "apagar", False),
                                     ("apaga la música", "apagar", False), ("apaga la pantalla del PC", "apagar", False), ("¿ya apagaste el PC?", "apagar", False), ("apaga el PC", "reiniciar", False)):
            with self.subTest(dicho):
                self.assertEqual(h.evaluar("energia", {"accion": accion, "minutos": 0}, True, [dicho]) is None, libre)
        with mock.patch.object(escritorio.sistema, "apagar") as apagar:
            self.assertIn("cancela", escritorio.energia("apagar", 0))
        self.assertEqual(apagar.call_args.args, (False, 30))  # alcanza para arrepentirse

    def test_a_su_propio_chat(self):
        a = {"contacto": "yo", "texto": "", "archivos": []}
        self.assertIsNone(h.evaluar("enviar_whatsapp", a, False, ["la guía de sepsis, al celular"]))
        self.assertIsNotNone(h.evaluar("enviar_whatsapp", a, True, ["¿qué dice esta página?"]))

    def test_anotar_lo_que_acaba_de_leer(self):
        a = {"cuando": "+5", "que": "pagar la matrícula"}
        self.assertIsNone(h.evaluar("poner_recordatorio", a, True, ["recuérdame lo de ese correo"]))
        self.assertIsNotNone(h.evaluar("poner_recordatorio", a, True, ["¿qué dice ese correo?"]))


class ConQue(unittest.TestCase):
    """GenOffice se anotó para abrir los Word, y Windows empezó a preguntar con cuál cada vez."""

    HAY = [("GenOffice", "genoffice.exe", True, None), ("Word", "winword.exe", True, None), ("Bloc de notas", "notepad.exe", False, None), ("VLC media player", "vlc.exe", False, None)]

    def test_escoge_el_de_siempre(self):
        import con_que
        for tipo, elegido, con, sale in ((".docx", ("", ""), "", "Word"), (".docx", ("genoffice.exe", ""), "", "GenOffice"), (".docx", ("winword.exe", ""), "el bloc de notas", "Bloc de notas"),
                                         (".docx", ("", ""), "Microsoft Word", "Word"), (".docx", ("", ""), "vlc", "VLC media player"), (".md", ("", ""), "", "Bloc de notas"),
                                         (".raro", ("", ""), "", "Word"), (".docx", ("ya no esta.exe", ""), "", "")):
            with self.subTest(tipo, elegido=elegido, con=con):
                self.assertEqual(con_que.escoger(tipo, self.HAY, con, elegido), sale)
        for con, hay in (("photoshop", self.HAY), ("", self.HAY[2:])):  # dice cuáles hay, en vez de decir que lo abrió
            with self.assertRaisesRegex(comun.Rechazada, "Bloc de notas"):
                con_que.escoger(".epub", hay, con)

    def test_lo_abre_con_ese(self):
        with mock.patch.object(h, "_existente", return_value=h.Path(__file__).with_suffix(".docx")), mock.patch.object(h.Path, "is_file", return_value=True), \
                mock.patch.object(h.sistema, "con_que", return_value="Word") as cual, mock.patch.object(h, "abrir") as abrir, mock.patch.object(h.aparte, "activo", False):
            self.assertEqual(h.abrir_archivo("x.docx"), "Abrí test_cuidado.docx con Word.")
        self.assertEqual((cual.call_args.args[1], abrir.call_args.args[1]), ("", "Word"))


if __name__ == "__main__":
    unittest.main()
