"""HTML do site a partir da versão publicada (ou do rascunho, na pré-visualização)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from mooduo.orm import Filter

from .blocos import embed_video


def _dinheiro(valor) -> str:
    try:
        d = Decimal(str(valor or 0)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return ""
    s = f"{d:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return "R$ " + s


def itens_vitrine(env, props: dict) -> list[dict]:
    fonte = (props or {}).get("fonte") or "catalogo.produto"
    try:
        limite = int(props.get("limite") or 8)
    except (TypeError, ValueError):
        limite = 8
    limite = max(1, min(limite, 24))
    if fonte == "rest.item":
        try:
            linhas = env["rest.item"].search(Filter.eq("ativo", True), order="nome", limit=limite)
        except KeyError:
            linhas = []
        return [{"nome": item.nome, "preco": _dinheiro(item.preco), "descricao": (item.descricao or "")[:180]}
                for item in linhas]
    linhas = env["core.produto"].search(Filter.eq("ativo", True), order="nome", limit=limite)
    return [{"nome": item.nome, "preco": _dinheiro(item.preco_base), "descricao": item.sku or ""} for item in linhas]


def preparar(env, arvore: list) -> dict:
    """Completa vídeo e vitrine sem gravar nada de volta no rascunho."""
    videos, vitrines = {}, {}

    def andar(nos):
        for no in nos or []:
            if no.get("tipo") == "video" and (no.get("props") or {}).get("url"):
                try:
                    videos[no["id"]] = embed_video(no["props"]["url"])
                except Exception:
                    videos[no["id"]] = ""
            if no.get("tipo") == "vitrine":
                vitrines[no["id"]] = itens_vitrine(env, no.get("props") or {})
            andar(no.get("filhos") or [])

    andar(arvore)
    return {"videos": videos, "vitrines": vitrines}


def fonte_css(tema: dict) -> str:
    fonte = (tema or {}).get("fonte") or "Inter"
    if fonte == "Georgia":
        return "Georgia, 'Times New Roman', serif"
    if fonte == "system-ui":
        return "system-ui, sans-serif"
    return "Inter, system-ui, sans-serif"
