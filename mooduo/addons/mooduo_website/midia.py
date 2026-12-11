"""Foto do site: endireita, reduz e guarda em disco. O banco fica só com o metadado."""

from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path

from mooduo.uuid7 import uuid7

from .servico_erro import SiteErro

MAX_ENVIO = 8 * 1024 * 1024
LADO_MAX = 1600


def pasta() -> Path:
    base = Path(os.getenv("MOODUO_SITE_MEDIA_DIR", str(Path(__file__).resolve().parents[3] / "var" / "site-media")))
    base.mkdir(parents=True, exist_ok=True)
    return base


def _jpeg(dados: bytes) -> tuple[bytes, int, int]:
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(dados)) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                fundo = Image.new("RGB", im.size, (255, 255, 255))
                fundo.paste(im, mask=im.getchannel("A"))
                im = fundo
            else:
                im = im.convert("RGB")
            im.thumbnail((LADO_MAX, LADO_MAX))
            saida = io.BytesIO()
            im.save(saida, "JPEG", quality=82, optimize=True, progressive=True)
            return saida.getvalue(), im.size[0], im.size[1]
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise SiteErro("Não consegui abrir essa imagem. Envie PNG, JPG ou WEBP.") from None


def guardar(env, site, nome: str, dados: bytes, *, prefixo=""):
    if not dados:
        raise SiteErro("Escolha uma imagem.")
    if len(dados) > MAX_ENVIO:
        raise SiteErro("Imagem grande demais (máximo 8 MB).")
    try:
        corpo, largura, altura = _jpeg(dados)
        mime = "image/jpeg"
    except SiteErro:
        raise
    except ImportError:
        if not dados.startswith(b"\xff\xd8") and not dados.startswith(b"\x89PNG"):
            raise SiteErro("Envie uma imagem JPG ou PNG.")
        corpo, largura, altura, mime = dados, None, None, "image/jpeg" if dados.startswith(b"\xff\xd8") else "image/png"
    return guardar_corpo(env, site, nome, corpo, mime, largura, altura, prefixo=prefixo)


def guardar_corpo(env, site, nome, corpo, mime, largura, altura, *, prefixo=""):
    ident = uuid7()
    chave = f"{prefixo}{env.company_id}/{ident}"
    destino = pasta() / chave
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(corpo)
    return env["site.midia"].create({
        "site_id": site.id,
        "nome": (nome or "imagem")[:120],
        "mime": mime,
        "bytes": len(corpo),
        "largura": largura,
        "altura": altura,
        "sha256": hashlib.sha256(corpo).hexdigest(),
        "chave": chave,
    })


def ler(midia) -> tuple[bytes, str]:
    caminho = pasta() / midia.chave
    if not caminho.is_file():
        raise SiteErro("A imagem não está mais no disco.")
    return caminho.read_bytes(), midia.mime or "image/jpeg"


def apagar_arquivos(chaves) -> None:
    for chave in chaves:
        caminho = pasta() / chave
        if caminho.is_file():
            caminho.unlink()
