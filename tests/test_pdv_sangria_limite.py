"""Sangria não pode tirar mais dinheiro do que há na gaveta (decisão do dono, 24/11/2026).

Gaveta = fundo de troco + vendas e suprimentos em dinheiro - sangrias e estornos em dinheiro.
A regra fica no modelo do movimento de caixa: vale para a tela do PDV, para a API e para qualquer outro caminho."""
import uuid
from decimal import Decimal

import pytest

from mooduo.addons.mooduo_pos_base.models import dinheiro_na_gaveta
from mooduo.orm import Filter


def _codigo_caixa(referencia: uuid.UUID) -> str:
    # Evitar colisão de prefixos curtos entre fixtures da mesma empresa.
    return f"QA-SANGRIA-{referencia.hex.upper()}"


def _sessao(env, fundo="100.00"):
    caixa = env["fin.caixa"].create({"codigo": _codigo_caixa(uuid.uuid4()), "nome": "Caixa sangria"})
    return env["fin.sessao_caixa"].create({"caixa_id": caixa.id, "fundo_troco": fundo})


def _forma(env, tipo, nome):
    achou = env["pgto.forma"].search(Filter.eq("tipo", tipo), limit=1)
    return achou or env["pgto.forma"].create({"nome": nome, "tipo": tipo})


def _mov(env, sessao, tipo, valor, forma=None, motivo=None):
    vals = {"sessao_id": sessao.id, "tipo": tipo, "valor": valor, "forma_id": forma.id if forma else None}
    if motivo:
        vals["motivo"] = motivo
    return env["fin.movimento_caixa"].create(vals)


def test_gaveta_soma_fundo_vendas_e_suprimentos_em_dinheiro_e_tira_sangrias(make_env):
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        cartao = _forma(env, "cartao_credito", "Cartão")
        sessao = _sessao(env, "100.00")
        _mov(env, sessao, "venda", "30.00", din)
        _mov(env, sessao, "venda", "500.00", cartao)          # cartão não entra na gaveta
        _mov(env, sessao, "suprimento", "20.00", din, "troco extra")
        _mov(env, sessao, "sangria", "50.00", din, "depósito")
        _mov(env, sessao, "estorno", "10.00", din, "cancelamento")
        assert dinheiro_na_gaveta(env, sessao.id) == Decimal("90.00")


def test_sangria_maior_que_a_gaveta_e_recusada_com_o_disponivel(make_env):
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        sessao = _sessao(env, "100.00")
        _mov(env, sessao, "venda", "25.50", din)
        with pytest.raises(ValueError, match=r"Disponível agora: R\$ 125,50"):
            _mov(env, sessao, "sangria", "125.51", din, "depósito")
        _mov(env, sessao, "sangria", "125.50", din, "depósito")   # exatamente o que há: pode
        with pytest.raises(ValueError, match=r"Disponível agora: R\$ 0,00"):
            _mov(env, sessao, "sangria", "0.01", din, "depósito")


def test_editar_sangria_para_valor_acima_da_gaveta_tambem_e_recusado(make_env):
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        sessao = _sessao(env, "100.00")
        mov = _mov(env, sessao, "sangria", "40.00", din, "depósito")
        mov.write({"valor": "100.00"})                        # a própria sangria não conta contra ela
        with pytest.raises(ValueError, match="passa do dinheiro"):
            mov.write({"valor": "100.01"})


def test_suprimento_e_venda_nao_sao_limitados(make_env):
    with make_env("A") as env:
        din = _forma(env, "dinheiro", "Dinheiro")
        sessao = _sessao(env, "0.00")
        _mov(env, sessao, "suprimento", "1000.00", din, "abertura do dia")
        _mov(env, sessao, "venda", "5.00", din)
        assert dinheiro_na_gaveta(env, sessao.id) == Decimal("1005.00")



def test_codigo_fixture_nao_colide_quando_prefixo_uuid_e_igual():
    a = uuid.UUID("60b30000-0000-4000-8000-000000000001")
    b = uuid.UUID("60b30000-0000-4000-8000-000000000002")
    assert a.hex[:4] == b.hex[:4]
    assert _codigo_caixa(a) != _codigo_caixa(b)
