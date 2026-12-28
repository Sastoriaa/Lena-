"""Zotero por órdenes, sin salir del PC salvo para buscar los datos de un DOI o un PMID.

    zotero.py buscar <texto> | citar <clave>… [--estilo vancouver] | agregar <DOI o PMID> | abrir
"""

import argparse
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

PROGRAMA = Path.home() / ".lena/programas/Zotero/Zotero_win-x64/zotero.exe"
AQUI = "http://127.0.0.1:23119"
PERMISO = "extensions.zotero.httpServer.localAPI.enabled"


def pedir(url: str, datos: bytes | None = None, segundos: int = 30, **cabeceras: str) -> bytes:
    p = urllib.request.Request(url, datos, {"User-Agent": "lector-de-citas/1.0", "X-Zotero-Connector-API-Version": "3", **cabeceras})
    with urllib.request.urlopen(p, timeout=segundos) as r:
        return r.read()


def andando() -> bool:
    try:
        pedir(f"{AQUI}/connector/ping", segundos=2)
        return True
    except OSError:
        return False


def se_deja_leer() -> bool:
    try:
        pedir(f"{AQUI}/api/users/0/items/top?limit=1", **{"Zotero-API-Version": "3"})
        return True
    except urllib.error.HTTPError as e:
        return e.code != 403


def permitir() -> bool:
    """Enciende en Zotero que los programas de este mismo PC lean su biblioteca. Nada queda abierto hacia internet."""
    perfiles = [p for p in Path(os.environ["APPDATA"], "Zotero/Zotero/Profiles").glob("*") if p.is_dir()]
    nuevos = [p / "user.js" for p in perfiles if not (p / "user.js").exists()]
    for p in nuevos:
        p.write_text(f'user_pref("{PERMISO}", true);\n', encoding="utf-8")
    return bool(nuevos)


def abrir() -> None:
    if andando():
        return
    permitir()
    _lanzar()
    if not se_deja_leer() and permitir():  # la primera vez de todas: su carpeta apenas existe ahora
        subprocess.run(["taskkill", "/IM", "zotero.exe"], capture_output=True, creationflags=0x08000000)
        for _ in range(40):
            time.sleep(0.5)
            if not andando():
                break
        time.sleep(2)
        _lanzar()


def _lanzar() -> None:
    subprocess.Popen([PROGRAMA], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    for _ in range(60):
        time.sleep(0.5)
        if andando():
            return time.sleep(1)
    sys.exit("Zotero no terminó de abrir.")


def biblioteca(ruta: str, **datos: str) -> list | dict:
    url = f"{AQUI}/api/users/0/{ruta}?{urllib.parse.urlencode(datos)}"
    try:
        try:
            return json.loads(pedir(url, **{"Zotero-API-Version": "3"}))
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise
            time.sleep(4)  # recién abierto todavía no tiene listos los estilos de cita
            return json.loads(pedir(url, **{"Zotero-API-Version": "3"}))
    except urllib.error.HTTPError as e:
        sys.exit("Zotero no deja leer la biblioteca: en sus ajustes, Avanzado, hay que permitir que otras aplicaciones del equipo se comuniquen con él." if e.code == 403
                 else f"Zotero respondió {e.code}.")


def corto(x: dict) -> str:
    d, m = x["data"], x.get("meta", {})
    return f"[{x['key']}] {m.get('creatorSummary', 'sin autor')}, {(m.get('parsedDate') or d.get('date') or 's. f.')[:4]}. {d.get('title', '')}"


def buscar(texto: str) -> None:
    hay = biblioteca("items/top", q=texto, limit="25", sort="dateModified")
    print("\n".join(map(corto, hay)) or "No hay nada con eso en su biblioteca.")


def citar(claves: list[str], estilo: str) -> None:
    for clave in claves:
        x = biblioteca(f"items/{clave}", include="bib", style=estilo)
        print(" ".join(html.unescape(re.sub(r"<[^>]+>", " ", x["bib"])).split()))


def agregar(cual: str) -> None:
    cual = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:|pmid:?)\s*", "", cual.strip(), flags=re.I)
    try:
        if re.fullmatch(r"10\.\d{4,9}/\S+", cual):  # PubMed trae la ficha más completa; lo que no esté ahí, por el DOI
            hay = json.loads(pedir("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + urllib.parse.urlencode({"db": "pubmed", "retmode": "json", "term": f"{cual}[doi]"})))
            suyos = hay["esearchresult"].get("idlist", [])
            cual = suyos[0] if len(suyos) == 1 else cual
        if re.fullmatch(r"\d{5,9}", cual):
            ficha = pedir(f"https://pmc.ncbi.nlm.nih.gov/api/ctxp/v1/pubmed/?format=ris&id={cual}")
            ficha = b"\n".join(x for x in ficha.splitlines() if not re.match(rb"(?:DB|DP|AN|CY|PP)  - ", x))  # ensucian la cita
        elif cual.startswith("10."):
            ficha = pedir(f"https://doi.org/{urllib.parse.quote(cual)}", Accept="application/x-bibtex")
        else:
            sys.exit("Eso no es un DOI ni un PMID.")
    except OSError as e:
        sys.exit(f"No encontré los datos de {cual}: {e}")
    abrir()
    puestos = json.loads(pedir(f"{AQUI}/connector/import?session={uuid.uuid4().hex}", ficha, **{"Content-Type": "text/plain; charset=utf-8"}))
    print("Agregado: " + "; ".join(x.get("title") or "sin título" for x in puestos))


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="orden", required=True)
    sub.add_parser("abrir")
    sub.add_parser("buscar").add_argument("texto")
    sub.add_parser("agregar").add_argument("cual")
    c = sub.add_parser("citar")
    c.add_argument("claves", nargs="+")
    c.add_argument("--estilo", default="vancouver")
    a = p.parse_args()
    if a.orden == "agregar":
        return agregar(a.cual)
    abrir()
    if a.orden == "buscar":
        buscar(a.texto)
    elif a.orden == "citar":
        citar([x for c in a.claves for x in re.findall(r"[A-Z0-9]{8}", c)], a.estilo)
    else:
        print("Zotero está abierto.")


if __name__ == "__main__":
    main()
