"""Loja de roupas: condicional (peças com a cliente) e orçamento.

Condicional: a peça sai do disponível para venda enquanto estiver com a cliente (o PDV respeita isso), devolver libera,
converter põe a peça numa venda do caixa e a baixa acontece quando a venda é paga. Orçamento: não reserva estoque, tem
validade, recusa exige motivo e converter passa pelo PDV."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo import clock
from mooduo.addons.mooduo_entrada.importacao import ponto_padrao
from mooduo.addons.mooduo_loja_roupas import servico as L
from mooduo.addons.mooduo_loja_roupas import vendas as V
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.addons.mooduo_settings.models import set_values
from mooduo.orm import Filter

from .test_loja_roupas_fase_a import _modelo
from .test_pdv_fluxo import _estoque, _forma, _loja, _saldo


def _cliente(env, nome="Ana Teste"):
    return env["core.parceiro"].create({"nome": nome, "tipo_pessoa": "fisica", "eh_cliente": True})


def _variacoes(env, cores=("Azul",), tamanhos=("P", "M")):
    """Modelo com a grade pedida; devolve as variações e seus produtos, com 1 peça de estoque em cada uma (ponto padrão)."""
    modelo = _modelo(env, preco_base=D("79.90"))
    vs = L.gerar_variacoes(env, modelo.id, cores=list(cores), tamanhos=list(tamanhos))["criadas"]
    ponto = ponto_padrao(env)
    for v in vs:
        _estoque(env, env["core.produto"].browse([v.produto_id]), ponto, 1)
    return vs


def _disponivel(env, variacao) -> D:
    produto = env["core.produto"].browse([variacao.produto_id])
    return V.disponiveis(env, [produto.id])[str(produto.id)]


def _hoje_mais(env, dias: int) -> dt.date:
    return clock.hoje(env) + dt.timedelta(days=dias)


def _rec(env, modelo: str, rid):
    """Lê o registro de novo: o que a regra gravou não aparece no objeto que já estava na mão."""
    return env[modelo].browse([rid])


def _itens(env, modelo: str, campo: str, pai_id) -> list:
    return list(env[modelo].search(Filter.eq(campo, pai_id), limit=100))


def _item(env, condicional_id):
    return _itens(env, "loja.condicional_item", "condicional_id", condicional_id)[0]


# --------------------------------------------------------------------------- condicional
def test_condicional_tira_a_peca_do_disponivel_e_devolver_libera(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        v_p, v_m = _variacoes(env)
        assert _disponivel(env, v_p) == D("1")
        cond = V.criar_condicional(env, cliente_id=cli.id, prazo=_hoje_mais(env, 3), variacao_ids=[v_p.id])
        assert cond.numero.startswith("C-") and cond.situacao == "aberta"
        assert _disponivel(env, v_p) == D("0")
        assert _disponivel(env, v_m) == D("1")               # a outra peça segue livre
        assert V.devolver(env, cond.id) == 1
        assert _disponivel(env, v_p) == D("1")
        assert _rec(env, "loja.condicional", cond.id).situacao == "encerrada"


def test_peca_ja_com_cliente_nao_sai_de_novo_em_outra_condicional(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        (v_p,) = _variacoes(env, tamanhos=("P",))
        V.criar_condicional(env, cliente_id=cli.id, prazo=_hoje_mais(env, 2), variacao_ids=[v_p.id])
        with pytest.raises(L.LojaErro, match="não tem peça disponível"):
            V.criar_condicional(env, cliente_id=cli.id, prazo=_hoje_mais(env, 2), variacao_ids=[v_p.id])


def test_prazo_no_passado_e_sem_peca_sao_barrados(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        (v_p,) = _variacoes(env, tamanhos=("P",))
        with pytest.raises(L.LojaErro, match="prazo"):
            V.criar_condicional(env, cliente_id=cli.id, prazo=_hoje_mais(env, -1), variacao_ids=[v_p.id])
        with pytest.raises(L.LojaErro, match="ao menos uma peça"):
            V.criar_condicional(env, cliente_id=cli.id, prazo=_hoje_mais(env, 1), variacao_ids=[])


def test_devolucao_parcial_deixa_o_restante_com_a_cliente(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        v_p, v_m = _variacoes(env)
        cond = V.criar_condicional(env, cliente_id=cli.id, prazo=_hoje_mais(env, 3), variacao_ids=[v_p.id, v_m.id])
        escolhida = [i.id for i in _itens(env, "loja.condicional_item", "condicional_id", cond.id) if i.descricao.endswith("P")]
        assert V.devolver(env, cond.id, item_ids=escolhida) == 1
        assert _rec(env, "loja.condicional", cond.id).situacao == "aberta"   # ainda tem peça com a cliente
        assert _disponivel(env, v_p) == D("1") and _disponivel(env, v_m) == D("0")


def test_converter_passa_pelo_pdv_e_so_baixa_quando_a_venda_e_paga(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        caixa, _sessao, ponto = _loja(env)
        modelo = _modelo(env, preco_base=D("79.90"))
        v = L.gerar_variacoes(env, modelo.id, cores=["Azul"], tamanhos=["P"])["criadas"][0]
        produto = env["core.produto"].browse([v.produto_id])
        _estoque(env, produto, ponto, 1)
        cond = V.criar_condicional(env, cliente_id=cli.id, prazo=_hoje_mais(env, 3), variacao_ids=[v.id])
        r = V.converter_condicional(env, cond.id, caixa.id)
        item = _item(env, cond.id)
        assert item.venda_id == r["venda_id"] and item.situacao == "aberta"
        assert _saldo(env, produto, ponto) == D("1")           # ainda não saiu: a venda não foi paga
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        total = S.totais(env, r["venda_id"])["total_liquido"]
        S.finalizar(env, r["venda_id"], [{"forma_id": dinheiro.id, "valor": str(total), "valor_recebido": str(total)}])
        V.sincronizar_conversoes(env)
        assert _saldo(env, produto, ponto) == D("0")
        item = _item(env, cond.id)
        assert item.situacao == "vendida"
        assert _rec(env, "loja.condicional", cond.id).situacao == "encerrada"


def test_pdv_nao_vende_peca_que_esta_com_a_cliente(make_env, monkeypatch):
    with make_env("A") as env:
        set_values(env, {"pdv.bloquear_sem_estoque": True})
        cli = _cliente(env)
        caixa, _sessao, ponto = _loja(env)
        modelo = _modelo(env, preco_base=D("79.90"))
        v = L.gerar_variacoes(env, modelo.id, cores=["Azul"], tamanhos=["P"])["criadas"][0]
        produto = env["core.produto"].browse([v.produto_id])
        _estoque(env, produto, ponto, 2)
        V.criar_condicional(env, cliente_id=cli.id, prazo=_hoje_mais(env, 3), variacao_ids=[v.id])
        venda = S.venda_do_caixa(env, caixa.id)
        with pytest.raises(ValueError, match="Sem estoque"):
            S.incluir_item(env, venda.id, produto.id, 2)       # 2 no balcão, 1 com a cliente: só 1 livre
        S.incluir_item(env, venda.id, produto.id, 1)           # a peça livre pode ser vendida


# --------------------------------------------------------------------------- orçamento
def test_orcamento_nao_reserva_estoque_e_segue_o_fluxo(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        v_p, _v_m = _variacoes(env)
        orc = V.criar_orcamento(env, cliente_id=cli.id, validade=_hoje_mais(env, 7),
                                linhas=[{"variacao_id": v_p.id, "quantidade": 1, "preco": ""}])
        assert orc.numero.startswith("O-") and orc.situacao == "rascunho"
        assert _disponivel(env, v_p) == D("1")                 # orçamento não tira do disponível
        assert _itens(env, "loja.orcamento_item", "orcamento_id", orc.id)[0].preco == D("79.90")             # sem preço informado, vale o do produto
        V.enviar_orcamento(env, orc.id)
        assert _rec(env, "loja.orcamento", orc.id).situacao == "enviado"
        V.aprovar_orcamento(env, orc.id)
        assert _rec(env, "loja.orcamento", orc.id).situacao == "aprovado"


def test_orcamento_recusa_exige_motivo(make_env):
    with make_env("A") as env:
        (v_p,) = _variacoes(env, tamanhos=("P",))
        orc = V.criar_orcamento(env, cliente_id=None, validade=_hoje_mais(env, 7),
                                linhas=[{"variacao_id": v_p.id, "quantidade": 2, "preco": "50"}])
        with pytest.raises(L.LojaErro, match="motivo"):
            V.recusar_orcamento(env, orc.id, "  ")
        V.recusar_orcamento(env, orc.id, "Preço acima do esperado")
        lido = _rec(env, "loja.orcamento", orc.id)
        assert lido.situacao == "recusado" and lido.motivo_recusa == "Preço acima do esperado"


def test_orcamento_vencido_vira_expirado_e_nao_converte(make_env):
    with make_env("A") as env:
        (v_p,) = _variacoes(env, tamanhos=("P",))
        orc = V.criar_orcamento(env, cliente_id=None, validade=_hoje_mais(env, 7),
                                linhas=[{"variacao_id": v_p.id, "quantidade": 1, "preco": "50"}])
        env.conn.execute("UPDATE loja_orcamento SET validade = %s WHERE id = %s",
                         (clock.hoje(env) - dt.timedelta(days=1), orc.id))
        orc = _rec(env, "loja.orcamento", orc.id)
        assert V.situacao_orcamento(orc, clock.hoje(env)) == "expirado"
        with pytest.raises(L.LojaErro, match="venceu"):
            V.aprovar_orcamento(env, orc.id)
        V.definir_validade(env, orc.id, _hoje_mais(env, 5))
        assert V.situacao_orcamento(_rec(env, "loja.orcamento", orc.id), clock.hoje(env)) == "rascunho"


def test_converter_orcamento_cria_venda_no_caixa(make_env):
    with make_env("A") as env:
        cli = _cliente(env)
        caixa, _sessao, ponto = _loja(env)
        modelo = _modelo(env, preco_base=D("79.90"))
        v = L.gerar_variacoes(env, modelo.id, cores=["Azul"], tamanhos=["P"])["criadas"][0]
        produto = env["core.produto"].browse([v.produto_id])
        _estoque(env, produto, ponto, 1)
        orc = V.criar_orcamento(env, cliente_id=cli.id, validade=_hoje_mais(env, 7),
                                linhas=[{"variacao_id": v.id, "quantidade": 1, "preco": "70"}])
        V.aprovar_orcamento(env, orc.id)
        r = V.converter_orcamento(env, orc.id, caixa.id)
        lido = _rec(env, "loja.orcamento", orc.id)
        assert lido.situacao == "convertido" and lido.venda_id == r["venda_id"]
        venda = env["pos.venda"].browse([r["venda_id"]])
        assert venda.estado == "rascunho"
        assert env["pos.venda_item"].search_count(Filter.eq("venda_id", venda.id)) == 1
        with pytest.raises(L.LojaErro, match="já foi decidido"):
            V.enviar_orcamento(env, orc.id)
