"""Loja de roupas, Fase B: a variação (um core.produto com SKU próprio) é vendida no PDV de varejo pelo fluxo de sempre.

Modelo com grupo de tributação → variação herda a tributação → venda no caixa → baixa de estoque uma vez só, pedido e
fatura da empresa, e a NFC-e montada (sem enviar à SEFAZ) com NCM, CFOP e CST. Empresa A em Porto Velho/RO, regime
normal (CRT 3), ajustada dentro da transação do teste."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_loja_roupas import servico as L
from mooduo.addons.mooduo_pos_retail import servico as S
from mooduo.addons.mooduo_settings.models import set_values
from mooduo.orm import Filter

from .test_loja_roupas_fase_a import _modelo
from .test_pdv_fluxo import _estoque, _forma, _loja, _saldo

EMISSAO = dt.datetime(2026, 11, 24, 10, tzinfo=dt.timezone(dt.timedelta(hours=-4)))


def _empresa_fiscal(env):
    env.conn.execute("UPDATE core_company SET uf='RO', municipio_ibge='1100205', municipio='Porto Velho', "
                     "regime_tributario='normal', inscricao_estadual='00000000000000', cnpj='12345678000195', "
                     "logradouro='RUA TESTE', numero='100', bairro='CENTRO', cep='76800000' WHERE id=%s",
                     (env.company_id,))
    env.conn.execute("UPDATE clientes_estado SET ibs_aliquota=0.1 WHERE codigo='RO'")
    env.conn.execute("UPDATE clientes_cidade SET ibs_aliquota=0 WHERE codigo_ibge='1100205'")


def _grupo(env):
    return env["fiscal.grupo_tributacao"].create({
        "nome": "Vestuário tributado", "origem_mercadoria": "0", "cfop_saida": "5102", "icms_cst_csosn": "00",
        "icms_aliquota": "17.5", "pis_cst_saida": "01", "pis_percentual_saida": D("1.65"), "cofins_cst_saida": "01",
        "cofins_percentual_saida": D("7.6"), "ibs_cbs_cst": "000", "ibs_cbs_classe_tributaria": "000001",
        "cbs_percentual": D("0.9")})


def _variacao(env, cor="Azul", tamanho="M"):
    """Modelo com grupo de tributação e a variação pedida gerada; devolve (grupo, modelo, produto da variação)."""
    _empresa_fiscal(env)
    grupo = _grupo(env)
    modelo = _modelo(env, grupo_tributacao_id=grupo.id)
    v = L.gerar_variacoes(env, modelo.id, cores=[cor], tamanhos=[tamanho])["criadas"][0]
    return grupo, modelo, env["core.produto"].browse([v.produto_id])


def _vender(env, caixa, produto, qtd):
    venda = S.venda_do_caixa(env, caixa.id)
    S.incluir_item(env, venda.id, produto.id, qtd)
    total = S.totais(env, venda.id)["total_liquido"]
    dinheiro = _forma(env, "dinheiro", "Dinheiro")
    S.finalizar(env, venda.id, [{"forma_id": dinheiro.id, "valor": str(total), "valor_recebido": str(total)}])
    return env["pos.venda"].browse([venda.id]), total


# --------------------------------------------------------------------------- tributação herdada
def test_variacao_herda_a_tributacao_do_grupo_do_modelo(make_env):
    with make_env("A") as env:
        grupo, modelo, p = _variacao(env)
        assert modelo.grupo_tributacao_id == grupo.id
        assert p.grupo_tributacao_id == grupo.id and p.ncm_id == modelo.ncm_id
        assert (p.cfop_saida, p.icms_cst_csosn, p.pis_cst_saida, p.cofins_cst_saida) == ("5102", "00", "01", "01")
        assert p.origem_mercadoria == "0"


def test_modelo_sem_grupo_continua_gerando_variacao_pelo_ncm(make_env):
    with make_env("A") as env:
        modelo = _modelo(env)
        assert not modelo.grupo_tributacao_id
        v = L.gerar_variacoes(env, modelo.id, cores=["Azul"], tamanhos=["P"])["criadas"][0]
        p = env["core.produto"].browse([v.produto_id])
        assert p.ncm_id == modelo.ncm_id and not p.grupo_tributacao_id


# --------------------------------------------------------------------------- busca no caixa
def test_busca_do_caixa_acha_a_variacao_pelo_sku_com_cor_e_tamanho(make_env):
    import mooduo.web.app  # noqa: F401  (carrega o app antes das telas)
    from mooduo.web.pdv_web import _produtos_busca

    with make_env("A") as env:
        _g, _m, p = _variacao(env)
        achados = _produtos_busca(env, p.sku.lower())
        assert [a["id"] for a in achados] == [str(p.id)]
        assert achados[0]["nome"] == "Camiseta Básica Azul M" and achados[0]["preco"] == D("49.90")


# --------------------------------------------------------------------------- venda de ponta a ponta
def test_venda_da_variacao_no_pdv_baixa_estoque_fatura_e_monta_a_nfce(make_env):
    with make_env("A") as env:
        _g, _m, p = _variacao(env)
        caixa, _sessao, ponto = _loja(env)
        _estoque(env, p, ponto, 5)

        venda, total = _vender(env, caixa, p, 2)
        assert venda.estado == "paga" and total == D("99.80")

        # estoque: uma saída de 2 da venda do PDV, ligada ao item
        movs = list(env["estoque.movimento"].search(Filter.eq("produto_id", p.id), limit=100))
        saidas = [m for m in movs if m.tipo == "saida"]
        assert len(saidas) == 1 and saidas[0].quantidade == D("-2")
        assert (saidas[0].origem, saidas[0].origem_id) == ("pos.venda", venda.id)
        item = list(env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), limit=5))[0]
        assert item.movimento_estoque_id == saidas[0].id and item.codigo == p.sku

        # pedido e fatura da empresa, lançados pelo mesmo fluxo do PDV
        mov = env["fin.movimento"].browse([venda.movimento_id])
        assert mov and mov.estado == "lancado" and mov.company_id == env.company_id
        assert mov.origem == f"PDV {venda.numero}"
        pedido = env["venda.pedido"].search(Filter.eq("ref", venda.numero), limit=1)
        assert pedido and pedido.company_id == env.company_id
        linhas = list(env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id), limit=10))
        assert [(ln.produto_id, D(str(ln.quantidade))) for ln in linhas if ln.produto_id] == [(p.id, D("2"))]

        # a fatura reconhece a baixa do PDV: nada baixado de novo
        assert _saldo(env, p, ponto) == D("3")
        assert len(movs) == 2                                     # a entrada do teste e a saída da venda

        # NFC-e montada (sem SEFAZ) com o que veio do grupo de tributação
        nf = FT.montar_nota_do_pdv(env, venda.id, emissao=EMISSAO, serie=1, numero=1)
        it = nf.itens[0]
        assert nf.modelo == 65 and len(nf.itens) == 1
        assert (it.codigo, it.ncm, it.cfop) == (p.sku, "61091000", "5102")
        assert it.icms["cst"] == "00" and it.pis["cst"] == "01" and it.cofins["cst"] == "01"
        assert sum((i.valor_produto - i.desconto for i in nf.itens), D("0")) == total


def test_variacao_sem_saldo_e_recusada_com_bloqueio_ligado(make_env):
    with make_env("A") as env:
        set_values(env, {"pdv.estoque_negativo": "bloquear"})
        _g, _m, p = _variacao(env)
        caixa, _sessao, ponto = _loja(env)
        assert _saldo(env, p, ponto) == D("0")
        venda = S.venda_do_caixa(env, caixa.id)
        with pytest.raises(ValueError, match="Sem estoque"):
            S.incluir_item(env, venda.id, p.id, 1)
        assert not env["pos.venda_item"].search(Filter.eq("venda_id", venda.id), limit=1)
        assert not env["estoque.movimento"].search(Filter.eq("produto_id", p.id), limit=1)
