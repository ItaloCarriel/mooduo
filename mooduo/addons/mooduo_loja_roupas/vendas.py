"""Condicional (peças com a cliente para experimentar) e orçamento da loja de roupas.

Regras:

* Condicional não move estoque. A peça segue no saldo da empresa e deixa de contar como disponível para venda
  enquanto estiver "aberta" com a cliente (``reservado``). Devolver libera. Converter põe a peça numa venda do PDV,
  e é a finalização dessa venda que dá a baixa, como em qualquer venda.
* Orçamento não reserva estoque. Converter também passa pelo PDV, com a checagem de estoque normal.
* Converter cria (ou reaproveita) a venda em rascunho do caixa escolhido. Quem cobra é o PDV.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from mooduo import clock
from mooduo.orm import Filter

from .servico import ZERO, LojaErro, _saldos

ABERTOS_ORCAMENTO = ("rascunho", "enviado", "aprovado")   # ainda podem virar venda (se não venceram)
TABELAS_NUMERADAS = ("loja_condicional", "loja_orcamento")


def _empresa(env) -> None:
    if env.company_id is None:
        raise LojaErro("Escolha a empresa: condicionais e orçamentos são de cada empresa.")


def _lock(env, nome: str) -> None:
    """Uma geração por vez na empresa: duas abas não escolhem o mesmo número nem a mesma peça livre."""
    env.conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"loja_roupas.{nome}:{env.company_id}",))


def _proximo_numero(env, tabela: str, prefixo: str) -> str:
    if tabela not in TABELAS_NUMERADAS:
        raise LojaErro("Tabela de numeração desconhecida.")
    n = env.conn.execute(
        f"SELECT coalesce(max(substring(numero from '[0-9]+$')::int), 0) + 1 FROM {tabela} WHERE company_id = %s",
        (env.company_id,)).fetchone()[0]
    return f"{prefixo}-{n:05d}"


# A peça conta como reservada enquanto estiver aberta e a venda (se houver) não estiver paga.
_RESERVA_SQL = """
SELECT i.produto_id, coalesce(sum(i.quantidade), 0)
FROM loja_condicional_item i JOIN loja_condicional c ON c.id = i.condicional_id
WHERE c.company_id = %s AND c.deleted_at IS NULL AND i.situacao = 'aberta'
  AND i.produto_id = ANY(%s::uuid[])
  AND NOT EXISTS (SELECT 1 FROM pos_venda v WHERE v.id = i.venda_id AND v.estado = 'paga')
GROUP BY i.produto_id"""


def reservado(env, produto_ids) -> dict[str, Decimal]:
    """Quantidade que está com a cliente em condicional, por produto (chave: id do produto como texto)."""
    ids = [str(p) for p in dict.fromkeys(produto_ids) if p]
    if not ids or env.company_id is None:
        return {}
    rows = env.conn.execute(_RESERVA_SQL, (env.company_id, ids)).fetchall()
    return {str(r[0]): Decimal(r[1]) for r in rows}


def disponiveis(env, produto_ids) -> dict[str, Decimal]:
    """Saldo da empresa menos o que está com a cliente. É o número que a tela da loja e o PDV devem usar."""
    ids = [uuid.UUID(str(p)) for p in dict.fromkeys(produto_ids) if p]
    if not ids:
        return {}
    saldos = _saldos(env, ids)
    res = reservado(env, ids)
    return {str(p): saldos.get(p, ZERO) - res.get(str(p), ZERO) for p in ids}


def _itens_abertos(env, condicional_id) -> list:
    return list(env["loja.condicional_item"].search(
        Filter.and_(Filter.eq("condicional_id", condicional_id), Filter.eq("situacao", "aberta")), limit=1000))


def _atualizar_situacao(env, condicional_id) -> None:
    """Encerra a condicional quando não sobra peça aberta. Sempre grava o cabeçalho, para o evento de sync sair."""
    cond = env["loja.condicional"].browse([condicional_id])
    nova = "aberta" if _itens_abertos(env, condicional_id) else "encerrada"
    vals = {"situacao": nova}
    if nova == "encerrada" and cond.situacao != "encerrada":
        vals["encerrada_em"] = clock.now()
    cond.write(vals)


def sincronizar_conversoes(env) -> None:
    """Peças colocadas numa venda do PDV: venda paga vira Vendida; cancelada ou descartada volta a Com a cliente."""
    rows = env.conn.execute(
        "SELECT i.id, v.estado, i.condicional_id FROM loja_condicional_item i JOIN pos_venda v ON v.id = i.venda_id"
        " WHERE i.situacao = 'aberta' AND v.estado IN ('paga', 'cancelada', 'descartada')").fetchall()
    tocadas = set()
    for item_id, estado, cond_id in rows:
        item = env["loja.condicional_item"].browse([item_id])
        if estado == "paga":
            item.write({"situacao": "vendida", "baixa_em": clock.now()})
        else:
            item.write({"venda_id": None})
        tocadas.add(cond_id)
    for cond_id in tocadas:
        _atualizar_situacao(env, cond_id)


def _condicional(env, condicional_id):
    cond = env["loja.condicional"].browse([condicional_id]) if condicional_id else None
    if not cond:
        raise LojaErro("Condicional não encontrada nesta empresa.")
    return cond


def _orcamento(env, orcamento_id):
    orc = env["loja.orcamento"].browse([orcamento_id]) if orcamento_id else None
    if not orc:
        raise LojaErro("Orçamento não encontrado nesta empresa.")
    return orc


def _variacoes(env, ids) -> list:
    ids = list(dict.fromkeys(ids))
    achadas = env["loja.variacao"].search(
        Filter.and_(Filter.in_("id", ids), Filter.eq("company_id", env.company_id)), limit=len(ids) + 1)
    if len(achadas) != len(ids):
        raise LojaErro("Alguma peça não está nesta empresa. Atualize a tela e escolha de novo.")
    return list(achadas)


def _descricao(env, variacao) -> str:
    modelo = env["loja.modelo"].browse([variacao.modelo_id])
    return f"{modelo.nome} {variacao.cor} {variacao.tamanho}"


def _caixa(env, caixa_id):
    caixa = env["fin.caixa"].browse([caixa_id]) if caixa_id else None
    if not caixa:
        raise LojaErro("Escolha o caixa onde a venda vai ser cobrada.")
    return caixa


def _escolhidas(abertas: list, item_ids) -> list:
    if item_ids is None:
        return abertas
    pedidos = {str(i) for i in item_ids}
    return [i for i in abertas if str(i.id) in pedidos]


# --------------------------------------------------------------------------- condicional
def criar_condicional(env, *, cliente_id, prazo: dt.date | None, variacao_ids, observacao=None):
    """Registra a saída das peças para a cliente. Cada peça vale uma unidade e precisa estar disponível."""
    _empresa(env)
    hoje = clock.hoje(env)
    if not cliente_id or not env["core.parceiro"].browse([cliente_id]):
        raise LojaErro("Escolha a cliente da condicional.")
    if prazo is None or prazo < hoje:
        raise LojaErro("O prazo de devolução precisa ser hoje ou depois.")
    if not variacao_ids:
        raise LojaErro("Escolha ao menos uma peça.")
    _lock(env, "condicional")
    vs = _variacoes(env, variacao_ids)
    produtos = {p.id: p for p in env["core.produto"].browse([v.produto_id for v in vs])}
    livres = disponiveis(env, [v.produto_id for v in vs])
    for v in vs:
        p = produtos[v.produto_id]
        if not p.ativo:
            raise LojaErro(f"{p.sku} está inativo: não dá para levar em condicional.")
        if livres.get(str(v.produto_id), ZERO) < 1:
            raise LojaErro(f"{p.sku} não tem peça disponível: o saldo já está com outra cliente ou zerou.")
    linhas = [{"produto_id": v.produto_id, "descricao": _descricao(env, v), "quantidade": Decimal("1"),
               "preco": Decimal(str(produtos[v.produto_id].preco_base or 0)), "situacao": "aberta"} for v in vs]
    return env["loja.condicional"].create({
        "company_id": env.company_id, "numero": _proximo_numero(env, "loja_condicional", "C"),
        "cliente_id": cliente_id, "data_saida": hoje, "prazo": prazo, "situacao": "aberta",
        "observacao": (observacao or "").strip() or None, "item_ids": linhas})


def devolver(env, condicional_id, item_ids=None) -> int:
    """Devolução total (``item_ids`` None) ou das peças escolhidas. A peça volta a contar como disponível."""
    cond = _condicional(env, condicional_id)
    escolhidas = _escolhidas(_itens_abertos(env, cond.id), item_ids)
    if not escolhidas:
        raise LojaErro("Não há peça em aberto para devolver. Escolha as peças que a cliente devolve.")
    for item in escolhidas:
        if item.venda_id:
            raise LojaErro(f"{item.descricao} está numa venda do PDV. Cancele ou descarte essa venda antes de devolver.")
        item.write({"situacao": "devolvida", "baixa_em": clock.now()})
    _atualizar_situacao(env, cond.id)
    return len(escolhidas)


def converter_condicional(env, condicional_id, caixa_id, item_ids=None) -> dict:
    """Põe as peças escolhidas (ou todas as abertas) numa venda do caixa. A cobrança é feita no PDV."""
    from mooduo.addons.mooduo_pos_retail import servico as PDV

    cond = _condicional(env, condicional_id)
    caixa = _caixa(env, caixa_id)
    escolhidas = _escolhidas([i for i in _itens_abertos(env, cond.id) if not i.venda_id], item_ids)
    if not escolhidas:
        raise LojaErro("Escolha as peças que a cliente fica com ela.")
    venda = PDV.venda_do_caixa(env, caixa.id, env.user_id)
    for item in escolhidas:
        # A peça já está no estoque da loja (a condicional só a tirou do disponível): não repete a checagem.
        PDV.incluir_item(env, venda.id, item.produto_id, item.quantidade, ignorar_bloqueio=True,
                         preco_unitario=item.preco)
        item.write({"venda_id": venda.id})
    _atualizar_situacao(env, cond.id)
    return {"venda_id": venda.id, "caixa_id": caixa.id, "pecas": len(escolhidas)}


def estado_condicional(cond, itens: list, hoje: dt.date) -> dict:
    """Situação para a tela, a partir das peças. ``chave`` alimenta os filtros."""
    abertas = [i for i in itens if i.situacao == "aberta"]
    if not abertas:
        vendidas = any(i.situacao == "vendida" for i in itens)
        devolvidas = any(i.situacao == "devolvida" for i in itens)
        if vendidas and devolvidas:
            rot = "Parcial, encerrada"
        elif vendidas:
            rot = "Convertida em venda"
        else:
            rot = "Devolvida"
        return {"chave": "encerrada", "rotulo": rot, "classe": "muted"}
    if any(i.situacao != "aberta" for i in itens):
        return {"chave": "parcial", "rotulo": "Parcial", "classe": "orc"}
    if cond.prazo < hoje:
        return {"chave": "vencida", "rotulo": "Vencida", "classe": "late"}
    if cond.prazo == hoje:
        return {"chave": "hoje", "rotulo": "Vence hoje", "classe": "cond"}
    return {"chave": "ativa", "rotulo": "No prazo", "classe": "cond"}


def situacao_orcamento(orc, hoje: dt.date) -> str:
    """Rascunho, enviado, aprovado, recusado ou convertido; ``expirado`` quando a validade passou sem decisão."""
    if orc.situacao in ("rascunho", "enviado") and orc.validade < hoje:
        return "expirado"
    return orc.situacao


# --------------------------------------------------------------------------- orçamento
def criar_orcamento(env, *, cliente_id, validade: dt.date | None, linhas: list[dict], observacao=None):
    """``linhas``: [{"variacao_id", "quantidade", "preco"}]. Sem preço, vale o do produto."""
    _empresa(env)
    hoje = clock.hoje(env)
    if validade is None or validade < hoje:
        raise LojaErro("A validade do orçamento precisa ser hoje ou depois.")
    if cliente_id and not env["core.parceiro"].browse([cliente_id]):
        raise LojaErro("Cliente não encontrado nesta empresa.")
    if not linhas:
        raise LojaErro("Escolha ao menos uma peça.")
    _lock(env, "orcamento")
    por_variacao = {str(l["variacao_id"]): l for l in linhas}
    vs = _variacoes(env, list(por_variacao))
    produtos = {p.id: p for p in env["core.produto"].browse([v.produto_id for v in vs])}
    itens = []
    for v in vs:
        l = por_variacao[str(v.id)]
        qtd = Decimal(str(l.get("quantidade") or 1))
        if qtd <= 0:
            raise LojaErro("A quantidade precisa ser maior que zero.")
        preco = l.get("preco")
        preco = Decimal(str(preco)) if preco not in (None, "") else Decimal(str(produtos[v.produto_id].preco_base or 0))
        if preco < 0:
            raise LojaErro("O preço não pode ser negativo.")
        itens.append({"produto_id": v.produto_id, "descricao": _descricao(env, v), "quantidade": qtd, "preco": preco})
    return env["loja.orcamento"].create({
        "company_id": env.company_id, "numero": _proximo_numero(env, "loja_orcamento", "O"),
        "cliente_id": cliente_id or None, "situacao": "rascunho", "validade": validade,
        "observacao": (observacao or "").strip() or None, "item_ids": itens})


def _decidivel(orc, hoje: dt.date) -> None:
    if orc.situacao not in ABERTOS_ORCAMENTO:
        raise LojaErro("Este orçamento já foi decidido. Crie outro para uma nova proposta.")
    if orc.validade < hoje:
        raise LojaErro("O orçamento venceu. Defina uma nova validade antes de enviar, aprovar ou converter.")


def enviar_orcamento(env, orcamento_id) -> None:
    orc = _orcamento(env, orcamento_id)
    _decidivel(orc, clock.hoje(env))
    orc.write({"situacao": "enviado", "enviado_em": clock.now()})


def aprovar_orcamento(env, orcamento_id) -> None:
    orc = _orcamento(env, orcamento_id)
    _decidivel(orc, clock.hoje(env))
    orc.write({"situacao": "aprovado", "decidido_em": clock.now()})


def recusar_orcamento(env, orcamento_id, motivo: str) -> None:
    orc = _orcamento(env, orcamento_id)
    if orc.situacao not in ABERTOS_ORCAMENTO:
        raise LojaErro("Este orçamento já foi decidido.")
    motivo = (motivo or "").strip()
    if not motivo:
        raise LojaErro("Informe o motivo da recusa (preço, tamanho, outra loja…).")
    orc.write({"situacao": "recusado", "motivo_recusa": motivo, "decidido_em": clock.now()})


def definir_validade(env, orcamento_id, validade: dt.date | None) -> None:
    orc = _orcamento(env, orcamento_id)
    if orc.situacao in ("recusado", "convertido"):
        raise LojaErro("Só dá para mudar a validade de orçamento em aberto.")
    if validade is None or validade < clock.hoje(env):
        raise LojaErro("A validade precisa ser hoje ou depois.")
    orc.write({"validade": validade})


def converter_orcamento(env, orcamento_id, caixa_id) -> dict:
    """Coloca as peças do orçamento numa venda do caixa. Checa o estoque como qualquer venda do PDV."""
    from mooduo.addons.mooduo_pos_retail import servico as PDV

    orc = _orcamento(env, orcamento_id)
    _decidivel(orc, clock.hoje(env))
    caixa = _caixa(env, caixa_id)
    venda = PDV.venda_do_caixa(env, caixa.id, env.user_id)
    itens = env["loja.orcamento_item"].search(Filter.eq("orcamento_id", orc.id), limit=1000)
    for item in itens:
        PDV.incluir_item(env, venda.id, item.produto_id, item.quantidade, preco_unitario=item.preco)
    orc.write({"situacao": "convertido", "venda_id": venda.id, "decidido_em": clock.now()})
    return {"venda_id": venda.id, "caixa_id": caixa.id}
