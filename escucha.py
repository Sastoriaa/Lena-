"""Convierte la voz en texto dentro del PC, con Cohere Transcribe 2 Nano (450 millones de parámetros, licencia Apache 2.0).

Se le fija el español, y se le inclina hacia las palabras de `vocabulario`: a cada pedazo de palabra que lleva a una
de ellas se le suma un poco. Si de verdad se dijo otra cosa, esa otra cosa gana igual.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from comun import DATOS

CARPETA = DATOS / "modelos/cohere"
SUYA = DATOS / "modelos/cohere-suya"  # el entrenado con su voz, si resultó mejor; ver `entrenar.py`
MUESTRAS = 16_000
FIN = 3
LARGO = 200           # pedazos de palabra: mucho más de lo que cabe en 15 segundos
CAMINOS, LEJOS = 5, 7.0  # versiones de la frase que lleva a la vez, y cuánto puede ir una por detrás de la mejor
PREMIO, ABRIR = 2.5, 4.0  # por cada pedazo de una palabra esperada, si llega a completarla
# Lo que se le dice enseguida de su nombre. «Lena, pon…» suele salir pegado a lo que sigue: «Pomprovenza», «Poncreep».
COMIENZOS = "pon ponme abre ábreme cierra pasa pausa para sigue sube baja busca búscame qué cuál cuánto cómo dime".split()
ENTERA = -1           # marca en el árbol: hasta aquí hay una palabra esperada completa


def cual() -> Path:
    """El oído que se usa."""
    return SUYA if all((SUYA / f).exists() for f in ("encoder_int8h.onnx", "decoder_int8.onnx", "tokenizer.json")) else CARPETA


@dataclass
class Camino:
    dicho: list
    puntos: float = 0.0          # lo que opina el modelo
    premio: float = 0.0          # por palabras esperadas ya completas
    ramas: tuple = ()            # palabras esperadas a medio decir: (rama, premio si se completa)
    memoria: dict | None = None  # lo que el modelo necesita para seguir por aquí
    sigue: np.ndarray | None = None

    def nota(self) -> float:
        return self.puntos + self.premio + max((p for _, p in self.ramas), default=0.0)


def _juntar(a: dict, b: dict) -> dict:
    """Dos árboles de pedazos en uno, sin tocar ninguno: «Pon la canción…» y «Pon La Canción» empiezan igual."""
    return a | b | {p: a[p] + b[p] if p == ENTERA else _juntar(a[p], b[p]) for p in a.keys() & b.keys()}


class Escucha:
    def __init__(self, palabras=(), nombre: str = "Lena", carpeta: Path | None = None, hilos: int = 4):
        import onnx_asr
        import onnxruntime as ort
        from tokenizers import Tokenizer

        def abrir(archivo, hilos):
            opciones = ort.SessionOptions()
            opciones.intra_op_num_threads = hilos
            return ort.InferenceSession(str(archivo), opciones, providers=["CPUExecutionProvider"])

        carpeta = carpeta or cual()
        self._varios = ThreadPoolExecutor(CAMINOS)  # cada versión de la frase, en su hilo
        self._espectro = abrir(Path(onnx_asr.__file__).with_name("preprocessors") / "data/nemo128.onnx", 1)
        self._oir, self._escribir = abrir(carpeta / "encoder_int8h.onnx", hilos), abrir(carpeta / "decoder_int8.onnx", 1)
        self._salidas = [s.name for s in self._escribir.get_outputs()]
        self._letras = Tokenizer.from_file(str(carpeta / "tokenizer.json"))
        self._guia = {i: [self._letras.token_to_id(x) for x in ("▁", "<|startofcontext|>", "<|startoftranscript|>", "<|pnc|>", "<|verbatim|>", f"<|{i}|>")]
                      for i in ("es", "en")}
        self._corta = np.array([self._pieza(i)[:1].isalnum() for i in range(self._letras.get_vocab_size())])  # los que siguen la misma palabra
        self._ya: tuple[dict | None, dict] = None, {}  # de la última frase, lo que ya se calculó
        self.nombre = nombre
        self.esperar(palabras)

    def _pedazos(self, texto: str) -> list[int]:
        return self._letras.encode(texto, add_special_tokens=False).ids

    def esperar(self, palabras) -> None:
        """Cambia las palabras que tiene presentes."""
        raiz: dict = {}
        for p in palabras:
            for forma in {p, p[:1].upper() + p[1:]}:
                rama = raiz
                for pedazo in self._pedazos(forma):
                    rama = rama.setdefault(pedazo, {})
                rama[ENTERA] = True
        self._raiz = raiz
        self._nombre = self._pedazos(self.nombre)
        primeros = [self._pedazos(f) for c in COMIENZOS for f in (c, c.capitalize(), "¿" + c)]
        self._comienzos = {p[0] for p in primeros if len(p) == 1}

    def _avanzar(self, c: Camino, pedazo: int, puntos: float) -> Camino:
        premio, ramas = c.premio, []
        palabra_nueva = pedazo == FIN or not self._pieza(pedazo)[:1].isalnum()
        ganado = max((p for rama, p in c.ramas if ENTERA in rama), default=0.0) if palabra_nueva else 0.0
        for rama, p in (*c.ramas, *([(self._raiz, 0.0)] if palabra_nueva else [])):
            if (sigue := rama.get(pedazo)) is not None:
                ramas.append((sigue, p + PREMIO))
        if ganado and not any(p > ganado for _, p in ramas):  # si sigue hacia una más larga, el premio va en ella
            premio += ganado
        n = len(self._nombre)
        if pedazo in self._comienzos and c.dicho[:n] == self._nombre and len(c.dicho) <= n + 1:
            premio += ABRIR
        return Camino([*c.dicho, pedazo], c.puntos + puntos, premio, tuple(ramas))

    def _pieza(self, pedazo: int) -> str:
        return self._letras.id_to_token(pedazo) or ""

    def rasgos(self, audio: np.ndarray) -> np.ndarray:
        entradas = [e.name for e in self._espectro.get_inputs()]
        x, largo = self._espectro.run(None, {entradas[0]: audio[None].astype(np.float32), entradas[1]: np.array([len(audio)], np.int64)})
        return x[:, :, :int(largo[0])].transpose(0, 2, 1)

    def preparar(self, audio: np.ndarray) -> dict:
        salidas = [s.name for s in self._oir.get_outputs() if s.name.startswith("cross")]
        return dict(zip(salidas, self._oir.run(salidas, {"input_features": self.rasgos(audio)})))

    def _seguir(self, c: Camino, entra: list[int], memoria: dict, oido: dict) -> None:
        r = dict(zip(self._salidas, self._escribir.run(None, {"input_ids": np.array([entra], np.int64), **memoria, **oido})))
        puntos = r["logits"][0, -1]
        puntos = puntos - puntos.max()
        c.sigue = puntos - np.log(np.exp(puntos).sum(dtype=np.float64)).astype(np.float32)
        c.memoria = {"past" + k[7:]: v for k, v in r.items() if k.startswith("present")}

    def _empezar(self, oido: dict, idioma: str) -> Camino:
        c = Camino([])
        self._seguir(c, self._guia[idioma], {f"past_{x}_{i}": np.zeros((1, 4, 0, 128), np.float32) for x in "kv" for i in range(4)}, oido)
        return c

    def _texto(self, dicho: list[int]) -> str:
        return self._letras.decode([p for p in dicho if p != FIN]).strip()

    def leer_rapido(self, oido: dict, idioma: str = "es") -> str:
        """Lo primero que le suena, sin inclinarlo hacia nada."""
        return self._de_corrido(oido, idioma)[0]

    def _de_corrido(self, oido: dict, idioma: str = "es") -> tuple[str, float]:
        """Lo primero que le suena, y qué tan seguro está."""
        return self._terminar(self._empezar(oido, idioma), oido)

    def _terminar(self, c: Camino, oido: dict) -> tuple[str, float]:
        while True:
            pedazo = int(c.sigue.argmax())
            c.puntos += float(c.sigue[pedazo])
            if pedazo == FIN or len(c.dicho) >= LARGO:
                return self._texto(c.dicho), c.puntos
            c.dicho.append(pedazo)
            self._seguir(c, [pedazo], c.memoria, oido)

    def si_empezara(self, oido: dict, comienzo: str) -> tuple[str, float]:
        """Cómo quedaría la frase si empezara así, y cuánto menos probable es eso que lo que se oyó de corrido."""
        texto, puntos = self._terminar(self._empezar_con(oido, comienzo), oido)
        return texto, puntos - self._de_corrido(oido)[1]

    def _empezar_con(self, oido: dict, comienzo: str) -> Camino:
        c = self._empezar(oido, "es")
        for pedazo in self._pedazos(comienzo):
            c.puntos += float(c.sigue[pedazo])
            c.dicho.append(pedazo)
            self._seguir(c, [pedazo], c.memoria, oido)
        return c

    def leer(self, oido: dict, idioma: str = "es", caminos: int = CAMINOS) -> list[str]:
        """Lo que se dijo, de la versión más probable a la menos."""
        vivos, listos = [self._empezar(oido, idioma)], []
        for _ in range(LARGO):
            nuevos = []
            for c in vivos:
                candidatos = set(np.argpartition(-c.sigue, caminos)[:caminos].tolist())
                for rama, _p in (*c.ramas, (self._raiz, 0.0)):  # y lo que lleva a una palabra esperada, si no es un disparate
                    candidatos.update(p for p in rama if p != ENTERA and c.sigue[p] > -LEJOS)
                nuevos += [(self._avanzar(c, p, float(c.sigue[p])), c) for p in candidatos]
            nuevos.sort(key=lambda x: -x[0].nota())
            mejor = max([nuevos[0][0].nota(), *(c.nota() for c in listos)])
            vivos, sigue = [], []
            for c, padre in nuevos[:caminos]:
                if c.nota() < mejor - LEJOS:
                    break
                if c.dicho[-1] == FIN:
                    c.ramas = ()
                    listos.append(c)
                    continue
                vivos.append(c)
                sigue.append((c, c.dicho[-1:], padre.memoria, oido))
            if not vivos or len(listos) >= caminos:
                break
            list(self._varios.map(lambda x: self._seguir(*x), sigue)) if len(sigue) > 1 else self._seguir(*sigue[0])
        orden = sorted(listos or vivos, key=lambda c: -c.nota())
        return list(dict.fromkeys(self._texto(c.dicho) for c in orden))

    # ---------- Escoger entre varias frases ----------

    def arbol(self, comienzos: list[str], partes: list[tuple[str, int, object]], finales: list[list[str]]) -> dict:
        """Todas las frases posibles, con o sin punto: un comienzo, una parte y uno de los finales que le tocan a esa parte.
        `partes`: (texto, qué finales, lo que se devuelve si es esa). Sin espacios en las puntas: el espacio es del pedazo que sigue."""
        punto = self._letras.token_to_id(".")

        def rama(raiz: dict, pedazos: list[int]) -> dict:
            for p in pedazos:
                raiz = raiz.setdefault(p, {})
            return raiz

        colas: list[dict] = [{} for _ in finales]
        for cola, textos in zip(colas, finales):
            for texto in textos:
                fin = rama(cola, self._pedazos(texto))
                fin[FIN] = {}
                rama(fin, [punto, FIN])
        medio, raiz = {}, {}
        for (_, cuales, valor), pedazos in zip(partes, self._letras.encode_batch([p[0] for p in partes], add_special_tokens=False)):
            rama(medio, pedazos.ids).setdefault(ENTERA, []).append((colas[cuales], valor))
        for c in comienzos:
            rama_suya = medio
            for p in reversed(self._pedazos(c)):
                rama_suya = {p: rama_suya}
            raiz = _juntar(raiz, rama_suya)
        return raiz

    def elegir(self, oido: dict, arbol: dict, ancho: int = 20, lejos: float = 14.0) -> tuple[list[tuple[float, object]], int]:
        """Cuáles frases del árbol suenan más a lo que dijo, de más a menos: (cuánto le falta para sonar tan bien como lo que se oyó
        de corrido, su valor). Y cuántos pedazos tiene lo que se oyó. Va descartando por el camino, así que tarda casi lo mismo con
        diez frases que con diez mil."""
        texto, libre = self._de_corrido(oido)
        vivos, listas = [(self._empezar(oido, "es"), arbol, None)], {}
        while vivos:
            nuevos = []
            for c, rama, valor in vivos:
                salidas = [(p, sigue, valor) for p, sigue in rama.items() if p != ENTERA]
                salidas += [(p, sigue, v) for cola, v in rama.get(ENTERA, ()) for p, sigue in cola.items()]
                nuevos += [(c.puntos + float(c.sigue[p]), p, c, sigue, v) for p, sigue, v in salidas]
            nuevos.sort(key=lambda x: -x[0])
            mejor = max([*(n[0] for n in nuevos[:1]), *listas.values()])
            vivos, pasos = [], []
            for puntos, pedazo, c, sigue, valor in nuevos[:ancho]:
                if puntos < mejor - lejos:
                    break
                if pedazo == FIN:
                    listas[valor] = max(puntos, listas.get(valor, puntos))
                    continue
                vivos.append((Camino([*c.dicho, pedazo], puntos), sigue, valor))
                pasos.append((vivos[-1][0], [pedazo], c.memoria, oido))
            list(self._varios.map(lambda x: self._seguir(*x), pasos))
        return sorted(((p - libre, valor) for valor, p in listas.items()), key=lambda x: -x[0]), len(self._pedazos(texto))

    # ---------- Escoger un nombre dentro de la frase ----------

    def lista(self, nombres: list[tuple[str, object]]) -> dict:
        """Los nombres, por pedazos, para `en_su_sitio`. De cada uno, (cómo se dice, lo que se devuelve si es ese)."""
        raiz: dict = {}
        for (_, valor), pedazos in zip(nombres, self._letras.encode_batch([n for n, _ in nombres], add_special_tokens=False)):
            rama = raiz
            for p in pedazos.ids:
                rama = rama.setdefault(p, {})
            rama.setdefault(ENTERA, []).append(valor)
        return raiz

    def en_su_sitio(self, oido: dict, comienzos: list[str], lista: dict, ancho: int = 12, lejos: float = 14.0, cuantos: int = 6) -> list[tuple[float, object, str]]:
        """Cuáles de esos nombres suenan más justo después de uno de esos comienzos, siga lo que siga: «Lena, escríbele a» + ¿quién?
        De más a menos: (cuánto peor suena así la frase entera que como se oyó, el nombre, lo que diría después)."""
        if self._ya[0] is not oido:
            self._ya = oido, {None: self._varios.submit(self._de_corrido, oido)}
        ya, corta = self._ya[1], self._corta
        for c in comienzos:
            if c not in ya:
                ya[c] = self._varios.submit(self._empezar_con, oido, c)
        vivos = [(ya[c].result(), lista) for c in comienzos]
        completos: list[tuple[float, Camino, list]] = []
        while vivos:
            nuevos = []
            for c, rama in vivos:
                if ENTERA in rama:  # el nombre tiene que acabar ahí: «Juan» no es el comienzo de «Juanda»
                    completos.append((c.puntos + float(np.where(corta, -np.inf, c.sigue).max()), c, rama[ENTERA]))
                nuevos += [(c.puntos + float(c.sigue[p]), p, c, sigue) for p, sigue in rama.items() if p != ENTERA]
            nuevos.sort(key=lambda x: -x[0])
            mejor = max([*(n[0] for n in nuevos[:1]), *(x[0] for x in completos)], default=0.0)
            vivos, pasos = [], []
            for puntos, pedazo, c, rama in nuevos[:ancho]:
                if puntos < mejor - lejos:
                    break
                vivos.append((Camino([*c.dicho, pedazo], puntos), rama))
                pasos.append((vivos[-1][0], [pedazo], c.memoria, oido))
            list(self._varios.map(lambda x: self._seguir(*x), pasos))
        completos.sort(key=lambda x: -x[0])

        def entera(x: tuple[float, Camino, list]) -> tuple[float, str]:
            c, van = x[1], len(x[1].dicho)
            pedazo = int(np.where(corta, -np.inf, c.sigue).argmax())
            c = Camino([*c.dicho, pedazo], c.puntos + float(c.sigue[pedazo]), memoria=c.memoria)
            if pedazo == FIN:
                return c.puntos, ""
            self._seguir(c, [pedazo], c.memoria, oido)
            puntos = self._terminar(c, oido)[1]
            return puntos, self._texto(c.dicho[van:])
        mejores: dict = {}
        for (puntos, sigue), (_, _, valores) in zip(self._varios.map(entera, completos[:cuantos]), completos):
            for v in valores:
                mejores[v] = max((puntos, sigue), mejores.get(v, (puntos, sigue)))
        tope = ya[None].result()[1]
        return sorted(((p - tope, v, sigue) for v, (p, sigue) in mejores.items()), key=lambda x: -x[0])
