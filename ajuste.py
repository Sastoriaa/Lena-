"""Entrena el oído con lo que él leyó en voz alta. Corre aparte, con PyTorch y sin gráfica; ver `entrenar.py`.

No cambia el modelo entero: le suma a cada capa una corrección pequeña (LoRA), que es lo que alcanza a aprenderse con media
hora de audio sin olvidar lo demás. Al final la junta con el original y la deja en el formato que usa Lena.

La conversión sigue la receta de ryusei-46/cohere-transcribe-2-nano-ONNX (Apache 2.0), la misma del oído que trae.
"""

import json
import math
import random
import re
import sys
import time
from pathlib import Path

import numpy as np
import onnx
import torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from onnxruntime.quantization.matmul_nbits_quantizer import MatMulNBitsQuantizer  # aquí arriba: si falta algo, que falle antes de entrenar
from torch import nn
from torch.nn import functional as F

RANGO, FUERZA = 16, 1.0  # tamaño de la corrección de cada capa
PASO = 2e-4
JUNTOS = 8               # frases por cada paso
VUELTAS = 5              # como mucho: si las que se apartaron dejan de mejorar, para antes
FIN = 3
torch.manual_seed(7)


def avisar(**que) -> None:
    print("@" + json.dumps(que, ensure_ascii=False), flush=True)


class Corregida(nn.Module):
    """Una capa del modelo, quieta, más su corrección. Sirve también para las convoluciones de un solo punto."""

    def __init__(self, capa: nn.Module):
        super().__init__()
        self.capa, self.punto = capa, isinstance(capa, nn.Conv1d)
        sale, entra = capa.weight.shape[:2]
        self.a = nn.Parameter(torch.randn(RANGO, entra) / math.sqrt(entra))
        self.b = nn.Parameter(torch.zeros(sale, RANGO))
        self.cuanto = FUERZA

    def forward(self, x):
        y = x.transpose(1, 2) if self.punto else x
        mas = F.linear(F.linear(F.dropout(y, 0.05, self.training), self.a), self.b) * self.cuanto
        return self.capa(x) + (mas.transpose(1, 2) if self.punto else mas)

    def juntar(self, cuanto: float) -> nn.Module:
        suma = (self.b @ self.a) * cuanto * FUERZA
        self.capa.weight.data += suma[:, :, None] if self.punto else suma
        return self.capa


def abrir(carpeta: Path):
    from transformers import AutoModelForSpeechSeq2Seq
    return AutoModelForSpeechSeq2Seq.from_pretrained(carpeta, dtype=torch.float32, local_files_only=True).eval().requires_grad_(False)


def corregir(modelo) -> list[Corregida]:
    """Le pone la corrección a las capas que oyen y a las que escriben."""
    puestas = []
    for nombre, capa in list(modelo.model.named_modules()):
        if re.search(r"(?:q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj|pointwise_conv[12])$", nombre):
            padre, _, hijo = nombre.rpartition(".")
            puestas.append(Corregida(capa))
            setattr(modelo.model.get_submodule(padre), hijo, puestas[-1])
    return puestas


def error(modelo, rasgos, guia, texto, tapar: random.Random | None = None):
    """Qué tan lejos está de escribir lo que decía el libro. Al entrenar se le tapan pedacitos, para que no se lo aprenda de memoria."""
    x = torch.from_numpy(rasgos.astype(np.float32))[None]
    if tapar:
        x = x.clone()
        for _ in range(2):
            ancho, desde = tapar.randint(0, 18), tapar.randint(0, 127)
            x[:, :, desde:desde + ancho] = 0
        for _ in range(max(1, x.shape[1] // 300)):
            ancho, desde = tapar.randint(0, 25), tapar.randint(0, x.shape[1] - 1)
            x[:, desde:desde + ancho] = 0
    todo = torch.tensor([[*guia, *texto, FIN]])
    letras = modelo(input_features=x, decoder_input_ids=todo[:, :-1], use_cache=False).logits[0, len(guia) - 1:]
    return F.cross_entropy(letras, todo[0, len(guia):], label_smoothing=0.05 if tapar else 0.0)


def medir(modelo, filas) -> float:
    with torch.inference_mode():
        return sum(float(error(modelo, *f)) * len(f[2]) for f in filas) / sum(len(f[2]) for f in filas)


def entrenar(modelo, filas, apartadas, vueltas: int = VUELTAS) -> tuple[list[Corregida], float]:
    capas = corregir(modelo)
    pesos = [p for c in capas for p in (c.a, c.b)]
    for p in pesos:
        p.requires_grad_(True)
    optimo, azar = torch.optim.AdamW(pesos, lr=PASO, weight_decay=0.01), random.Random(7)
    pasos = max(1, math.ceil(len(filas) / JUNTOS)) * vueltas
    ritmo = torch.optim.lr_scheduler.LambdaLR(optimo, lambda n: min((n + 1) / max(1, pasos * 0.1), max(0.05, 0.5 * (1 + math.cos(math.pi * n / pasos)))))
    mejor = inicio = medir(modelo, apartadas)
    guardado, sin_mejorar, empezo = None, 0, time.time()
    avisar(que="empieza", frases=len(filas), error=round(inicio, 4))
    for vuelta in range(vueltas):
        for c in capas:
            c.train()
        orden = filas[:]
        azar.shuffle(orden)
        for n in range(0, len(orden), JUNTOS):
            grupo = orden[n:n + JUNTOS]
            letras = sum(len(f[2]) for f in grupo)
            for f in grupo:
                (error(modelo, *f, azar) * len(f[2]) / letras).backward()
            nn.utils.clip_grad_norm_(pesos, 1.0)
            optimo.step()
            optimo.zero_grad(set_to_none=True)
            ritmo.step()
            avisar(que="va", parte=round((vuelta + min(1, (n + JUNTOS) / len(orden))) / vueltas, 3), segundos=round(time.time() - empezo))
        for c in capas:
            c.eval()
        ahora = medir(modelo, apartadas)
        avisar(que="vuelta", n=vuelta + 1, error=round(ahora, 4), segundos=round(time.time() - empezo))
        if ahora < mejor - 1e-3:
            mejor, sin_mejorar, guardado = ahora, 0, [p.detach().clone() for p in pesos]
        elif (sin_mejorar := sin_mejorar + 1) >= 2:
            break
    if guardado is None:
        return capas, 0.0
    for p, g in zip(pesos, guardado):
        p.data.copy_(g)
        p.requires_grad_(False)
    # Entre el original y lo aprendido, el punto que mejor le va: con poco audio, irse del todo a veces es demasiado.
    notas = {}
    for cuanto in (1.0, 0.75, 0.5):
        for c in capas:
            c.cuanto = cuanto * FUERZA
        notas[cuanto] = medir(modelo, apartadas)
    cuanto = min(notas, key=notas.get)
    avisar(que="aprendio", antes=round(inicio, 4), despues=round(notas[cuanto], 4), cuanto=cuanto)
    return capas, cuanto


def juntar(modelo, capas: list[Corregida], cuanto: float) -> None:
    suyas = {id(c): c for c in capas}
    for nombre, capa in list(modelo.model.named_modules()):
        if id(capa) in suyas:
            padre, _, hijo = nombre.rpartition(".")
            setattr(modelo.model.get_submodule(padre), hijo, capa.juntar(cuanto))


# ---------- Al formato que usa Lena ----------


def convertir(modelo, salida: Path) -> None:
    from transformers.models.cohere_asr_v2 import modeling_cohere_asr_v2 as piezas

    m, dec = modelo.model, modelo.model.decoder
    ancho, capas, grupos = dec.config.head_dim, dec.config.num_hidden_layers, dec.config.num_attention_heads // dec.config.num_key_value_heads

    def convolucion(self, x, attention_mask=None):  # lo mismo, pero en multiplicaciones, que son las que se comprimen
        x = F.glu(F.linear(x, self.pointwise_conv1.weight[:, :, 0], self.pointwise_conv1.bias), dim=-1)
        x = self.activation(self.norm(self.depthwise_conv(x.transpose(1, 2)))).transpose(1, 2)
        return F.linear(x, self.pointwise_conv2.weight[:, :, 0], self.pointwise_conv2.bias)

    def atender(q, k, v, escala, tapa=None):
        w = torch.matmul(q, k.transpose(2, 3)) * escala
        return torch.matmul(torch.softmax(w if tapa is None else w + tapa, dim=-1), v)

    class Oir(nn.Module):
        def __init__(self):
            super().__init__()
            self.modelo = modelo

        def forward(self, rasgos):
            p = m.multi_modal_projector(m.encoder(rasgos, attention_mask=None).last_hidden_state)
            sale = []
            for capa in dec.layers:
                ca = capa.encoder_attn
                sale += [ca.k_norm(ca.k_proj(p).view(1, p.shape[1], -1, ancho)).transpose(1, 2), ca.v_proj(p).view(1, p.shape[1], -1, ancho).transpose(1, 2)]
            return tuple(sale)

    class Escribir(nn.Module):
        def __init__(self):
            super().__init__()
            self.modelo = modelo

        def forward(self, ids, *kv):
            antes, cruce = kv[:2 * capas], kv[2 * capas:]
            t, van = ids.shape[1], antes[0].shape[2]
            x = dec.embed_tokens(ids)
            cos, sen = dec.rotary_emb(x, (torch.arange(t) + van)[None])
            tapa = torch.where(torch.arange(van + t)[None, :] <= torch.arange(t)[:, None] + van, 0.0, float("-inf"))[None, None]
            memoria = []
            for i, capa in enumerate(dec.layers):
                sa, ca = capa.self_attn, capa.encoder_attn
                h = capa.input_layernorm(x)
                q = sa.q_norm(sa.q_proj(h).view(1, t, -1, ancho)).transpose(1, 2)
                k = sa.k_norm(sa.k_proj(h).view(1, t, -1, ancho)).transpose(1, 2)
                v = sa.v_proj(h).view(1, t, -1, ancho).transpose(1, 2)
                q, k = piezas.apply_rotary_pos_emb(q, k, cos, sen)
                k, v = torch.cat([antes[2 * i], k], 2), torch.cat([antes[2 * i + 1], v], 2)
                memoria += [k, v]
                a = atender(q, k.repeat_interleave(grupos, 1), v.repeat_interleave(grupos, 1), sa.scaling, tapa)
                x = x + sa.o_proj(a.transpose(1, 2).reshape(1, t, -1))
                q = ca.q_norm(ca.q_proj(capa.post_attention_layernorm(x)).view(1, t, -1, ancho)).transpose(1, 2)
                x = x + ca.o_proj(atender(q, cruce[2 * i], cruce[2 * i + 1], ca.scaling).transpose(1, 2).reshape(1, t, -1))
                x = x + capa.mlp(capa.final_layernorm(x))
            return (modelo.proj_out(dec.norm(x[:, -1:, :])), *memoria)

    piezas.CohereAsrV2EncoderConvolutionModule.forward = convolucion
    salida.mkdir(parents=True, exist_ok=True)
    crudo = salida / "crudo"
    crudo.mkdir(exist_ok=True)
    nombres = lambda que: [f"{que}_{t}_{i}" for i in range(capas) for t in ("k", "v")]
    rasgos = torch.randn(1, 1001, 128)
    como = {"opset_version": 17, "dynamo": False, "external_data": True}
    with torch.inference_mode():
        torch.onnx.export(Oir(), (rasgos,), str(crudo / "encoder.onnx"), input_names=["input_features"], output_names=nombres("cross"),
                          dynamic_axes={"input_features": {1: "frames"}, **{n: {2: "enc"} for n in nombres("cross")}}, **como)
        cruce = Oir()(rasgos)
        antes = [torch.zeros(1, dec.config.num_key_value_heads, 3, ancho) for _ in range(2 * capas)]
        torch.onnx.export(Escribir(), (torch.tensor([[13764, 7, 4, 5, 221, 98]]), *antes, *cruce), str(crudo / "decoder.onnx"),
                          input_names=["input_ids", *nombres("past"), *nombres("cross")], output_names=["logits", *nombres("present")],
                          dynamic_axes={"input_ids": {1: "n"}, **{n: {2: "past"} for n in nombres("past")}, **{n: {2: "enc"} for n in nombres("cross")},
                                        **{n: {2: "total"} for n in nombres("present")}}, **como)
    avisar(que="comprime")
    oir = onnx.load(str(crudo / "encoder.onnx"))
    todas = [n.name for n in oir.graph.node if n.op_type == "MatMul"]
    atencion = [n for n in todas if re.search(r"/self_attn/MatMul(_1)?$", n)]
    finas = [n for n in todas if re.search(r"/down_proj/MatMul$|/conv/MatMul_1$", n)]
    if not atencion or not finas:
        raise SystemExit("La conversión cambió de nombres: revisar `convertir`.")
    # Comprimir todo por igual daña el modelo: lo que viene justo después de cada activación va con más cuidado.
    q = MatMulNBitsQuantizer(oir, block_size=32, is_symmetric=True, accuracy_level=4, nodes_to_exclude=[n for n in todas if n not in finas])
    q.process()
    onnx.save_model(q.model.model, str(crudo / "medio.onnx"))
    quantize_dynamic(str(crudo / "medio.onnx"), str(salida / "encoder_int8h.onnx"), weight_type=QuantType.QInt8, op_types_to_quantize=["MatMul"],
                     nodes_to_exclude=atencion, per_channel=False, reduce_range=False)
    quantize_dynamic(str(crudo / "decoder.onnx"), str(salida / "decoder_int8.onnx"), weight_type=QuantType.QInt8,
                     op_types_to_quantize=["MatMul", "Gather"], per_channel=False, reduce_range=False)
    for p in crudo.iterdir():
        p.unlink()
    crudo.rmdir()


def leer(carpeta: Path) -> dict[str, list]:
    """Lo que dejó listo `entrenar.py`: (rasgos del sonido, guía, texto) de cada frase, y para qué es."""
    partes: dict[str, list] = {"entrenar": [], "ajustar": []}
    with np.load(carpeta / "datos.npz") as d:
        for n, parte in enumerate(d["partes"]):
            partes[str(parte)].append((d[f"r{n}"], d[f"g{n}"].tolist(), d[f"t{n}"].tolist()))
    return partes


def main(original: str, datos: str, salida: str, hilos: str = "6", vueltas: str = str(VUELTAS)) -> None:
    torch.set_num_threads(int(hilos))
    partes, modelo = leer(Path(datos)), abrir(Path(original))
    if int(vueltas):
        capas, cuanto = entrenar(modelo, partes["entrenar"], partes["ajustar"], int(vueltas))
        if not cuanto:
            avisar(que="no_aprendio")
            return
        torch.save({"cuanto": cuanto, "capas": [(c.a.detach().clone(), c.b.detach().clone()) for c in capas]}, Path(datos) / "aprendido.pt")
        juntar(modelo, capas, cuanto)
    avisar(que="convierte")
    convertir(modelo, Path(salida))
    avisar(que="listo")


if __name__ == "__main__":
    main(*sys.argv[1:])
