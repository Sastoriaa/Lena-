"""Las palabras que el oído debe esperar: artistas, apps, nombres de los apuntes y lo que va aprendiendo.

Un reconocedor escribe lo más común que suene parecido: «Feid» le suena a «fe» y «Discord» a «disco». Con esta
lista, ante la duda prefiere lo que de verdad se le suele decir a Lena. Todo queda en el PC.
"""

import json
import logging
import re
import threading
from collections import Counter
from pathlib import Path

from comun import DATOS, normalizar  # va antes: es quien sabe dónde está sistema
import gustos  # noqa: I001
import pronuncia
import sistema
import trucos

FIJAS = Path(__file__).with_name("vocabulario.txt")
APRENDIDAS = DATOS / "palabras.json"
MAXIMO = 400  # las más viejas se olvidan
cambios = 0    # cuántas veces ha aprendido algo desde que abrió: el oído mira si tiene que ponerse al día
_candado = threading.Lock()
_por_ahora: list[str] = []  # las que solo importan un rato, como los Pokémon de la partida que juega


_NO_SE_DICE = re.compile(r"(?i)uninstall|desinstal|readme|help|ayuda|manual|documentation|release notes|faqs|website|support|settings|"
                         r"preferences|troubleshooter|tutorial|kernel")


def _limpia(palabra: str) -> str:
    """Sin lo que nadie pronuncia: «Creep (Remastered 2009) [Official Video]» es «Creep»."""
    return re.sub(r"\s*[(\[].*?[)\]]|\s+-\s+.*$", "", palabra).strip(" .,;:¡!¿?«»\"")


def aprendidas() -> list[str]:
    try:
        return [p for p in json.loads(APRENDIDAS.read_text(encoding="utf-8")) if isinstance(p, str)]
    except (OSError, ValueError, TypeError):
        return []


def aprender(*palabras: str) -> list[str]:
    """Las que de verdad son nuevas. Lo último aprendido queda al final."""
    global cambios
    limpias = [q for p in palabras if 2 <= len(q := _limpia(p)) <= 60 and re.search(r"[^\W\d_]{2}", q)]
    with _candado:
        ya = aprendidas()
        nuevas = {normalizar(p) for p in limpias}
        todas = [p for p in ya if normalizar(p) not in nuevas] + list(dict.fromkeys(limpias))
        if todas != ya:
            APRENDIDAS.write_text(json.dumps(todas[-MAXIMO:], ensure_ascii=False, indent=0), encoding="utf-8")
            cambios += 1
        return [p for p in limpias if normalizar(p) not in {normalizar(q) for q in ya}]


def por_ahora(palabras: list[str]) -> None:
    """Las que espera mientras dure algo. Con una lista vacía, las suelta."""
    global cambios, _por_ahora
    limpias = [q for p in palabras if len(q := _limpia(p)) >= 3]
    if limpias != _por_ahora:
        _por_ahora = limpias
        cambios += 1


def ahora() -> list[str]:
    return _por_ahora


def _de_los_apuntes() -> list[str]:
    """Los nombres propios de los apuntes, como Fallot o Kawasaki: los que van con mayúscula en medio de una frase."""
    cuenta, minusculas = Counter(), Counter()
    for f in (DATOS / "apuntes").glob("*.json"):
        try:
            texto = f.read_text(encoding="utf-8")
        except OSError:
            continue
        cuenta.update(re.findall(r"(?<=[a-záéíóúñ,] )[A-ZÁÉÍÓÚ][a-záéíóúüñç]{4,}\b", texto))
        minusculas.update(re.findall(r"\b[a-záéíóúüñç]{5,}\b", texto))
    return [p for p, n in cuenta.most_common(400) if n >= 3 and minusculas[p.lower()] < n / 5][:120]


def todas() -> list[str]:
    fijas = [p.strip() for p in FIJAS.read_text(encoding="utf-8-sig").splitlines() if p.strip() and not p.startswith("#")]
    try:
        # De una app se dice el nombre, no la versión ni «Desinstalar…».
        apps = [re.sub(r"\s+(?:v?\d[\d.]*\b|\().*$", "", _limpia(a)) for a in sistema.aplicaciones()]
    except Exception:
        logging.exception("No pude leer las apps para el oído")
        apps = []
    apps = [a for a in apps if 3 <= len(a) <= 30 and len(a.split()) <= 3 and not _NO_SE_DICE.search(a)]
    try:
        contactos = list(json.loads((DATOS / "contactos.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        contactos = []
    musica = [n for n in gustos.nombres() if 3 <= len(n) <= 40]
    return list({normalizar(p): p for p in [*fijas, *apps, *contactos, *_de_los_apuntes(), *musica, *aprendidas(), *pronuncia.nombres(), *trucos.nombres(), *_por_ahora]}.values())
