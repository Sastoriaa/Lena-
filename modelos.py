"""Baja una vez los modelos con los que oye y habla: algo más de 1 GB, de sus repositorios públicos en Hugging Face.

Van a una versión fija, y cada archivo se compara con su huella antes de usarlo. `python modelos.py` baja solo lo que falte.
"""

import hashlib
import sys
import urllib.request

from comun import DATOS

CARPETA = DATOS / "modelos"
_ONNX, _VOCES = "supertonic/onnx/", "supertonic/voice_styles/"
MODELOS = (  # (repositorio, versión, {dónde queda: (cómo se llama allá, huella)})
    ("ryusei-46/cohere-transcribe-2-nano-ONNX", "6166e6d4a54f07f5d8a3524961d9edbc5cfc8502", {  # oído, Apache 2.0
        "cohere/LICENSE": ("LICENSE", "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"),
        "cohere/config.json": ("config.json", "257e3681520efc671c34dc065cb04efdb93cb0688ace7654ea2662e5ee506d95"),
        "cohere/generation_config.json": ("generation_config.json", "66f1c7bee7c16a0ec29b660a9c178693aa3aebc527b5b49491eae5485f947bf4"),
        "cohere/processor_config.json": ("processor_config.json", "c6b8badb39b4621af0348edf9c2fca088ff178d8b6e664933c5023ced493b773"),
        "cohere/tokenizer.json": ("tokenizer.json", "e1d0e811976d86979b8d4320d26b52c626b45588b1d9bb39846613bdb054fee5"),
        "cohere/decoder_int8.onnx": ("onnx/decoder_int8.onnx", "cfb2fb2e9c4d41cb89994b11945def262b84428f67105c8c0cb608b29f8bfb6c"),
        "cohere/encoder_int8h.onnx": ("onnx/encoder_int8h.onnx", "c2a60af0a1877642b1eb148159e655e84588ee3a2f993e6d138caeba7556b9d5")}),
    ("Supertone/supertonic-3", "3cadd1ee6394adea1bd021217a0e650ede09a323", {  # voz, OpenRAIL
        "supertonic/LICENSE": ("LICENSE", "0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f"),
        "supertonic/config.json": ("config.json", "4099082b107a9d4029849ac76b89eca65e03732660969c2babe5bf308c7357f2"),
        **{_ONNX + n: ("onnx/" + n, h) for n, h in {
            "duration_predictor.onnx": "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db",
            "text_encoder.onnx": "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff",
            "tts.json": "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09",
            "unicode_indexer.json": "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f",
            "vocoder.onnx": "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba",
            "vector_estimator.onnx": "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c"}.items()},
        **{_VOCES + n: ("voice_styles/" + n, h) for n, h in {
            "F1.json": "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2",
            "F2.json": "7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6",
            "F3.json": "12f6ef2573baa2defa1128069cb59f203e3ab67c92af77b42df8a0e3a2f7c6ab",
            "F4.json": "c2fa764c1225a76dfc3e2c73e8aa4f70d9ee48793860eb34c295fff01c2e032b",
            "F5.json": "45966e73316415626cf41a7d1c6f3b4c70dbc1ba2bee5c1978ef0ce33244fc8d"}.items()}}),
    ("Wespeaker/wespeaker-voxceleb-resnet34-LM", "f0c48c298fd835726c27956a5d617bad7115627e", {  # quién habla, CC BY 4.0
        "quien/voxceleb_resnet34_LM.onnx": ("voxceleb_resnet34_LM.onnx", "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068")}),
    ("intfloat/multilingual-e5-small", "614241f622f53c4eeff9890bdc4f31cfecc418b3", {  # buscar por significado, MIT
        "sentido/tokenizer.json": ("tokenizer.json", "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
        "sentido/modelo.onnx": ("onnx/model_qint8_avx512_vnni.onnx", "dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88")}),
    ("rhasspy/piper-voices", "6992629d6fdfcf57cbf19cae34e747a532a390f6", {  # voz básica, MIT
        "voz/voz.onnx.json": ("es/es_MX/claude/high/es_MX-claude-high.onnx.json", "1afc81f703c0e4cb3b4d7c0dca096b8b54a98806807f0170cf5eb5557723c12d"),
        "voz/voz.onnx": ("es/es_MX/claude/high/es_MX-claude-high.onnx", "3ef40a71ea63852cd8ab7e6fa7d2ecdcfa67a0b47c9c48e3f10e02ee02083ea0")}),
)


def faltan() -> list[tuple[str, str, str]]:
    """(dónde queda, dirección, huella) de lo que no está. Lo que está se bajó entero: solo queda con su nombre después de comprobarlo."""
    return [(sitio, f"https://huggingface.co/{repo}/resolve/{version}/{alla}", huella)
            for repo, version, archivos in MODELOS for sitio, (alla, huella) in archivos.items() if not (CARPETA / sitio).exists()]


def bajar(sitio: str, url: str, huella: str) -> None:
    destino = CARPETA / sitio
    destino.parent.mkdir(parents=True, exist_ok=True)
    parcial, cuenta = destino.with_name(destino.name + ".parcial"), hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as r, parcial.open("wb") as f:
            while trozo := r.read(1 << 20):
                f.write(trozo)
                cuenta.update(trozo)
        if cuenta.hexdigest() != huella:
            raise ValueError(f"{sitio} llegó distinto de lo esperado. No se va a usar.")
        parcial.replace(destino)
    finally:
        parcial.unlink(missing_ok=True)


if __name__ == "__main__":
    for i, (sitio, url, huella) in enumerate(pendientes := faltan(), 1):
        print(f"Bajando modelos, {i} de {len(pendientes)}: {sitio}", flush=True)
        try:
            bajar(sitio, url, huella)
        except (OSError, ValueError) as e:
            sys.exit(f"No se pudo: {e}\nVuelve a abrirlo para seguir donde quedó.")
