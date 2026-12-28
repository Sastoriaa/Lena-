"""Dibuja un esquema escrito en Mermaid y lo deja como página en Documentos: diagrama.py <título> <código> [--sin-abrir]"""

import html
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DIBUJA = Path.home() / ".lena/programas/mermaid/mermaid.min.js"
CLASES = ("flowchart", "graph", "mindmap", "timeline", "sequenceDiagram", "stateDiagram", "classDiagram", "erDiagram", "gantt", "pie", "quadrantChart", "sankey", "xychart", "journey")
PAGINA = """<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8"><title>@titulo@</title>
<style>
  body { margin: 0; padding: 32px; background: #fff; color: #1b1b24; font: 16px/1.5 "Segoe UI", sans-serif; }
  header { display: flex; gap: 12px; align-items: baseline; justify-content: space-between; max-width: 1400px; margin: 0 auto 24px; }
  h1 { font-size: 24px; font-weight: 600; margin: 0; }
  button { font: inherit; padding: 6px 14px; border: 1px solid #c9c9d4; border-radius: 8px; background: #fff; cursor: pointer; }
  button:hover { background: #f2f2f7; }
  #dibujo { max-width: 1400px; margin: auto; text-align: center; }
  #dibujo svg { max-width: 100%; height: auto; }
  @media print { button { display: none; } body { padding: 0; } }
</style></head><body>
<header><h1>@titulo@</h1><button onclick="print()">Imprimir o guardar en PDF</button></header>
<div id="dibujo"></div>
<script src="recursos/mermaid.min.js"></script>
<script>
  mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: "neutral", fontFamily: "Segoe UI, sans-serif", flowchart: { curve: "basis", nodeSpacing: 40, rankSpacing: 50 } });
  mermaid.render("esquema", @codigo@).then((r) => { document.getElementById("dibujo").innerHTML = r.svg; document.body.dataset.listo = "si"; })
    .catch((e) => { document.getElementById("dibujo").textContent = "No se pudo dibujar: " + e.message; document.body.dataset.listo = "no"; });
</script></body></html>
"""


def documentos() -> Path:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
        return Path(os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0]))


def main() -> None:
    titulo, codigo = " ".join(sys.argv[1].split())[:90], sys.argv[2].strip()
    codigo = re.sub(r"^```(?:mermaid)?\s*|\s*```$", "", codigo).strip()
    if not codigo.startswith(CLASES):
        sys.exit(f"El código tiene que empezar con una de estas: {', '.join(CLASES)}.")
    carpeta = documentos() / "Esquemas de Lena"
    (carpeta / "recursos").mkdir(parents=True, exist_ok=True)
    if not (carpeta / "recursos" / DIBUJA.name).exists():
        shutil.copy2(DIBUJA, carpeta / "recursos")
    nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", titulo).strip(" .") or "esquema"
    p = carpeta / f"{nombre}.html"
    if p.exists():
        p = carpeta / f"{nombre} {datetime.now():%Y-%m-%d %H%M%S}.html"
    escrito = json.dumps(codigo, ensure_ascii=False).replace("<", "\\u003c")
    p.write_text(PAGINA.replace("@codigo@", escrito).replace("@titulo@", html.escape(titulo)), encoding="utf-8")
    if "--sin-abrir" not in sys.argv:
        zen = Path(os.environ.get("ProgramFiles", ""), "Zen Browser", "zen.exe")
        subprocess.Popen([zen, p.as_uri()]) if zen.is_file() else os.startfile(p)
    print(f"Quedó en {p}")


if __name__ == "__main__":
    main()
