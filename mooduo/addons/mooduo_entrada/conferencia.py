"""Conferência da nota: nasce com a confirmação, o responsável informa a quantidade contada e vê a diferença."""

from __future__ import annotations

from decimal import Decimal

from mooduo import clock
from mooduo.orm import Filter

ZERO = Decimal("0")


class ConferenciaErro(ValueError):
    pass


def criar(env, nota):
    ja = env["entrada.conferencia"].search(Filter.eq("nota_id", nota.id), limit=1)
    if ja:
        return ja
    conf = env["entrada.conferencia"].create({
        "nota_id": nota.id, "chave": nota.chave, "numero": nota.numero,
        "fornecedor_nome": nota.emit_nome or nota.emit_fantasia, "responsavel": nota.responsavel,
        "criado_em": clock.now()})
    env["entrada.conferencia_item"].create_batch([
        {"conferencia_id": conf.id, "item_id": it.id, "codigo": it.codigo_fornecedor, "descricao": it.descricao,
         "unidade": it.unidade, "qtd_nota": it.qtd_comprada}
        for it in env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n")])
    return conf


def itens(env, conf) -> list[dict]:
    """Linhas com a diferença (contada − nota); ``None`` enquanto ninguém contou."""
    out = []
    for i in env["entrada.conferencia_item"].search(Filter.eq("conferencia_id", conf.id), order="codigo"):
        contada = i.qtd_contada
        out.append({"id": i.id, "codigo": i.codigo, "descricao": i.descricao, "unidade": i.unidade,
                    "qtd_nota": i.qtd_nota, "qtd_contada": contada,
                    "diferenca": None if contada is None else Decimal(str(contada)) - Decimal(str(i.qtd_nota))})
    return out


def _ativa(conf):
    if conf.estado in ("estornada", "cancelada"):
        raise ConferenciaErro(f"Esta conferência está {conf.estado}.")


def registrar_contagem(env, conf, contagens: dict, responsavel: str | None = None):
    """``contagens``: {id do item da conferência: quantidade contada}. Quando todos foram contados, fica *conferida*."""
    conf = env["entrada.conferencia"].browse([conf.id])
    _ativa(conf)
    for iid, qtd in contagens.items():
        item = env["entrada.conferencia_item"].browse([iid])
        if not item or item.conferencia_id != conf.id:
            raise ConferenciaErro("Item de outra conferência.")
        item.write({"qtd_contada": None if qtd in (None, "") else Decimal(str(qtd).replace(",", "."))})
    todos = list(env["entrada.conferencia_item"].search(Filter.eq("conferencia_id", conf.id)))
    vals = {"responsavel": responsavel or conf.responsavel}
    if all(i.qtd_contada is not None for i in todos):
        vals.update(estado="conferida", conferida_em=clock.now())
    else:
        vals.update(estado="aberta")
    conf.write(vals)
    return env["entrada.conferencia"].browse([conf.id])


def devolver(env, conf):
    """Devolve a conferência: apaga as contagens e volta para quem confere."""
    conf = env["entrada.conferencia"].browse([conf.id])
    _ativa(conf)
    env["entrada.conferencia_item"].search(Filter.eq("conferencia_id", conf.id)).write({"qtd_contada": None})
    conf.write({"estado": "devolvida", "conferida_em": None})
    return conf


def cancelar(env, conf):
    conf = env["entrada.conferencia"].browse([conf.id])
    _ativa(conf)
    conf.write({"estado": "cancelada"})
    return conf


def marcar(env, nota, estado: str) -> None:
    conf = env["entrada.conferencia"].search(Filter.eq("nota_id", nota.id), limit=1)
    if conf:
        conf.write({"estado": estado})
