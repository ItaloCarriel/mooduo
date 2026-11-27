"""Ajuste manual de estoque: motivo obrigatório, custo médio e lançamento contábil por motivo (com estorno de crédito)."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo import clock
from mooduo.addons.mooduo_estoque import servico as E
from mooduo.addons.mooduo_financeiro import lancamentos_auto as L
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_financeiro.custo import credito_por_unidade, custo_medio
from mooduo.orm import Filter
from tests.test_entrada import _produto
from tests.test_fatura import _partidas

ESTOQUE_00 = R.TIPOS["00"].estoque


def _tipo(env, codigo):
    return env["catalogo.tipo_produto"].search(Filter.and_(Filter.eq("codigo", codigo), Filter.is_null("company_id")), limit=1)


def _regime(env, regime):
    env["core.company"].browse([env.company_id]).write({"regime_tributario": regime})
    R.limpar_cache(env)


def _ponto(env):
    from mooduo.addons.mooduo_entrada.importacao import ponto_padrao

    return ponto_padrao(env)


def _entrada(env, prod, qtd, custo, *, icms=None, pis=None, cofins=None, nota=True):
    """Entrada no livro de estoque com custo; com crédito, também uma NF-e confirmada que o explica."""
    env["estoque.movimento"].create({"ponto_id": _ponto(env).id, "produto_id": prod.id, "tipo": "entrada",
                                     "quantidade": D(str(qtd)), "custo_unitario": D(str(custo)), "origem": "teste",
                                     "criado_em": clock.now()})
    if nota and icms is not None:
        n = env["entrada.nota"].create({"chave": f"CH{prod.sku}{qtd}{custo}"[:44], "estado": "confirmada"})
        env["entrada.item"].create({"nota_id": n.id, "n": 1, "produto_id": prod.id, "qtd_estoque": D(str(qtd)),
                                    "icms_credito": D(str(icms)), "pis_credito": D(str(pis or 0)),
                                    "cofins_credito": D(str(cofins or 0))})


def _ajuste(env, prod, tipo, qtd, motivo_ajuste):
    E.lancar(env, produto_id=prod.id, tipo=tipo, quantidade_=D(str(qtd)), motivo="ajuste", motivo_ajuste=motivo_ajuste)
    movs = [m for m in env["estoque.movimento"].search(Filter.eq("produto_id", prod.id), limit=100)
            if m.motivo_ajuste == motivo_ajuste]
    return movs[-1]


def _auto(env, codigo, chave):
    return list(env["fin.movimento"].search(Filter.eq("ref", L.referencia(codigo, chave)), limit=10))


def _linhas(env, mov):
    return [(c, d, k) for c, d, k, _t in _partidas(env, mov)]


def _produto_00(env, sku, **kw):
    R.semear_tipos(env)
    return _produto(env, sku, valor_compra=D("4.00"), tipo_produto=_tipo(env, "00").id, **kw)


# --------------------------------------------------------------------------- motivo obrigatório
def test_motivo_e_motivo_do_ajuste_sao_obrigatorios_e_coerentes_com_o_sentido(make_env):
    with make_env("C") as env:
        prod = _produto(env, "OBR-1")
        _entrada(env, prod, 5, 10, nota=False)
        with pytest.raises(E.EstoqueErro, match="motivo do lançamento"):
            E.lancar(env, produto_id=prod.id, tipo="saida", quantidade_=D("1"))
        with pytest.raises(E.EstoqueErro, match="motivo do ajuste"):
            E.lancar(env, produto_id=prod.id, tipo="saida", quantidade_=D("1"), motivo="ajuste")
        with pytest.raises(E.EstoqueErro, match="não vale para saída"):
            E.lancar(env, produto_id=prod.id, tipo="saida", quantidade_=D("1"), motivo="ajuste", motivo_ajuste="sobra")
        with pytest.raises(E.EstoqueErro, match="não vale para entrada"):
            E.lancar(env, produto_id=prod.id, tipo="entrada", quantidade_=D("1"), motivo="ajuste", motivo_ajuste="roubo_furto")
        E.lancar(env, produto_id=prod.id, tipo="saida", quantidade_=D("1"), motivo="perda")      # nome antigo ainda entra
        assert _ajuste(env, prod, "saida", 1, "vencimento").motivo == "ajuste"


def test_banco_recusa_ajuste_sem_motivo_do_ajuste(make_env):
    with make_env("C") as env:
        prod = _produto(env, "OBR-2")
        base = {"ponto_id": _ponto(env).id, "produto_id": prod.id, "tipo": "saida", "quantidade": D("-1"),
                "origem": "manual", "criado_em": clock.now()}
        with pytest.raises(Exception, match="ajuste_exige_motivo"), env.conn.transaction():
            env["estoque.movimento"].create({**base, "motivo": "ajuste"})
        with pytest.raises(Exception, match="escolha uma das opções"), env.conn.transaction():
            env["estoque.movimento"].create({**base, "motivo": "ajuste", "motivo_ajuste": "outro"})


# --------------------------------------------------------------------------- custo médio
def test_custo_medio_e_movel_e_o_ajuste_grava_o_custo_do_momento(make_env):
    with make_env("C") as env:
        prod = _produto(env, "CM-1", valor_compra=D("99.00"))
        assert custo_medio(env, prod.id) == D("99.000000")                  # sem entrada: último valor de compra
        _entrada(env, prod, 10, 10, nota=False)
        _entrada(env, prod, 10, 20, nota=False)
        assert custo_medio(env, prod.id) == D("15.000000")
        mov = _ajuste(env, prod, "saida", 5, "perda_quebra")
        assert mov.custo_unitario == D("15.000000") and custo_medio(env, prod.id) == D("15.000000")
        _entrada(env, prod, 15, 30, nota=False)                             # saldo 15 a 15 + 15 a 30 = média 22,50
        assert custo_medio(env, prod.id) == D("22.500000")


# --------------------------------------------------------------------------- lançamento por motivo
def test_perda_no_presumido_baixa_pelo_custo_medio_e_estorna_so_o_icms(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "presumido")
        prod = _produto_00(env, "PRES-1")
        _entrada(env, prod, 10, 15, icms="12.00", pis="0.00")               # crédito de ICMS de 1,20 por unidade
        assert credito_por_unidade(env, prod.id)["icms"] == D("1.2")
        mov = _ajuste(env, prod, "saida", 2, "perda_quebra")
        [lan] = _auto(env, "perda_avaria_validade", mov.id)
        assert lan.estado == "lancado" and lan.origem == L.ORIGEM
        assert _linhas(env, lan) == [
            ("5.1.01.001.054", D("30.00"), D("0")), (ESTOQUE_00, D("0"), D("30.00")),                  # 2 × 15,00
            ("5.1.01.001.054", D("2.40"), D("0")), ("1.1.02.007.001", D("0"), D("2.40"))]              # 2 × 1,20 de ICMS
        L.lancar_estoque(env, mov)                                          # de novo: não duplica
        assert len(_auto(env, "perda_avaria_validade", mov.id)) == 1


def test_vencimento_e_roubo_no_real_estornam_icms_pis_e_cofins(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "real")
        prod = _produto_00(env, "REAL-1")
        _entrada(env, prod, 10, 15, icms="12.00", pis="1.65", cofins="7.60")
        venc = _ajuste(env, prod, "saida", 1, "vencimento")
        [lan] = _auto(env, "perda_vencimento", venc.id)
        assert _linhas(env, lan) == [
            ("5.1.01.001.057", D("15.00"), D("0")), (ESTOQUE_00, D("0"), D("15.00")),
            ("5.1.01.001.057", D("1.20"), D("0")), ("1.1.02.007.001", D("0"), D("1.20")),
            ("5.1.01.001.057", D("0.17"), D("0")), ("1.1.02.007.014", D("0"), D("0.17")),              # 1,65/10 = 0,165
            ("5.1.01.001.057", D("0.76"), D("0")), ("1.1.02.007.015", D("0"), D("0.76"))]
        roubo = _ajuste(env, prod, "saida", 2, "roubo_furto")
        [lan2] = _auto(env, "perda_roubo_furto", roubo.id)
        assert [c for c, d, _k in _linhas(env, lan2) if d] == ["5.1.01.001.058"] * 4
        assert sum(k for _c, _d, k in _linhas(env, lan2)) == D("30.00") + D("2.40") + D("0.33") + D("1.52")


def test_erro_de_contagem_e_consumo_interno_nao_estornam_credito(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "real")
        prod = _produto_00(env, "SEM-1")
        _entrada(env, prod, 10, 15, icms="12.00", pis="1.65", cofins="7.60")
        falta = _ajuste(env, prod, "saida", 1, "erro_contagem")
        [lan] = _auto(env, "inventario_falta", falta.id)
        assert _linhas(env, lan) == [("5.1.01.001.054", D("15.00"), D("0")), (ESTOQUE_00, D("0"), D("15.00"))]
        consumo = _ajuste(env, prod, "saida", 2, "consumo_interno")
        [lan2] = _auto(env, "consumo_interno", consumo.id)
        assert _linhas(env, lan2) == [("5.1.01.001.024", D("30.00"), D("0")), (ESTOQUE_00, D("0"), D("30.00"))]


def test_simples_nao_estorna_credito_e_sobra_credita_ganho_em_inventario(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "simples")
        prod = _produto_00(env, "SIMP-1")
        _entrada(env, prod, 10, 15, icms="12.00", pis="1.65", cofins="7.60")
        perda = _ajuste(env, prod, "saida", 1, "perda_quebra")
        [lan] = _auto(env, "perda_avaria_validade", perda.id)
        assert _linhas(env, lan) == [("5.1.01.001.054", D("15.00"), D("0")), (ESTOQUE_00, D("0"), D("15.00"))]
        sobra = _ajuste(env, prod, "entrada", 3, "sobra")
        [lan2] = _auto(env, "inventario_sobra", sobra.id)
        assert _linhas(env, lan2) == [(ESTOQUE_00, D("45.00"), D("0")), ("3.3.03.001.007", D("0"), D("45.00"))]
        contagem = _ajuste(env, prod, "entrada", 1, "erro_contagem")
        assert len(_auto(env, "inventario_sobra", contagem.id)) == 1


def test_item_sem_estoque_e_entrega_manual_nao_lancam(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        R.semear_tipos(env)
        consumo = _produto(env, "UC-9", valor_compra=D("4.00"), tipo_produto=_tipo(env, "07").id)
        _entrada(env, consumo, 5, 4, nota=False)
        mov = _ajuste(env, consumo, "saida", 1, "perda_quebra")
        assert not _auto(env, "perda_avaria_validade", mov.id)
        prod = _produto_00(env, "ENT-1")
        _entrada(env, prod, 5, 4, nota=False)
        E.lancar(env, produto_id=prod.id, tipo="saida", quantidade_=D("1"), motivo="entrega")
        [ent] = [m for m in env["estoque.movimento"].search(Filter.eq("produto_id", prod.id), limit=10) if m.motivo == "entrega"]
        assert env["fin.movimento"].search_count(Filter.ilike("ref", f"%{ent.id}")) == 0


def test_entrada_manual_por_compra_lanca_estoque_contra_fornecedores_pelo_custo_informado(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "presumido")
        prod = _produto_00(env, "COMP-MAN")
        forn = env["core.parceiro"].create({"nome": "Fornecedor manual", "tipo_pessoa": "juridica", "eh_fornecedor": True})
        E.lancar(env, produto_id=prod.id, tipo="entrada", quantidade_=D("5"), motivo="compra", parceiro_id=forn.id,
                 custo_unitario=D("4.50"))
        mov = [m for m in env["estoque.movimento"].search(Filter.eq("produto_id", prod.id), limit=10) if m.motivo == "compra"][-1]
        assert mov.custo_unitario == D("4.500000")
        [lanc] = env["fin.movimento"].search(Filter.eq("origem", f"ESTOQUE:{mov.id}"), limit=5)      # com fornecedor: fatura com título
        assert lanc.tipo == "compra" and lanc.estado == "lancado"
        partidas = _linhas(env, lanc)
        conta_forn = env["fin.conta"].browse([env["core.parceiro"].browse([forn.id]).conta_pagamento_id]).codigo
        assert (ESTOQUE_00, D("22.50"), D("0")) in partidas and (conta_forn, D("0"), D("22.50")) in partidas
        assert len(partidas) == 2                                              # sem NF-e não há crédito de imposto
        L.lancar_estoque(env, mov)                                              # de novo: não duplica
        assert len(env["fin.movimento"].search(Filter.eq("origem", f"ESTOQUE:{mov.id}"), limit=5)) == 1
        assert _auto(env, "compra_manual", mov.id) == []
        # sem custo informado vale o custo médio (4,50 da entrada acima)
        E.lancar(env, produto_id=prod.id, tipo="entrada", quantidade_=D("2"), motivo="compra")
        m2 = [m for m in env["estoque.movimento"].search(Filter.eq("produto_id", prod.id), limit=10) if m.motivo == "compra"]
        novo = next(m for m in m2 if m.id != mov.id)
        [l2] = _auto(env, "compra_manual", novo.id)
        assert (ESTOQUE_00, D("9.00"), D("0")) in _linhas(env, l2)
