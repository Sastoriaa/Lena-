"""Buscar por lo que algo quiere decir, y no solo por sus palabras: «el niño que respira feo» encuentra bronquiolitis.

Cada texto se convierte en 384 números con un modelo que corre en este PC (multilingual-e5-small, MIT). Los de textos parecidos quedan cerca.
Lo calculado se guarda en `~/.lena/sentido/`, sin el texto, y lo que se borra de las charlas o los apuntes se borra también de ahí.
"""

import functools
import hashlib
import logging
import threading
import time

import numpy as np

from comun import DATOS

MODELO, CARPETA = DATOS / "modelos/sentido", DATOS / "sentido"
SIN_USO = 300  # segundos: después suelta el modelo, que ocupa unos 200 MB
_candado = threading.Lock()
_usado = 0.0


def hay() -> bool:
    return (MODELO / "modelo.onnx").exists() and (MODELO / "tokenizer.json").exists()


@functools.cache
def _motor():
    import onnxruntime as ort
    from tokenizers import Tokenizer
    letras = Tokenizer.from_file(str(MODELO / "tokenizer.json"))
    letras.enable_truncation(512)
    letras.enable_padding(pad_id=1, pad_token="<pad>")
    o = ort.SessionOptions()
    o.intra_op_num_threads = 4
    o.log_severity_level = 3
    return letras, ort.InferenceSession(str(MODELO / "modelo.onnx"), o, providers=["CPUExecutionProvider"])


def descansar() -> None:
    if _motor.cache_info().currsize and time.monotonic() - _usado > SIN_USO:
        _motor.cache_clear()


def vectores(textos: list[str], pregunta: bool = False) -> np.ndarray:
    global _usado
    if not textos:
        return np.zeros((0, 384), np.float32)
    letras, red = _motor()
    salida, entran = [], {x.name for x in red.get_inputs()}
    por_largo = sorted(range(len(textos)), key=lambda i: len(textos[i]))  # juntos los del mismo largo: así no se calcula relleno
    for i in range(0, len(textos), 8):
        _usado = time.monotonic()
        tanda = letras.encode_batch([("query: " if pregunta else "passage: ") + textos[n] for n in por_largo[i:i + 8]])
        ids, mira = np.array([t.ids for t in tanda], np.int64), np.array([t.attention_mask for t in tanda], np.int64)
        datos = {"input_ids": ids, "attention_mask": mira, "token_type_ids": np.zeros_like(ids)}
        x = red.run(None, {k: v for k, v in datos.items() if k in entran})[0]
        x = (x * mira[..., None]).sum(1) / mira.sum(1, keepdims=True)
        salida.append(x / np.linalg.norm(x, axis=1, keepdims=True))
    orden = np.empty(len(textos), int)
    orden[por_largo] = np.arange(len(textos))
    return np.concatenate(salida).astype(np.float32)[orden]


def _huella(texto: str) -> str:
    return hashlib.blake2b(texto.encode(), digest_size=12).hexdigest()


@functools.lru_cache(maxsize=4)
def _guardado(cual: str, _cuando: int) -> dict[str, np.ndarray]:
    with np.load(CARPETA / f"{cual}.npz", allow_pickle=False) as z:
        return dict(zip(z["quien"].tolist(), z["que"]))


def _tengo(cual: str) -> dict[str, np.ndarray]:
    try:
        return _guardado(cual, (CARPETA / f"{cual}.npz").stat().st_mtime_ns)
    except (OSError, ValueError, KeyError):
        return {}


def al_dia(cual: str, textos: list[str], tope: int = 0) -> bool:
    """Calcula lo que falte, hasta `tope` por vez, y olvida lo que ya no está. Dice si había algo que hacer."""
    if not hay():
        return False
    with _candado:
        huellas, tengo = [_huella(t) for t in textos], _tengo(cual)
        faltan = {h: t for h, t in zip(huellas, textos) if h not in tengo}
        if not faltan and len(tengo) == len(set(huellas)):
            return False
        faltan = dict(list(faltan.items())[:tope or None])
        tengo = tengo | dict(zip(faltan, vectores(list(faltan.values()))))
        todos = {h: tengo[h] for h in huellas if h in tengo}
        _escribir(cual, todos)
        return True


def olvidar(cual: str, quedan: list[str]) -> None:
    """Deja solo lo de estos textos, sin calcular nada."""
    with _candado:
        tengo, huellas = _tengo(cual), {_huella(t) for t in quedan}
        if not set(tengo) - huellas:
            return
        siguen = {h: v for h, v in tengo.items() if h in huellas}
        _escribir(cual, siguen)


def _escribir(cual: str, todos: dict[str, np.ndarray]) -> None:
    CARPETA.mkdir(parents=True, exist_ok=True)
    parte = CARPETA / f"{cual}.parte.npz"
    np.savez(parte, quien=np.array(list(todos), "U24"), que=np.array(list(todos.values()), np.float16).reshape(-1, 384))
    parte.replace(CARPETA / f"{cual}.npz")


def cercania(cual: str, textos: list[str], pregunta: str) -> np.ndarray | None:
    """Qué tan cerca de la pregunta queda cada texto. Nada si todavía no están calculados: entonces se busca solo por palabras."""
    if not hay() or not pregunta.strip():
        return None
    tengo = _tengo(cual)
    huellas = [_huella(t) for t in textos]
    if not textos or sum(h in tengo for h in huellas) < 0.9 * len(textos):
        return None
    try:
        q = vectores([pregunta], pregunta=True)[0]
    except Exception as e:
        logging.warning("Búsqueda por significado: %s", e)
        return None
    cero = np.zeros(384, np.float16)
    return np.stack([tengo.get(h, cero) for h in huellas]).astype(np.float32) @ q
