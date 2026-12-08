"""Fotos do prato: recebe a foto do celular, endireita, reduz e guarda; a consulta do cardápio nunca carrega imagem.

A foto de celular chega com vários megabytes e girada pelo EXIF. Aqui ela é endireitada, reduzida a 1280 px no maior lado
e regravada em JPEG, o que a deixa com algumas centenas de KB. A foto principal ganha uma miniatura de 360 px para as
listas. A foto da montagem (``preparo``) é só da cozinha: o cardápio do cliente nunca a serve.
"""

from __future__ import annotations

import io

from mooduo import clock
from mooduo.orm import Filter

from .servico import RestauranteErro

SLOTS = {"imagem": "Foto principal", "imagem2": "Foto 2", "imagem3": "Foto 3", "preparo": "Foto da montagem (só a cozinha vê)"}
SLOTS_PUBLICOS = ("imagem", "imagem2", "imagem3")
MAX_ENVIO = 12 * 1024 * 1024
LADO_MAX, LADO_MINIATURA = 1280, 360


def _jpeg(dados: bytes, lado: int) -> bytes:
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
            im.thumbnail((lado, lado))
            saida = io.BytesIO()
            im.save(saida, "JPEG", quality=82, optimize=True, progressive=True)
            return saida.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise RestauranteErro("Não consegui abrir essa imagem. Envie uma foto PNG, JPG, WEBP ou GIF.") from None


def _linha(env, item_id, criar: bool):
    m = env["rest.item_midia"].search(Filter.eq("item_id", item_id), limit=1)
    if m or not criar:
        return m
    return env["rest.item_midia"].create({"item_id": item_id})


def _atualizar_marcas(env, item) -> None:
    m = _linha(env, item.id, False)
    n = sum(1 for c in ("imagem", "imagem2", "imagem3") if m and getattr(m, c))
    item.write({"tem_foto": bool(m and m.imagem), "tem_foto_preparo": bool(m and m.preparo), "n_fotos": n})


def salvar_foto(env, item_id, slot: str, dados: bytes) -> None:
    if slot not in SLOTS:
        raise RestauranteErro("Lugar de foto desconhecido.")
    item = env["rest.item"].browse([item_id])
    if not item:
        raise RestauranteErro("Item do cardápio não encontrado.")
    if not dados:
        raise RestauranteErro("Escolha uma foto.")
    if len(dados) > MAX_ENVIO:
        raise RestauranteErro("Foto grande demais (máximo 12 MB).")
    m = _linha(env, item.id, True)
    vals = {slot: _jpeg(dados, LADO_MAX), "atualizado_em": clock.now()}
    if slot == "imagem":
        vals["miniatura"] = _jpeg(dados, LADO_MINIATURA)
    m.write(vals)
    _atualizar_marcas(env, env["rest.item"].browse([item.id]))


def remover_foto(env, item_id, slot: str) -> None:
    if slot not in SLOTS:
        raise RestauranteErro("Lugar de foto desconhecido.")
    item = env["rest.item"].browse([item_id])
    if not item:
        raise RestauranteErro("Item do cardápio não encontrado.")
    m = _linha(env, item.id, False)
    if m and getattr(m, slot):
        m.write({slot: None, **({"miniatura": None} if slot == "imagem" else {}), "atualizado_em": clock.now()})
        _atualizar_marcas(env, env["rest.item"].browse([item.id]))


def ler_foto(env, item_id, slot: str, miniatura: bool = False) -> bytes | None:
    if slot not in SLOTS:
        return None
    m = _linha(env, item_id, False)
    dados = None
    if m:
        dados = m.miniatura if (miniatura and slot == "imagem" and m.miniatura) else getattr(m, slot)
    if not dados and slot == "imagem":
        dados = _foto_do_produto(env, item_id, miniatura)       # sem foto própria, vale a do produto do catálogo
    return bytes(dados) if dados else None


def _foto_do_produto(env, item_id, miniatura: bool) -> bytes | None:
    item = env["rest.item"].browse([item_id])
    if not item or not item.produto_id:
        return None
    imagem = env["core.produto"].browse([item.produto_id]).imagem
    if not imagem:
        return None
    try:
        return _jpeg(bytes(imagem), LADO_MINIATURA if miniatura else LADO_MAX)
    except RestauranteErro:
        return None


def foto_da_categoria(env, categoria_id, miniatura: bool = True) -> bytes | None:
    """Foto da categoria do catálogo (reduzida), para o cardápio do cliente."""
    cat = env["catalogo.categoria"].browse([categoria_id])
    if not cat or not cat.imagem:
        return None
    try:
        return _jpeg(bytes(cat.imagem), LADO_MINIATURA if miniatura else LADO_MAX)
    except RestauranteErro:
        return None


def versoes_das_fotos(env, item_ids) -> dict:
    """Versão das fotos de cada prato (quando foram trocadas), para o endereço da foto mudar junto.

    O terminal guarda as fotos pelo endereço; sem a versão, a foto trocada nunca aparecia no aparelho."""
    ids = list(dict.fromkeys(item_ids))
    if not ids:
        return {}
    return {m.item_id: m.atualizado_em.strftime("%Y%m%d%H%M%S%f")
            for m in env["rest.item_midia"].search(Filter.in_("item_id", ids), limit=len(ids)) if m.atualizado_em}


def fotos_do_item(env, item_id) -> dict[str, bool]:
    m = _linha(env, item_id, False)
    tem = {s: bool(m and getattr(m, s)) for s in SLOTS}
    if not tem["imagem"]:
        tem["imagem"] = _foto_do_produto(env, item_id, True) is not None
    return tem
