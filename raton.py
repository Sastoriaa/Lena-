"""El mouse y los atajos de teclado: encuentra botones y enlaces por su nombre, o por un punto de la última captura."""

import contextlib
import re
import threading
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import NamedTuple

import bordes
import detras
import escritorio
import mano
import sistema
from botones import cosas, escrito, marcado as _marcado, nombre_en as _nombre_en, pulsar as _activar  # noqa: F401
from comun import Rechazada, frente, normalizar, programa, traer_al_frente
from conexiones import SI as _SI
from cosas import CAMPO, PULSABLES, Cosa  # noqa: F401
from mano import CONSOLAS, TECLAS, debajo as _debajo, pulsar  # noqa: F401
from trabajos import en_el_portapapeles
from ventanas import propia as _propia
from vuelta import anotar as _anotar


class NoEsta(Rechazada):
    pass


def clic_en(c: Cosa) -> None:
    """Le da con el mouse y lo devuelve a donde estaba."""
    antes = mano.cursor()
    with _sin_estorbar((c.x, c.y)):
        mano.poner(c.x, c.y)
        _boton()
        time.sleep(0.05)
    mano.poner(*antes)


_SUELTO = re.compile(r"\d+|\b\w\b")  # números, y letras como la de «opción B»


def _parecido(buscado: str, nombre: str) -> float:
    nombre = normalizar(nombre)
    if nombre == buscado:
        return 3
    if re.search(rf"(?<!\w){re.escape(buscado)}(?!\w)", nombre):
        return 2 if nombre.startswith(buscado) else 1.5
    if _SUELTO.findall(buscado) != _SUELTO.findall(nombre):  # «página 2» se parece mucho a «página 3», y no es
        return 0
    return r if len(nombre) < 60 and (r := SequenceMatcher(None, buscado, nombre).ratio()) >= 0.84 else 0


def elegir(cosas: list[Cosa], donde: str) -> Cosa:
    """La que se llama así. Entre iguales, la que se puede pulsar."""
    buscado = normalizar(donde)
    puntos = [(_parecido(buscado, c.nombre), c.tipo in PULSABLES, c) for c in cosas]
    mejor = max((p[:2] for p in puntos), default=(0, False))
    if not mejor[0]:
        raise NoEsta(donde)
    iguales = [c for *nota, c in puntos if tuple(nota) == mejor]
    if len({(c.x // 12, c.y // 12) for c in iguales}) > 1:
        raise Rechazada(f"Hay {len(iguales)} cosas que se llaman «{donde}». Mira la pantalla con ver_pantalla y señala el punto con x, y.")
    return iguales[0]


# ---------- A qué se le va a dar ----------

class Blanco(NamedTuple):
    x: int
    y: int
    nombre: str
    rotulo: str  # lo que el programa dice que hay justo ahí; vacío si no lo dice
    ventana: int
    cosa: tuple[int, Cosa] | None = None  # si se encontró por su nombre: así se le puede dar sin mover el mouse


LADOS = {"izquierda": (-200, 0), "derecha": (200, 0), "arriba": (0, -200), "abajo": (0, 200)}
en_uso = threading.Event()  # mientras tanto, los clics atraviesan a Lena: ver lena.py
_previsto: tuple[dict, list[Blanco], float] | None = None  # lo que se comprobó al decidir si se preguntaba


@contextlib.contextmanager
def _sin_estorbar(*puntos: tuple[int, int]):
    """Ella misma no cuenta: si está encima, el clic le llega a lo de detrás, y nunca a sus propios botones."""
    en_uso.set()
    try:
        limite = time.monotonic() + 1
        while any(_propia(_debajo(*p)) for p in puntos):
            if time.monotonic() > limite:
                raise Rechazada("Estoy tapando ese punto. Pídele que me mueva.")
            time.sleep(0.02)
        yield
    finally:
        en_uso.clear()


def _de_la_captura(x: int, y: int) -> tuple[int, int]:
    vista = escritorio.ultima_vista
    if not vista or time.monotonic() - vista.cuando > 120:
        raise Rechazada("Mira primero la pantalla con ver_pantalla: x, y se miden sobre esa imagen.")
    if not (0 <= x < vista.ancho and 0 <= y < vista.alto):
        raise Rechazada(f"Ese punto está fuera de la imagen, que mide {vista.ancho} × {vista.alto}.")
    return vista.x + round((x + 0.5) * vista.escala), vista.y + round((y + 0.5) * vista.escala)


def _hallar(donde: str, ventana: int, tapada: bool = False) -> tuple[int, Cosa]:
    for ultimo in (False, True):
        vistas = 0
        for v in bordes.con_sus_menus(ventana):
            halladas = cosas(v, tapada)
            vistas += len(halladas)
            with contextlib.suppress(NoEsta):
                return v, elegir(halladas, donde)
        if ultimo or vistas > 25:
            raise NoEsta(f"No veo «{donde}» en esa ventana." if tapada else
                         f"No veo «{donde}» en la ventana de delante. Mira la pantalla con ver_pantalla y señala el punto con x, y.")
        time.sleep(0.7)  # los navegadores no preparan los nombres hasta que alguien los pide


def esta_a_la_vista(donde: str, ventana: int | None = None) -> None:
    """Falla con NoEsta si todavía no se ve ahí."""
    suya = escritorio.del_usuario()
    _hallar(donde, ventana or suya, bool(ventana) and ventana != suya)


def _buscar(donde: str) -> tuple[int, int, str, tuple[int, Cosa]]:
    ventana = escritorio.del_usuario()
    v, c = _hallar(donde, ventana)
    if frente() != ventana and _debajo(c.x, c.y) not in (v, 0):
        traer_al_frente(ventana)  # le estaba escribiendo a Lena, y otra cosa la tapa
        time.sleep(0.2)
    return c.x, c.y, c.nombre, (v, c)


def _la_de_atras(a: dict) -> int:
    """La ventana que nombró, si no es la que está usando. 0 si es esa."""
    if not a.get("ventana", "").strip():
        return 0
    v, titulo, _ = escritorio.elegir(a["ventana"])
    if v == escritorio.del_usuario():
        return 0
    if bordes.juego(v):
        raise Rechazada("En los juegos no uso el mouse ni el teclado: el antitrampas podría sancionar la cuenta.")
    if a["accion"] != "clic" or not a["donde"].strip():
        raise Rechazada("En una ventana que está detrás solo puedo dar clic a algo por su nombre. Para lo demás, tráela al frente primero.")
    return v


def fuera_de_juegos() -> int:
    ventana = escritorio.del_usuario()
    if bordes.juego(ventana):
        raise Rechazada("En los juegos no uso el mouse ni el teclado: el antitrampas podría sancionar la cuenta.")
    return ventana


def senalar(a: dict) -> list[Blanco]:
    """Los puntos de la orden: el del clic, y al arrastrar también a dónde llega."""
    if v := _la_de_atras(a):
        suya, c = _hallar(a["donde"].strip(), v, True)
        return [Blanco(-1, -1, c.nombre, "", v, (suya, c))]
    puntos, cosa = [], None
    if a["x"] >= 0 and a["y"] >= 0:
        puntos.append((*_de_la_captura(a["x"], a["y"]), ""))
    elif a["donde"].strip():
        *punto, cosa = _buscar(a["donde"].strip())
        puntos.append(tuple(punto))
    else:
        puntos.append((*mano.cursor(), ""))
    if a["accion"] == "arrastrar":
        puntos.append((*_de_la_captura(a["hasta_x"], a["hasta_y"]), ""))
    with _sin_estorbar(*(p[:2] for p in puntos)):
        rotulos = [_nombre_en(x, y) for x, y, _ in puntos]
        return [Blanco(x, y, nombre or r, r, _debajo(x, y), cosa) for (x, y, nombre), r in zip(puntos, rotulos)]


# ---------- Qué clics se preguntan ----------

_PAGO = re.compile(r"\b(?:compr(?:ar?|o)|pag(?:ar?|o)|pay|buy|purchase|checkout|(?:place|realizar|hacer|finalizar|confirmar) (?:el |tu |your )?"
                   r"(?:order|pedido|compra)|suscrib\w+|subscribe|paypal|donar?|donate|transferir|transfer|recargar saldo|apostar)\b")
# «Aceptar», «Sí» y «OK» no están: son el segundo paso de lo que acaba de ordenar.
# Cada grupo es una misma cosa dicha de varias formas: si la ordenó con cualquiera, no se le pregunta.
_SERIOS = [re.compile(rf"\b(?:{g})") for g in (
    r"envi|mand[aeo]|send\b", r"public|post\b|publish|tuit", r"compart|share\b",
    r"elimin|borr|delete|remove\b|quit[ae]|vaci|empty\b|papelera|recycle bin|trash", r"desinstal|uninstall", r"instal",
    r"permit|allow\b|autoriz|authorize", r"confirm", r"firmar?\b", r"restablec|reset\b|formate",
    r"cerrar? sesion|cierra (?:la |mi )?sesion|log ?out|sign ?out")]


def por_que_preguntar(nombres: list[str], dicho: list[str]) -> str:
    """El nombre del botón delicado que no pidió con sus palabras. Pagar se pregunta siempre."""
    frases = [normalizar(f) for f in dicho]
    ordenado = " ".join(frases if frases and _SI.match(frases[-1]) else frases[-1:]).strip(" .!¡")  # un «dale» aprueba lo anterior
    for nombre in nombres:
        n = re.sub(r"[^\w\s]+", " ", normalizar(nombre)).strip()
        if not n or len(n.split()) > 6:  # un titular que habla de borrar o comprar no es un botón
            continue
        if _PAGO.search(n) or any(g.search(n) and not g.search(ordenado) for g in _SERIOS):
            return nombre
    return ""


al_senalar = lambda x, y: None  # la ventana de Lena lo reemplaza: ella mira hacia ahí, lo apunta con la mano y lo encierra en un círculo


CLICS = {"clic": "Hacer clic", "doble_clic": "Hacer doble clic", "clic_derecho": "Hacer clic derecho", "arrastrar": "Arrastrar"}


def permiso(a: dict, dicho: list[str]) -> dict | None:
    global _previsto
    _previsto = None
    if a["accion"] not in CLICS:
        return None
    fuera_de_juegos()
    blancos = senalar(a)
    _previsto = dict(a), blancos, time.monotonic()
    if a["accion"] == "clic_derecho":  # solo abre un menú
        return None
    delicado = por_que_preguntar([*(n for b in blancos for n in (b.nombre, b.rotulo)), a["donde"]], dicho)
    return {"titulo": CLICS[a["accion"]], "motivo": f"En {programa(blancos[0].ventana) or 'la pantalla'}",
            "detalle": f"«{delicado}»"} if delicado else None


# ---------- Mover y pulsar ----------

def _llevar(x: int, y: int) -> None:
    """Lo desliza, para que se vea a dónde va. Si la persona lo mueve a la vez, se lo deja."""
    x0, y0 = mano.cursor()
    pasos = max(1, min(45, int(((x - x0) ** 2 + (y - y0) ** 2) ** 0.5 / 14)))
    antes = x0, y0
    for i in range(1, pasos + 1):
        ahora = mano.cursor()
        if abs(ahora[0] - antes[0]) + abs(ahora[1] - antes[1]) > 8:
            raise Rechazada("Quien te habla movió el mouse a la vez, así que se lo dejé.")
        f = i / pasos
        f = f * f * (3 - 2 * f)
        mano.poner(round(x0 + (x - x0) * f), round(y0 + (y - y0) * f))
        antes = mano.cursor()
        time.sleep(0.008)
    if abs(antes[0] - x) + abs(antes[1] - y) > 4:
        raise Rechazada("Ese punto queda fuera de la pantalla, o el sistema no deja mover el mouse ahora.")


def _boton(derecho: bool = False) -> None:
    mano.apretar(derecho)
    time.sleep(0.03)
    mano.soltar(derecho)


def _por_detras(b: Blanco) -> None:
    """A una ventana que no está delante. Si por eso se quiere poner delante, no se la deja."""
    hecho = []
    detras.sin_tapar(lambda: hecho.append(_activar(*b.cosa, True)), 0, 1.5)
    if not hecho[0]:
        raise Rechazada(f"«{b.nombre}» solo responde al mouse, y esa ventana está detrás. Tráela al frente con controlar_ventana y vuelve a intentarlo.")


def usar_raton(accion: str, donde: str, x: int, y: int, hasta_x: int, hasta_y: int, ventana: str = "") -> str:
    global _previsto
    a = {"accion": accion, "donde": donde, "x": x, "y": y, "hasta_x": hasta_x, "hasta_y": hasta_y, "ventana": ventana}
    previsto, _previsto = _previsto, None
    fuera_de_juegos()
    lado = normalizar(donde)
    if accion == "mover" and x < 0 and (lado in LADOS or lado == "centro"):
        ancho, alto = mano.pantalla()
        cx, cy = mano.cursor()
        dx, dy = LADOS.get(lado, (0, 0))
        _llevar(*((ancho // 2, alto // 2) if lado == "centro" else (min(max(cx + dx, 0), ancho - 1), min(max(cy + dy, 0), alto - 1))))
        return "Moví el mouse."
    blancos = previsto[1] if previsto and previsto[0] == a else senalar(a)
    b = blancos[0]
    if accion == "senalar":
        al_senalar(b.x, b.y)
        return f"Le estás señalando «{b.nombre}» en la pantalla." if b.nombre else "Se lo estás señalando en la pantalla."
    if b.x < 0 and b.cosa:
        from mensajes import CUENTALO  # allá se usa este módulo
        _por_detras(b)
        return f"Listo, en «{b.nombre}», sin traer la ventana." + CUENTALO
    if accion == "clic" and b.cosa and _activar(*b.cosa):  # el mouse se queda donde lo tiene
        return f"Listo, en «{b.nombre}»."
    with _sin_estorbar(*((p.x, p.y) for p in blancos)):
        espero = previsto and time.monotonic() - previsto[2] > 1.5  # mientras daba permiso pudo cambiar lo que hay ahí
        if accion in CLICS and any(_debajo(p.x, p.y) != p.ventana or espero and _nombre_en(p.x, p.y) != p.rotulo for p in blancos):
            raise Rechazada("Eso cambió en la pantalla y no hice clic. Vuelve a mirar antes de intentarlo.")
        if accion.startswith("rueda") and not donde and x < 0:
            suya = escritorio.del_usuario()
            if b.ventana != suya and (m := bordes.marco(suya)):  # el cursor quedó fuera de lo que está usando
                b = b._replace(x=int(m.izquierda + m.derecha) // 2, y=int(m.arriba + m.abajo) // 2)
        _llevar(b.x, b.y)
        time.sleep(0.05)
        if accion in ("clic", "doble_clic"):
            for _ in range(2 if accion == "doble_clic" else 1):
                _boton()
                time.sleep(0.06)
        elif accion == "clic_derecho":
            _boton(derecho=True)
        elif accion.startswith("rueda"):
            for _ in range(5):
                mano.rueda(accion == "rueda_abajo")
                time.sleep(0.03)
        elif accion == "arrastrar":
            mano.apretar()
            try:
                time.sleep(0.15)
                _llevar(blancos[1].x, blancos[1].y)
                time.sleep(0.15)
            finally:  # que nunca quede pulsado
                mano.soltar()
        time.sleep(0.1)  # que el clic llegue antes de que ella vuelva a ocupar su sitio
    return "Moví el mouse." if accion == "mover" else f"Listo, en «{b.nombre}»." if b.nombre else "Listo."


# ---------- Lo que tiene seleccionado ----------

def leer_seleccion() -> str:
    """«Explícame esto»: lo que marcó, sin que lo copie. Donde el programa no lo dice, se copia y se devuelve lo que tenía copiado."""
    ventana = fuera_de_juegos()
    exe, delante = programa(ventana), frente() == ventana
    texto = _marcado(ventana, delante)
    if not texto and delante and exe not in CONSOLAS and exe not in sistema.EXPLORADOR:  # en una consola, Ctrl+C corta lo que esté corriendo
        texto = sistema.lo_que_copie(lambda: pulsar("copiar"))
    if not texto:
        raise Rechazada("No tiene ningún texto marcado. Si habla de lo que está viendo, léelo con navegador o míralo con ver_pantalla.")
    return texto[:20_000]


# ---------- Atajos de teclado ----------


def _a_la_ventana() -> int:
    """Pasa a la ventana que está usando, si le estaba escribiendo a Lena."""
    ventana = fuera_de_juegos()
    if frente() != ventana:  # le estaba escribiendo a Lena
        traer_al_frente(ventana)
        time.sleep(0.2)
        if frente() != ventana:
            raise Rechazada("No pude pasar a esa ventana.")
    return ventana


def atajo_teclado(atajo: str) -> str:
    if atajo == "pegar" and programa(escritorio.del_usuario()) in CONSOLAS:
        raise Rechazada("En una consola no pego, porque podría ejecutar un comando.")
    _a_la_ventana()
    pulsar(atajo)
    if atajo == "pestaña_cerrar":
        _anotar("cerrar esa pestaña", lambda: atajo_teclado("pestaña_recuperar") and "")
    return "Listo."


def pegar_archivos(rutas: list[Path]) -> str:
    """Como copiarlos en el Explorador y pegarlos en el chat o la página que tiene delante."""
    if programa(escritorio.del_usuario()) in CONSOLAS:
        raise Rechazada("En una consola no se pueden pegar archivos.")
    with en_el_portapapeles(rutas):
        ventana = _a_la_ventana()
        pulsar("pegar")
        time.sleep(1.5)  # que el programa alcance a leerlos antes de devolver lo que había copiado
    return f"Pegué {len(rutas)} en {programa(ventana)}." if len(rutas) > 1 else f"Pegué {rutas[0].name} en {programa(ventana)}."
