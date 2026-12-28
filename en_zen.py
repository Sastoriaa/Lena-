"""La página que tiene abierta en el navegador: leerla, y encontrar una pestaña. Solo cuando lo pide, y sin mover el mouse."""

import re
import time
from difflib import SequenceMatcher
from urllib.parse import unquote, urlsplit

import botones
import escritorio
import ventanas
from comun import Rechazada, normalizar, programa

NAVEGADORES = {"zen", "zen-bin", "firefox", "msedge", "chrome", "brave", "vivaldi", "opera"}
MAXIMO = 30_000  # letras de una página que se leen de una vez
PLAZO = 6
_PROHIBIDO = re.compile(r"(?:^|\.)uptodate\.com$")  # sus condiciones no dejan que lo lea una IA


def _es(programa_: str) -> bool:
    return programa_.removesuffix(".exe") in NAVEGADORES


def _abiertos() -> list[int]:
    """Primero el que está usando; después, de delante hacia atrás."""
    delante = escritorio.del_usuario()
    otros = [v for v, _, p in ventanas.listar() if _es(p) and v != delante and not ventanas.minimizada(v)]
    todos = [delante, *otros] if _es(programa(delante)) else otros
    if not todos:
        raise Rechazada("No tiene el navegador abierto.")
    return todos


def _pagina(ventana: int) -> tuple[str, str, str]:
    """Una recién abierta tarda en dejarse leer: se espera a que deje de crecer."""
    limite, antes = time.monotonic() + PLAZO, -1
    while True:
        titulo, donde, texto = botones.pagina_web(ventana)
        if texto and len(texto) == antes or time.monotonic() > limite:
            return titulo, donde, texto
        antes = len(texto)
        time.sleep(0.5)


def _lo_que_habla_de(texto: str, buscar: str) -> str:
    """Los párrafos donde sale lo que se busca, con los de al lado."""
    palabras = {p[:6] for p in re.findall(r"\w{3,}", normalizar(buscar))}
    parrafos = texto.split("\n")
    puntos = [sum(p in normalizar(x) for p in palabras) for x in parrafos]
    van, largo = set(), 0
    for i in sorted((i for i, n in enumerate(puntos) if n), key=lambda i: -puntos[i]):
        for j in range(max(0, i - 2), min(len(parrafos), i + 4)):
            if j not in van and largo < MAXIMO // 2:
                van.add(j)
                largo += len(parrafos[j])
    return "\n".join(("" if j - 1 in van or not j else "…\n") + parrafos[j] for j in sorted(van))


def _leer(buscar: str) -> str:
    titulo, donde, texto = _pagina(_abiertos()[0])
    partes = urlsplit(donde)
    if _PROHIBIDO.search(partes.hostname or ""):
        raise Rechazada("UpToDate no se puede leer con una IA: sus condiciones no lo permiten. Que lo lea en pantalla.")
    if partes.scheme == "file" and partes.path.lower().endswith(".pdf"):
        return f"Es un PDF de su PC. Léelo con leer_archivo, que lo da entero: {unquote(partes.path).lstrip('/')}"
    if not texto:
        raise Rechazada("Esa página no se deja leer. Si la abriste detrás y todavía no la ha visto, el navegador no la dibuja hasta que se muestra: "
                        "tráela con controlar_ventana, mostrar_lo_abierto, y vuelve a leerla. Si no es eso, mírala con ver_pantalla.")
    hallado = _lo_que_habla_de(texto, buscar) if buscar.strip() and len(texto) > MAXIMO // 2 else ""
    aviso = "\n\n(Es un PDF: solo llegan las hojas cercanas a la que está viendo.)" if partes.path.lower().endswith(".pdf") else ""
    if not hallado and len(texto) > MAXIMO:
        aviso += f"\n\n(Va hasta aquí: la página tiene {len(texto):,} letras. Para lo demás, dilo en buscar.)".replace(",", ".")
    return f"«{titulo}», {donde}\n\n{hallado or texto[:MAXIMO]}{aviso}"


def _todas() -> list[tuple[int, str, bool]]:
    return [(v, nombre, viendo) for v in _abiertos() for nombre, viendo in botones.pestanas(v)]


def _ir_a(cual: str) -> str:
    buscado, hay = normalizar(cual), _todas()

    def parecido(nombre: str) -> float:
        n = normalizar(nombre)
        if buscado in n:
            return 2
        palabras = re.findall(r"\d+|\w{3,}", buscado)
        return sum(max((p == q if p.isdigit() else SequenceMatcher(None, p, q).ratio() for q in re.findall(r"\w+", n)), default=0) >= 0.8 for p in palabras) / (len(palabras) or 1)

    mejor = max(hay, key=lambda p: parecido(p[1]), default=None)
    if not mejor or parecido(mejor[1]) < 0.5:
        raise Rechazada(f"No hay ninguna pestaña así. Están: {' | '.join(n[:60] for _, n, _ in hay) or 'ninguna que se pueda ver'}.")
    if not mejor[2] and not botones.ir_a_pestana(mejor[0], mejor[1]):
        raise Rechazada("No pude pasar a esa pestaña.")
    escritorio.al_frente(mejor[0])
    return f"Pasé a «{mejor[1]}»."


def navegador(accion: str, buscar: str) -> str:
    if accion == "leer":
        return _leer(buscar)
    if accion == "ir_a_pestana":
        return _ir_a(buscar)
    return "\n".join(f"- {n}{' (la que se ve)' if viendo else ''}" for _, n, viendo in _todas()) or "No alcanzo a ver sus pestañas."
