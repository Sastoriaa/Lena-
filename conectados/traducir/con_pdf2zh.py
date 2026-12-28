"""Corre con el Python que trae PDFMathTranslate: con_pdf2zh.py <pdf> <carpeta> <textos.json> <de> <a> [páginas]

La primera vez apunta en `textos.json` los párrafos que habría que traducir. Cuando ahí ya están traducidos, arma los PDF. Así nada
sale por el traductor que él usa: de eso se encarga `traducir.py`.
"""

import contextlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(sys.executable).parents[1] / "site-packages"))
from pdf2zh import converter, pdf2zh, translator  # noqa: E402

pdf, carpeta, archivo, de, a, *paginas = sys.argv[1:]
archivo = Path(archivo)
hechos = json.loads(archivo.read_text(encoding="utf-8")) if archivo.exists() else None
vistos: dict[str, str] = {}


class DeLena(translator.BaseTranslator):
    name = "google"  # el nombre que él espera; no se usa el servicio

    def __init__(self, lang_in, lang_out, model, ignore_cache=False, **_):
        super().__init__(lang_in, lang_out, model, True)

    def translate(self, text, ignore_cache=False):
        vistos[text] = ""
        return (hechos or {}).get(text) or text


translator.GoogleTranslator = converter.GoogleTranslator = DeLena
dijo = io.StringIO()
with contextlib.redirect_stdout(dijo), contextlib.redirect_stderr(dijo):
    codigo = pdf2zh.main([pdf, "-li", de, "-lo", a, "-s", "google", "-o", carpeta, "-t", "2", *(["-p", paginas[0]] if paginas else [])])
if hechos is None:
    archivo.write_text(json.dumps(vistos, ensure_ascii=False), encoding="utf-8")
if codigo:
    print(dijo.getvalue()[-1500:])
sys.exit(codigo)
