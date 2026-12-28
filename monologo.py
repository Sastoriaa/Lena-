"""Cuándo terminó de hablar, si lleva rato explicando algo: mientras más larga la idea, más largas las pausas para pensar."""

import re

import numpy as np

from comun import normalizar

LARGA = 7.0          # segundos hablando: de aquí en adelante ya no es una orden suelta
TOPE_DE_MAS = 3.0    # lo más que se le suma por haberlo cortado antes
RATO = 30 * 60       # segundos que se acuerda de que lo cortó
MAS_LARGO = 15 * 60  # segundos hablando: por si lo que suena no es una persona

# «Te voy a explicar…»: no hay que contestar hasta que acabe.
AVISA = re.compile(r"\b(?:(?:te|les) (?:voy a|quiero|quisiera|vengo a|tengo que) (?:explicar|contar|hablar|describir|resumir)|(?:voy a|quiero|quisiera) (?:explicarte|contarte|hablarte|describirte|resumirte)"
                   r"|te (?:explico|cuento|describo|resumo)|deja(?:me|que)(?: que)?(?: te)? (?:explic|cont|cuent|habl|termin|acab|describ)\w*|no me (?:interrumpas|cortes|contestes|respondas)"
                   r"|no (?:contestes|respondas|digas nada|hables) (?:hasta|todavia|aun|mientras)|(?:espera|esperate|deja) (?:a )?que (?:yo )?(?:termine|acabe|hable|explique|cuente)|(?:hasta que|cuando) (?:yo )?(?:termine|acabe)"
                   r"|voy a hablar (?:largo|un rato|bastante|mucho)|(?:solo |nada mas )?escucha(?:me)? (?:bien|esto|sin|con atencion|hasta)|pon(?:me)? atencion|presta(?:me)? atencion)\b")
# Con esto le da la palabra. «¿Me entiendes?» y «no sé si me explico» no cuentan: se dicen a mitad de la explicación.
LE_TOCA = re.compile(r"\b(?:que (?:te parece|opinas|piensas|dices|crees|harias|me (?:dices|recomiendas|aconsejas|sugieres|propones))|como (?:lo |la |te )?(?:ves|suena|parece)"
                     r"|(?:ya )?(?:termine|acabe)|dime (?:que|tu|algo)|contestame|respondeme|te toca|ahora si|que hago)(?: \w+){0,6}$"
                     r"|\b(?:eso|esto|ese) (?:es|seria|era|fue) todo(?: por ahora| por hoy| lena| lo que (?:tengo|llevo|queria|tenia|hay)(?: \w+){0,4})?$"
                     r"|^(?:y )?(?:ya|listo|dime|ya esta|bueno ya|nada mas|es todo|eso es)$")

# Si un pedazo empieza así, es la mitad de una frase. Otra palabra con mayúscula puede ser un nombre.
SEGUIDAS = set("y e o u ni que de del a al en con por para pero porque se si no un una unos unas el la los las lo le les su sus mi mis es era fue como cuando donde entonces hasta desde sin".split())


def _solo(texto: str) -> str:
    return " ".join(re.findall(r"\w+", normalizar(texto)))


def avisa(texto: str) -> bool:
    return AVISA.search(_solo(texto)) is not None


def le_toca(texto: str) -> bool:
    return LE_TOCA.search(_solo(texto)) is not None


def paciencia(ultimo: str, segundos: float, aviso: bool, cuenta: bool, a_medias: bool, de_mas: float = 0.0) -> float:
    """Segundos callado que se le dan antes de contestarle, además del de siempre. `cuenta`: están con una de sus historias."""
    if le_toca(ultimo):
        return 0.8 if aviso or segundos >= LARGA else 0.0
    if ultimo.rstrip().endswith("?") and segundos < (LARGA if cuenta else 14) and not aviso:  # una pregunta suelta, aunque sea larga
        return 0.6 if segundos >= LARGA else 0.0
    espera = 7.0 if aviso else 3.5 if segundos >= 30 else 2.5 if segundos >= 11 else 1.3 if segundos >= LARGA else 0.0
    if cuenta and segundos >= 3:
        espera = max(espera + 1, 2.5)
    if not espera:
        return 0.0
    return espera + de_mas + 1.5 * a_medias


class Monologo:
    """Lo que lleva dicho de una misma idea, por pedazos."""

    def __init__(self, nombre: str, inicio: float, ocupada: bool, interrumpio: bool, volumen: float, llevaba: float = 0.0):
        self.nombre, self.inicio, self.ocupada, self.interrumpio, self.volumen = nombre, inicio, ocupada, interrumpio, volumen
        self.llevaba = llevaba     # segundos de lo que venía diciendo antes, si ya se le estaba contestando
        self.segundos = 0.0
        self.vence = self.fin = 0.0
        self.aviso = self.nombrada = False
        self.suya: bool | None = None
        self.versiones: list[str] = []  # del último pedazo
        self.audio = np.zeros(0, np.float32)
        self._dicho = ""
        self._cortado = False      # el último pedazo se partió sin que hubiera hecho una pausa
        self.pedazos = 0

    def sumar(self, texto: str, orden: str | None, versiones: list[str], audio: np.ndarray, segundos: float, fin: float, suya: bool | None, cortado: bool) -> None:
        """`orden` es lo que dijo después de nombrarla, o None si en este pedazo no la nombró."""
        self.nombrada = self.nombrada or orden is not None
        # Si la nombra a mitad de la explicación, lo de antes no se pierde.
        trozo = re.sub(rf"(?i)^\W*(?:oye\W+)?{re.escape(self.nombre)}\b[\s,.:;!]*", "", texto) if self.pedazos or orden is None \
            else texto[texto.rfind(orden):] if orden and orden in texto else orden  # con su punto final
        if self._cortado and trozo:
            self._dicho = self._dicho.rstrip(" .")
            if normalizar(re.match(r"\W*(\w*)", trozo)[1]) in SEGUIDAS:
                trozo = trozo[:1].lower() + trozo[1:]
        self._dicho = f"{self._dicho} {trozo}".strip()
        self._cortado = cortado
        self.aviso = self.aviso or avisa(trozo)
        self.suya = self.suya or suya
        self.versiones, self.audio, self.fin = versiones, audio, fin
        self.segundos += segundos
        self.pedazos += 1

    def texto(self) -> str:
        return self._dicho if not self.nombrada else f"{self.nombre}, {self._dicho}" if self._dicho else self.nombre

    def otras(self) -> list[str]:
        """Las otras formas en que se pudo oír: solo si fue un pedazo, que en una explicación no ayudan."""
        return self.versiones[1:] if self.pedazos == 1 else []
