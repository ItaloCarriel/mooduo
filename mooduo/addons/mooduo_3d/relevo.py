"""Para relevo monocromático: raster estático -> contornos canônicos da máscara.

Nenhum arquivo original, metadado, endereço ou SVG chega ao motor. O vetor
em coordenadas inteiras do raster reduzido é a única fonte da prévia/exportação.
"""
from __future__ import annotations

import hashlib
import json
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

BYTES_MAX = 4 * 1024 * 1024
LADO_MAX = 4096
PIXELS_MAX = 8_000_000
LADO_MIN = 400
LADO_MASCARA = 192
ARESTAS_MAX = 12000
PONTOS_MAX = 3000
CONTORNOS_MAX = 96
FORMATOS = ("PNG", "JPEG", "WEBP")


class ImagemInvalida(ValueError):
    pass


def _erro(codigo):
    raise ImagemInvalida(codigo)


def _contornos(mask):
    """Concatena bordas de pixels; em vértice compartilhado mantém a ilha à direita."""
    w, h = mask.size
    px = mask.load()
    arestas = {}

    def borda(x, y, u, v):
        arestas.setdefault((x, y), []).append((u, v))

    total = 0
    for y in range(h):
        for x in range(w):
            if not px[x, y]:
                continue
            if y == 0 or not px[x, y - 1]:
                borda(x, y, x + 1, y)
                total += 1
            if x == w - 1 or not px[x + 1, y]:
                borda(x + 1, y, x + 1, y + 1)
                total += 1
            if y == h - 1 or not px[x, y + 1]:
                borda(x + 1, y + 1, x, y + 1)
                total += 1
            if x == 0 or not px[x - 1, y]:
                borda(x, y + 1, x, y)
                total += 1
            if total > ARESTAS_MAX:
                _erro("imagem_complexa")
    if not arestas:
        _erro("imagem_sem_contorno")
    out = []
    pontos = 0
    while arestas:
        inicio = min(arestas)
        cursor = inicio
        anterior = None
        volta = []
        while True:
            alvos = arestas[cursor]
            alvo = alvos[0]
            if len(alvos) > 1 and anterior:
                dx, dy = cursor[0] - anterior[0], cursor[1] - anterior[1]
                direita = (cursor[0] - dy, cursor[1] + dx)
                if direita in alvos:
                    alvo = direita
            alvos.remove(alvo)
            if not alvos:
                del arestas[cursor]
            volta.append(cursor)
            anterior, cursor = cursor, alvo
            if cursor == inicio:
                break
        cantos = []
        for i, (x, y) in enumerate(volta):
            a = volta[i - 1]
            b = volta[(i + 1) % len(volta)]
            if a[0] == x == b[0] or a[1] == y == b[1]:
                continue
            cantos.append([x, h - y])
        if len(cantos) >= 3:
            pontos += len(cantos)
            out.append(cantos)
            if pontos > PONTOS_MAX or len(out) > CONTORNOS_MAX:
                _erro("imagem_complexa")
    return out


def vetorizar(dados: bytes, nome: str) -> dict:
    if len(dados) > BYTES_MAX:
        _erro("imagem_grande")
    try:
        with Image.open(BytesIO(dados), formats=FORMATOS) as im:
            if getattr(im, "n_frames", 1) != 1 or getattr(im, "is_animated", False):
                _erro("imagem_animada")
            w, h = im.size
            if max(w, h) < LADO_MIN:
                _erro("imagem_pequena")
            if max(w, h) > LADO_MAX or w * h > PIXELS_MAX:
                _erro("imagem_grande")
            # Verifica estrutura quando o codec oferece verify; a próxima abertura decodifica os pixels.
            im.verify()
        with Image.open(BytesIO(dados), formats=FORMATOS) as im:
            raster = ImageOps.exif_transpose(im).convert("RGBA")
            raster.thumbnail((LADO_MASCARA, LADO_MASCARA), Image.Resampling.BOX)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError):
        _erro("imagem_invalida")
    alpha = raster.getchannel("A")
    # Com transparência, a silhueta vem do alfa (funciona para marcas claras).
    # Para imagens opacas, pixels escuros formam o desenho sobre fundo claro.
    canal = alpha if alpha.getextrema()[0] < 128 else ImageOps.invert(raster.convert("L"))
    contornos = _contornos(canal.point(lambda v: 255 if v >= 128 else 0, mode="1"))
    canonico = {"versao": 1, "contornos": contornos}
    chave = hashlib.sha256(json.dumps(canonico, separators=(",", ":")).encode()).hexdigest()
    nome = nome.rsplit("/", 1)[-1].rsplit(chr(92), 1)[-1]
    nome = "".join(c for c in nome if c.isprintable()).strip()[:100] or "Imagem"
    return {"id": chave, "nome": nome, **canonico}
