"""Fluxo do caixa de varejo (etapa 2 e 3): venda, pagamento misto, troco, estoque, crediário, cancelamento,
sangria, suprimento, fechamento por forma e as telas do caixa.

Cada teste roda numa transação que é desfeita no fim (make_env). A permissão de cancelar e de autorizar
desconto é trocada por monkeypatch: o ambiente de teste não tem um operador com grupo de acesso.
"""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import uuid
from decimal import Decimal

import pytest

from mooduo import clock
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.orm import Filter
from tests.qa_helpers import empresa_isolada  # noqa: F401


def _forma(env, tipo, nome):
    achou = env["pgto.forma"].search(Filter.eq("tipo", tipo), limit=1)
    return achou or env["pgto.forma"].create({"nome": nome, "tipo": tipo})


def _produto(env, nome="Arroz 5kg", uom="un", preco="10.00"):
    sku = f"P{uuid.uuid4().hex[:8].upper()}"
    return env["core.produto"].create({"sku": sku, "nome": nome, "uom": uom, "preco_base": preco})


def _loja(env, estoque=0):
    """Caixa com ponto de estoque e saldo inicial (estoque só se ``estoque`` for dado)."""
    ponto = env["estoque.ponto"].create({"nome": f"Loja {uuid.uuid4().hex[:6]}", "padrao": True, "ativo": True})
    caixa = env["fin.caixa"].create({"codigo": f"CX{uuid.uuid4().hex[:4].upper()}", "nome": "Caixa 1",
                                     "ponto_estoque_id": ponto.id})
    sessao = env["fin.sessao_caixa"].create({"caixa_id": caixa.id, "fundo_troco": "100.00"})
    return caixa, sessao, ponto


def _estoque(env, produto, ponto, qtd):
    env["estoque.movimento"].create({"ponto_id": ponto.id, "produto_id": produto.id, "tipo": "entrada",
                                     "quantidade": Decimal(str(qtd)), "origem": "teste", "criado_em": clock.now()})


def _saldo(env, produto, ponto):
    return sum((Decimal(str(m.quantidade)) for m in env["estoque.movimento"].search(
        Filter.and_(Filter.eq("produto_id", produto.id), Filter.eq("ponto_id", ponto.id)), limit=1000)), Decimal("0"))


def _venda_com_itens(env, caixa, *itens):
    """Monta a venda em andamento: itens = [(produto, quantidade)]."""
    venda = S.venda_do_caixa(env, caixa.id)
    for produto, qtd in itens:
        S.incluir_item(env, venda.id, produto.id, qtd)
    return venda


def _liberar(monkeypatch, cancelar=True, desconto=True):
    monkeypatch.setattr(S, "_pode", lambda env, perm: (perm == "pode_cancelar" and cancelar)
                        or (perm == "pode_autorizar_desconto" and desconto))


# ---------------------------------------------------------------- venda simples e estoque
def test_venda_sem_ponto_cria_estoque_na_empresa_do_caixa(make_env, empresa_isolada, companies):
    from mooduo.orm.env import Environment
    from tests.qa_helpers import env_commit

    empresa_a, empresa_b = empresa_isolada.id, companies["B"]
    with env_commit(empresa_a) as base:
        env = Environment(base.conn, user_id=None, company_id=empresa_a, company_ids=[empresa_a, empresa_b],
                          node_id=base.node_id, node_tag=base.node_tag)
        env.apply_db_context()
        outra = env.with_company(empresa_b)["estoque.ponto"].create({"nome": "Ponto outra empresa " + uuid.uuid4().hex[:6], "ativo": True})
        caixa = env["fin.caixa"].create({"codigo": "T" + uuid.uuid4().hex[:6], "nome": "Caixa sem ponto"})
        env["fin.sessao_caixa"].create({"caixa_id": caixa.id, "fundo_troco": "0"})
        produto = _produto(env)
        venda = _venda_com_itens(env, caixa, (produto, 1))
        forma = _forma(env, "pix", "PIX")
        S.finalizar(env, venda.id, [{"forma_id": forma.id, "valor": "10.00"}])
        item = env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), limit=1)
        movimento = env["estoque.movimento"].browse([item.movimento_estoque_id])
        ponto = env["estoque.ponto"].browse([movimento.ponto_id])
        assert ponto.company_id == empresa_a and ponto.id != outra.id
        assert movimento.quantidade == Decimal("-1")
        assert env["pos.venda"].browse([venda.id]).estado == "paga"


def test_ponto_existente_inativo_nao_e_reativado(empresa_isolada):
    from tests.qa_helpers import env_commit

    with env_commit(empresa_isolada.id) as env:
        env["estoque.ponto"].create({"nome": "Principal", "ativo": False})
        caixa = env["fin.caixa"].create({"codigo": "T" + uuid.uuid4().hex[:6], "nome": "Caixa QA"})
        with pytest.raises(ValueError, match="não tem ponto de estoque ativo"):
            S._ponto_do_caixa(env, caixa)


def test_venda_simples_fecha_total_grava_caixa_e_baixa_estoque(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao, ponto = _loja(env)
        _estoque(env, arroz, ponto, 10)
        venda = _venda_com_itens(env, caixa, (arroz, 2))
        assert S.totais(env, venda.id)["total_liquido"] == Decimal("20.00")
        r = S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "20.00"}])
        v = env["pos.venda"].browse([venda.id])
        assert v.estado == "paga" and v.numero == r["numero"] and r["troco"] == Decimal("0")
        assert v.total_liquido == Decimal("20.00")
        movs = list(env["fin.movimento_caixa"].search(Filter.and_(Filter.eq("sessao_id", sessao.id),
                                                             Filter.eq("tipo", "venda")), limit=10))
        assert len(movs) == 1 and movs[0].valor == Decimal("20.00")
        assert _saldo(env, arroz, ponto) == Decimal("8")
        item = list(env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), limit=1))[0]
        assert item.movimento_estoque_id


def test_pagamento_misto_e_troco_so_em_dinheiro(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        pix = _forma(env, "pix", "PIX")
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 2))              # total 20,00
        r = S.finalizar(env, venda.id, [
            {"forma_id": dinheiro.id, "valor": "5.00", "valor_recebido": "10.00"},   # troco 5,00 em dinheiro
            {"forma_id": pix.id, "valor": "15.00"}])
        assert r["troco"] == Decimal("5.00")
        assert sum((p.valor for p in env["pos.pagamento"].search(Filter.eq("venda_id", venda.id), limit=10)),
                   Decimal("0")) == Decimal("20.00")


def test_troco_no_pix_e_recusado(make_env):
    with make_env("A") as env:
        pix = _forma(env, "pix", "PIX")
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 1))
        with pytest.raises(ValueError, match="Troco só existe"):
            S.finalizar(env, venda.id, [{"forma_id": pix.id, "valor": "10.00", "valor_recebido": "20.00"}])
        assert env["pos.venda"].browse([venda.id]).estado == "rascunho"


def test_pagamento_que_nao_fecha_o_total_e_recusado(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 2))
        with pytest.raises(ValueError, match="Faltam"):
            S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "15.00"}])
        with pytest.raises(ValueError, match="passaram"):
            S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "25.00", "valor_recebido": "25.00"}])


def test_bloqueio_de_estoque_ligado_recusa_e_desligado_deixa_negativo(make_env, monkeypatch):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, _s, ponto = _loja(env)
        _estoque(env, arroz, ponto, 1)
        monkeypatch.setattr(S, "_bloqueia_sem_estoque", lambda env: True)
        venda = S.venda_do_caixa(env, caixa.id)
        with pytest.raises(ValueError, match="Sem estoque"):
            S.incluir_item(env, venda.id, arroz.id, 3)
        monkeypatch.setattr(S, "_bloqueia_sem_estoque", lambda env: False)
        S.incluir_item(env, venda.id, arroz.id, 3)
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "30.00"}])
        assert _saldo(env, arroz, ponto) == Decimal("-2")


def test_produto_pesado_usa_tres_casas_e_origem_da_balanca(make_env):
    with make_env("A") as env:
        carne = _produto(env, "Carne", uom="kg", preco="40.00")
        caixa, _s, _p = _loja(env)
        venda = S.venda_do_caixa(env, caixa.id)
        item = S.incluir_item(env, venda.id, carne.id, "1.2345", origem="balanca", leitura="1,235", estavel=True)
        assert item.quantidade == Decimal("1.235") and item.pesado is True
        assert item.origem_quantidade == "balanca" and item.balanca_estavel is True
        assert item.subtotal == Decimal("49.40")


# ---------------------------------------------------------------- desconto, suspensão e um caixa por terminal
def test_desconto_acima_do_limite_precisa_de_autorizacao(make_env, monkeypatch):
    with make_env("A") as env:
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        venda = S.venda_do_caixa(env, caixa.id)
        monkeypatch.setattr(S, "_pode", lambda env, perm: False)
        with pytest.raises(ValueError, match="autorização"):
            S.incluir_item(env, venda.id, arroz.id, 1, desconto_tipo="percentual", desconto_percentual=30)
        _liberar(monkeypatch, desconto=True)
        item = S.incluir_item(env, venda.id, arroz.id, 1, desconto_tipo="percentual", desconto_percentual=30)
        assert item.desconto == Decimal("3.00") and item.subtotal == Decimal("7.00")


def test_suspender_retomar_e_um_rascunho_por_terminal(make_env):
    with make_env("A") as env:
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 1))
        S.suspender(env, venda.id)
        outra = S.venda_do_caixa(env, caixa.id)                       # terminal livre: nova venda
        assert outra.id != venda.id
        S.incluir_item(env, outra.id, arroz.id, 1)                    # venda em andamento com itens bloqueia
        with pytest.raises(ValueError, match="já tem uma venda"):
            S.retomar(env, venda.id)
        S.descartar(env, outra.id)
        S.retomar(env, venda.id)
        assert env["pos.venda"].browse([venda.id]).estado == "rascunho"


def test_rascunho_vazio_da_tela_nao_bloqueia_retomar(make_env):
    # a tela do caixa abre um rascunho vazio sozinha; ele não pode impedir a retomada da venda suspensa
    with make_env("A") as env:
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 1))
        S.suspender(env, venda.id)
        vazia = S.venda_do_caixa(env, caixa.id)
        assert not S.totais(env, vazia.id)["itens"]
        S.retomar(env, venda.id)
        assert env["pos.venda"].browse([venda.id]).estado == "rascunho"
        assert env["pos.venda"].browse([vazia.id]).estado == "descartada"


def test_dois_caixas_operam_ao_mesmo_tempo_e_segundo_caixa_no_terminal_e_recusado(make_env):
    with make_env("A") as env:
        arroz = _produto(env)
        um, _s1, _p = _loja(env)
        dois, _s2, _p2 = _loja(env)
        v1 = _venda_com_itens(env, um, (arroz, 1))
        v2 = _venda_com_itens(env, dois, (arroz, 3))
        assert v1.id != v2.id
        assert S.totais(env, v2.id)["total_liquido"] == Decimal("30.00")
        with pytest.raises(ValueError, match="já tem um caixa aberto"):
            env["fin.sessao_caixa"].create({"caixa_id": um.id, "fundo_troco": "0"})


def test_caixa_fechado_nao_vende(make_env):
    with make_env("A") as env:
        _produto(env)
        caixa = env["fin.caixa"].create({"codigo": "CXF", "nome": "Fechado"})
        with pytest.raises(ValueError, match="fechado"):
            S.venda_do_caixa(env, caixa.id)


# ---------------------------------------------------------------- crediário
def test_crediario_cria_titulo_e_parcela_aberta(make_env):
    with make_env("A") as env:
        crediario = _forma(env, "crediario", "Crediário (loja)")
        arroz = _produto(env)
        cliente = env["core.parceiro"].create({"nome": "Maria Teste"})
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 2))
        S.definir_cliente(env, venda.id, cliente.id)
        S.finalizar(env, venda.id, [{"forma_id": crediario.id, "valor": "20.00"}])
        pag = list(env["pos.pagamento"].search(Filter.eq("venda_id", venda.id), limit=1))[0]
        assert pag.movimento_id and pag.parcela_id
        titulo = env["fin.movimento"].browse([pag.movimento_id])
        assert titulo.tipo == "venda" and titulo.valor_total == Decimal("20.00")
        parcela = env["fin.parcela"].browse([pag.parcela_id])
        assert parcela.situacao == "aberta" and parcela.valor == Decimal("20.00")
        assert parcela.movimento_id == titulo.id


def test_crediario_sem_cliente_e_recusado(make_env):
    with make_env("A") as env:
        crediario = _forma(env, "crediario", "Crediário (loja)")
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 1))
        with pytest.raises(ValueError, match="cliente"):
            S.finalizar(env, venda.id, [{"forma_id": crediario.id, "valor": "10.00"}])


# ---------------------------------------------------------------- cancelamento
def test_cancelar_sem_permissao_e_recusado(make_env, monkeypatch):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 1))
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "10.00"}])
        monkeypatch.setattr(S, "_pode", lambda env, perm: False)
        with pytest.raises(ValueError, match="não pode cancelar"):
            S.cancelar(env, venda.id, "Cliente desistiu da compra, sem problema.")


def test_cancelar_exige_justificativa_de_15_a_255(make_env, monkeypatch):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 1))
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "10.00"}])
        _liberar(monkeypatch)
        with pytest.raises(ValueError, match="15 e 255"):
            S.cancelar(env, venda.id, "curta demais")
        with pytest.raises(ValueError, match="15 e 255"):
            S.cancelar(env, venda.id, "x" * 256)


def test_cancelar_estorna_estoque_pagamento_e_grava_log(make_env, monkeypatch):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao, ponto = _loja(env)
        _estoque(env, arroz, ponto, 5)
        venda = _venda_com_itens(env, caixa, (arroz, 2))
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "20.00"}])
        assert env["pos.venda"].browse([venda.id]).movimento_id          # fechar a venda registra a fatura
        assert _saldo(env, arroz, ponto) == Decimal("3")
        _liberar(monkeypatch)
        S.cancelar(env, venda.id, "Cliente desistiu da compra, sem problema.")
        v = env["pos.venda"].browse([venda.id])
        assert v.estado == "cancelada" and v.justificativa.startswith("Cliente desistiu")
        assert _saldo(env, arroz, ponto) == Decimal("5")
        estornos = list(env["fin.movimento_caixa"].search(Filter.and_(Filter.eq("sessao_id", sessao.id),
                                                                 Filter.eq("tipo", "estorno")), limit=5))
        assert len(estornos) == 1 and estornos[0].valor == Decimal("20.00")
        logs = env["pos.log"].search(Filter.and_(Filter.eq("venda_id", venda.id), Filter.eq("tipo", "cancelamento")), limit=2)
        assert len(logs) == 1


def test_cancelar_recebido_do_crediario_e_recusado(make_env, monkeypatch):
    with make_env("A") as env:
        crediario = _forma(env, "crediario", "Crediário (loja)")
        arroz = _produto(env)
        cliente = env["core.parceiro"].create({"nome": "José Teste"})
        caixa, _s, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 1))
        S.definir_cliente(env, venda.id, cliente.id)
        S.finalizar(env, venda.id, [{"forma_id": crediario.id, "valor": "10.00"}])
        pag = list(env["pos.pagamento"].search(Filter.eq("venda_id", venda.id), limit=1))[0]
        env["fin.parcela"].browse([pag.parcela_id]).write({"pago": Decimal("4.00")})
        _liberar(monkeypatch)
        with pytest.raises(ValueError, match="Já há recebimento"):
            S.cancelar(env, venda.id, "Cliente desistiu da compra, sem problema.")


# ---------------------------------------------------------------- sangria, suprimento e fechamento
def test_sangria_exige_motivo_e_suprimento_entra(make_env):
    with make_env("A") as env:
        caixa, sessao, _p = _loja(env)
        with pytest.raises(ValueError, match="motivo"):
            S.sangria(env, sessao.id, "50.00", "ab")
        mov = S.sangria(env, sessao.id, "50.00", "Retirada para o cofre")
        assert mov.tipo == "sangria" and mov.valor == Decimal("50.00")
        S.suprimento(env, sessao.id, "20.00", "Troco reforçado")
        assert env["pos.log"].search_count(Filter.eq("sessao_id", sessao.id)) == 2


def test_fechamento_por_forma_registra_diferenca(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        arroz = _produto(env)
        caixa, sessao, _p = _loja(env)
        venda = _venda_com_itens(env, caixa, (arroz, 2))
        S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": "20.00"}])
        # sistema em dinheiro: fundo 100,00 + venda 20,00 = 120,00; contado 119,00 → diferença -1,00
        linhas = S.fechar_sessao(env, sessao.id, {dinheiro.id: Decimal("119.00")})
        linha = next(l for l in linhas if l["forma_id"] == dinheiro.id)
        assert linha["valor_sistema"] == Decimal("120.00") and linha["diferenca"] == Decimal("-1.00")
        assert env["fin.sessao_caixa"].browse([sessao.id]).estado == "fechada"
        conf = list(env["fin.sessao_forma"].search(Filter.eq("sessao_id", sessao.id), limit=5))
        assert len(conf) == 1 and conf[0].diferenca == Decimal("-1.00")


def test_fechamento_sem_diferenca_e_caixa_fechado_nao_recebe_venda(make_env):
    with make_env("A") as env:
        dinheiro = _forma(env, "dinheiro", "Dinheiro")
        _produto(env)
        caixa, sessao, _p = _loja(env)
        S.fechar_sessao(env, sessao.id, {dinheiro.id: Decimal("100.00")})
        assert env["fin.sessao_caixa"].browse([sessao.id]).estado == "fechada"
        with pytest.raises(ValueError, match="fechado"):
            S.venda_do_caixa(env, caixa.id)


# ---------------------------------------------------------------- telas
def test_tela_do_caixa_e_fechamento_abrem(make_env, monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = c.get("/pdv")
        assert r.status_code == 200 and "PDV Varejo" in r.text
        r = c.get(f"/pdv/caixa/{uuid.uuid4()}")
        assert r.status_code in (200, 303)                     # caixa que não existe volta para a lista
