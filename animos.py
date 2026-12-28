"""El ánimo de cada frase. Claude lo marca entre corchetes, y de ahí salen la cara, los gestos y el tono de voz.

La marca ni se lee ni se ve. Si Claude no la pone, se adivina solo lo evidente.
"""

import re

# Cuándo lo siente (se lo lee Claude), cómo cambia la voz (velocidad y, en %, qué tan aguda) y su marca en inglés:
# con las marcas en español, a veces seguía en español lo que debía decir en inglés.
ANIMOS = {
    "normal": ("datos, órdenes y lo de todos los días: es el de casi siempre", 1, 0, "neutral"),
    "saludo": ("al saludar o despedirte", 1.02, 4, "greeting"),
    "alegre": ("algo salió bien o te gusta", 1.04, 5, "happy"),
    "celebra": ("un logro suyo: pasó un examen, terminó algo difícil", 1.06, 8, "proud"),
    "risa": ("te dio risa algo suyo, que dijo o que le pasó", 1.04, 7, "laughing"),
    "tierna": ("cariño, o ánimo cuando le falta", 0.95, 2, "tender"),
    "timida": ("te dice algo bonito a ti", 0.95, 4, "shy"),
    "picara": ("bromeas, le tomas el pelo o cuentas un chiste", 0.97, -2, "playful"),
    "sorpresa": ("no te lo esperabas", 1.05, 8, "surprised"),
    "triste": ("le pasó algo malo, o tú fallaste", 0.9, -5, "sad"),
    "seria": ("algo delicado, un riesgo o una advertencia", 0.95, -4, "serious"),
    "duda": ("no tienes seguridad de algo", 0.94, 1, "unsure"),
}
_NOMBRES = {a: a for a in ANIMOS} | {ingles: a for a, (*_, ingles) in ANIMOS.items()} | {
    # Otras palabras que se le ocurren para lo mismo.
    "calm": "normal", "hello": "saludo", "feliz": "alegre", "contenta": "alegre", "cheerful": "alegre",
    "excited": "celebra", "celebrate": "celebra", "celebrating": "celebra", "orgullosa": "celebra",
    "laugh": "risa", "funny": "risa", "tierno": "tierna", "warm": "tierna", "timido": "timida", "picaro": "picara",
    "teasing": "picara", "surprise": "sorpresa", "sorprendida": "sorpresa", "sorry": "triste", "serio": "seria",
    "thinking": "duda", "pensativa": "duda",
}


def guia(idioma: str) -> str:
    """Cómo se le explican a Claude."""
    lista = "; ".join(f"[{ingles if idioma == 'en' else a}] {cuando}" for a, (cuando, _, _, ingles) in ANIMOS.items())
    ejemplo = "[happy] I'm so glad it helped." if idioma == "en" else "[alegre] Qué bueno que te sirvió."
    return (f"Empieza cada respuesta con lo que sientes al decirla, en una palabra entre corchetes, como «{ejemplo}» "
            "De ahí salen tu cara, tus gestos y tu voz; la marca no se lee ni se ve, así que las palabras deben bastar sin "
            f"ella. Usa solo estas: {lista}. Que sea lo que sentiría una amiga al oírlo. Si a mitad de la respuesta cambia "
            "lo que sientes, pon otra al comienzo de esa frase; más de dos sobran. Un chiste o un cuento gracioso va entero con "
            f"[{'playful' if idioma == 'en' else 'picara'}]: se cuenta en serio, sin reírte, sin «jaja» y sin anunciarlo, y terminas en el remate. Si respondes solo con un punto, va sin marca.")


_EVIDENTE = (
    ("risa", r"\W*(?:ja(?:ja)+|je(?:je)+|(?:ha){2,}|hehe)\b"),
    ("saludo", r"\W*(?:hola|buen[oa]s (?:d[ií]as|tardes|noches)|hi|hey|hello|good (?:morning|afternoon|evening|night)|bye|chao)\b"),
    ("celebra", r"\W*(?:felicitaciones|felicidades|congrat\w+)\b"),
    ("triste", r"\W*(?:lo siento|qué pena|perd[oó]n|(?:oh,? )?(?:i'm|i’m|so) sorry|sorry)\b"),
)
_MARCA = re.compile(r"\[([^\W\d_][^\[\]\n]{0,30})\]\s*")


def reconocer(marca: str) -> str:
    """El ánimo que nombra, o nada si no nombra ninguno."""
    for p in re.findall(r"[a-z]+", marca.lower().translate(str.maketrans("áéíóú", "aeiou"))):
        if p in _NOMBRES:
            return _NOMBRES[p]
    return ""


def adivinar(frase: str) -> str:
    return next((a for a, como in _EVIDENTE if re.match(como, frase, re.I)), "normal")


class Lector:
    """Separa las marcas del texto, aunque lleguen partidas en varios trozos."""

    def __init__(self):
        self._espera = ""
        self._recien = False  # lo último fue una marca: el espacio que la separa del texto puede venir después

    def leer(self, trozo: str) -> list[tuple[str, str]]:
        """Pares de (ánimo que empieza ahí, o vacío, y texto limpio)."""
        self._espera += trozo.lstrip() if self._recien else trozo
        self._recien = self._recien and not self._espera
        pares, animo = [], ""
        while m := _MARCA.search(self._espera):
            pares.append((animo, self._espera[:m.start()]))
            animo, self._espera = reconocer(m[1]), self._espera[m.end():]
            self._recien = not self._espera
        a_medias = re.search(r"\[[^\[\]\n]{0,31}$", self._espera)
        fin = a_medias.start() if a_medias else len(self._espera)
        pares.append((animo, self._espera[:fin]))
        self._espera = self._espera[fin:]
        return [p for p in pares if any(p)]

    def terminar(self) -> str:
        """Lo que parecía una marca y no lo era."""
        resto, self._espera = self._espera, ""
        return resto
