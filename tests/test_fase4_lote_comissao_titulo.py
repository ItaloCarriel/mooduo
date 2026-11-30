"""Fase 4: lote/FEFO na baixa e na devolução, comissão estornada na devolução de venda, ST e custos adicionais na
devolução de compra e título a pagar da entrada manual de compra."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import pytest

from mooduo import clock
from mooduo.addons.mooduo_estoque import servico as E
from mooduo.addons.mooduo_fatura import devolucao as DV
from mooduo.addons.mooduo_fatura import estoque as FE
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import lancamentos_auto as L          # instala o gancho dos lançamentos automáticos
from mooduo.orm import Filter
from mooduo.addons.mooduo_financeiro import plano_padrao
from tests.test_devolucao_modulos import _imposto_por_conta, _por_conta
from tests.test_entrada import _produto
from tests.test_estoque_ajuste_contabil import ESTOQUE_00, _produto_00
from tests.test_fatura import _cliente, _partidas

Z = D("0")


def _ponto(env):
    from mooduo.addons.mooduo_entrada.importacao import ponto_padrao

    return ponto_padrao(env)


def _entrada_lote(env, prod, qtd, lote, validade, custo="4.00", origem="teste", chave=None):
    return env["estoque.movimento"].create({
        "ponto_id": _ponto(env).id, "produto_id": prod.id, "tipo": "entrada", "quantidade": D(str(qtd)),
        "custo_unitario": D(str(custo)), "origem": origem, "chave": chave, "lote": lote, "validade": validade,
        "criado_em": clock.now()})


def _saldos(env, prod):
    return {x["lote"]: x["saldo"] for x in FE._lotes_fefo(env, prod.id, _ponto(env).id)}


def _venda_de(env, cli, prod, qtd, preco="10", vendedor=None, comissao=None):
    dados = {"parceiro_id": cli.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Item", "quantidade": D(str(qtd)), "preco_unitario": D(preco)})]}
    if vendedor:
        dados.update({"vendedor_id": vendedor.id, "comissao_percentual": D(str(comissao))})
    return F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, env["venda.pedido"].create(dados))))


def _linha(env, fat):
    return next(i["linha_id"] for i in DV.itens_devolviveis(env, fat.id))


# --------------------------------------------------------------------------- lote e validade
def test_venda_baixa_pelo_lote_que_vence_primeiro_repartindo_entre_lotes(make_env):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "F4-LOTE-1", valor_compra=D("4.00"), controla_lote=True)
        _entrada_lote(env, prod, 5, "L-NOVO", dt.date(2028, 1, 31))
        _entrada_lote(env, prod, 4, "L-VELHO", dt.date(2027, 3, 31))
        fat = _venda_de(env, cli, prod, 6)
        saidas = {m.lote: (m.quantidade, m.validade) for m in env["estoque.movimento"].search(
            Filter.and_(Filter.eq("origem", FE.ORIGEM_VENDA), Filter.eq("origem_id", fat.id)), limit=10)}
        assert saidas == {"L-VELHO": (D("-4"), dt.date(2027, 3, 31)), "L-NOVO": (D("-2"), dt.date(2028, 1, 31))}
        assert _saldos(env, prod) == {"L-NOVO": D("3")}
        assert E.saldo(env, prod.id) == D("3")
        assert FE.acompanhar(env, env["fin.movimento"].browse([fat.id])) == 0                   # idempotente


def test_devolucao_de_venda_volta_ao_lote_de_origem_e_o_estorno_repete_lote_e_validade(make_env):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "F4-LOTE-2", valor_compra=D("4.00"), controla_lote=True)
        _entrada_lote(env, prod, 5, "L-NOVO", dt.date(2028, 1, 31))
        _entrada_lote(env, prod, 4, "L-VELHO", dt.date(2027, 3, 31))
        fat = _venda_de(env, cli, prod, 6)                                   # 4 do velho + 2 do novo
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "5"}, "Produto com defeito")
        voltou = {m.lote: (m.quantidade, m.validade) for m in env["estoque.movimento"].search(
            Filter.and_(Filter.eq("origem", FE.ORIGEM_DEV_VENDA), Filter.eq("origem_id", dev.id)), limit=10)}
        assert sum(q for q, _v in voltou.values()) == D("5") and set(voltou) == {"L-VELHO", "L-NOVO"}
        assert all(v is not None for _q, v in voltou.values())
        assert sum(_saldos(env, prod).values()) == D("8")
        # a devolução ainda comporta 1 (venda de 6, devolvidos 5)
        with pytest.raises(DV.DevolucaoErro, match="só dá para devolver 1"):
            DV.devolver(env, fat.id, {_linha(env, fat): "2"}, "Produto com defeito")
        DV.estornar_devolucao(env, dev.id)
        assert E.saldo(env, prod.id) == D("3")
        assert _saldos(env, prod) == {"L-NOVO": D("3")}                      # o estorno tirou dos mesmos lotes


def test_estorno_da_venda_devolve_ao_mesmo_lote(make_env):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "F4-LOTE-3", valor_compra=D("4.00"), controla_lote=True)
        _entrada_lote(env, prod, 3, "L-A", dt.date(2027, 6, 30))
        fat = _venda_de(env, cli, prod, 2)
        assert _saldos(env, prod) == {"L-A": D("1")}
        F.estornar_movimento(env, fat)
        assert _saldos(env, prod) == {"L-A": D("3")}
        volta = [m for m in env["estoque.movimento"].search(Filter.eq("produto_id", prod.id), limit=20) if m.estornado_de]
        assert [(m.lote, m.validade, m.quantidade) for m in volta] == [("L-A", dt.date(2027, 6, 30), D("2"))]


def test_produto_sem_controle_de_lote_continua_igual(make_env):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "F4-SEM-LOTE", valor_compra=D("4.00"))
        _entrada_lote(env, prod, 5, None, None)
        fat = _venda_de(env, cli, prod, 2)
        [m] = env["estoque.movimento"].search(Filter.and_(Filter.eq("origem", FE.ORIGEM_VENDA), Filter.eq("origem_id", fat.id)), limit=5)
        assert m.lote is None and m.quantidade == D("-2")


def test_produto_com_lote_sem_lote_de_origem_nao_inventa_entrada(make_env):
    with make_env("A") as env:
        cli, prod = _cliente(env), _produto(env, "F4-LOTE-4", valor_compra=D("4.00"), controla_lote=True)
        _entrada_lote(env, prod, 2, "L-X", dt.date(2027, 6, 30))
        fat = _venda_de(env, cli, prod, 2)
        # a baixa foi feita antes da regra e sem lote: apaga o lote para simular
        env.conn.execute("UPDATE estoque_movimento SET lote = NULL, validade = NULL WHERE origem = %s AND origem_id = %s",
                         (FE.ORIGEM_VENDA, fat.id))
        antes = E.saldo(env, prod.id)
        DV.devolver(env, fat.id, {_linha(env, fat): "1"}, "Produto com defeito")
        assert E.saldo(env, prod.id) == antes                                # não volta sem saber o lote


# --------------------------------------------------------------------------- comissão
def _vendedor(env):
    return env["core.parceiro"].create({"nome": "Vendedor Fulano", "tipo_pessoa": "fisica", "eh_funcionario": True,
                                        "eh_vendedor": True})


def _comissao_linhas(env, mov):
    return list(env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", mov.id), Filter.eq("tipo_linha", "comissao")),
                                                  order="sequencia", limit=20))


def test_devolucao_de_venda_estorna_a_comissao_proporcional_e_fechar_zera(make_env):
    with make_env("A") as env:
        cli, vend, prod = _cliente(env), _vendedor(env), _produto(env, "F4-COM-1", valor_compra=D("4.00"))
        env["estoque.movimento"].create({"ponto_id": _ponto(env).id, "produto_id": prod.id, "tipo": "entrada", "quantidade": D("20"),
                                         "custo_unitario": D("4"), "origem": "teste", "criado_em": clock.now()})
        fat = _venda_de(env, cli, prod, 10, "15", vendedor=vend, comissao=10)         # 150 → comissão 15
        assert fat.comissao_valor == D("15.00")
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "4"}, "Produto com defeito")   # 60 de 150 = 40% → 6,00
        deb = [ln for ln in _comissao_linhas(env, dev) if ln.debito > 0]
        cre = [ln for ln in _comissao_linhas(env, dev) if ln.credito > 0]
        assert len(deb) == len(cre) == 1 and deb[0].debito == cre[0].credito == D("6.00")
        assert deb[0].parceiro_id == vend.id
        assert sum(d - k for _c, d, k, _t in _partidas(env, dev)) == Z
        # a comissão a faturar cai para 9,00
        prov = next(ln for ln in _comissao_linhas(env, fat) if ln.credito > 0)
        assert F.comissao_liquida(env, prov) == D("9.00")
        dev2 = DV.devolver(env, fat.id, {_linha(env, fat): "6"}, "Produto com defeito")   # fecha: 90 → 9,00 (soma 15,00)
        assert sum(ln.debito for ln in _comissao_linhas(env, dev2) if ln.debito > 0) == D("9.00")
        assert F.comissao_liquida(env, prov) == Z
        with pytest.raises(F.FaturaErro, match="estornada por devolução"):
            F.gerar_fatura_comissao(env, [prov.id])
        # estornar a última devolução devolve a comissão ao vendedor e o documento do estorno não é comissão a faturar
        DV.estornar_devolucao(env, dev2.id)
        assert F.comissao_liquida(env, prov) == D("9.00")
        a_faturar = [ln.movimento_id for ln in env["fin.movimento_linha"].search(
            Filter.and_(Filter.eq("tipo_linha", "comissao"), Filter.gt("credito", 0), Filter.is_null("comissao_fatura_id")), limit=50)]
        assert fat.id in a_faturar and not any(env["fin.movimento"].browse([m]).estorno_de for m in a_faturar)   # o estorno não entra na lista
        [fc] = F.gerar_fatura_comissao(env, [prov.id])
        assert sum(ln.credito for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", fc.id), limit=10)) == D("9.00")


def _debitos(env, vend):
    return F.debitos_de_comissao_abertos(env, vend.id)


def test_comissao_ja_faturada_vira_debito_do_vendedor_desconta_na_proxima_e_o_estorno_desfaz(make_env):
    with make_env("A") as env:
        cli, vend, prod = _cliente(env), _vendedor(env), _produto(env, "F4-COM-2", valor_compra=D("4.00"))
        env["estoque.movimento"].create({"ponto_id": _ponto(env).id, "produto_id": prod.id, "tipo": "entrada", "quantidade": D("40"),
                                         "custo_unitario": D("4"), "origem": "teste", "criado_em": clock.now()})
        fat = _venda_de(env, cli, prod, 10, "15", vendedor=vend, comissao=10)          # comissão 15,00
        prov = next(ln for ln in _comissao_linhas(env, fat) if ln.credito > 0)
        F.lancar(env, F.gerar_fatura_comissao(env, [prov.id])[0])                    # já virou fatura do vendedor
        dev1 = DV.devolver(env, fat.id, {_linha(env, fat): "4"}, "Produto com defeito")   # 60 de 150 → 6,00
        assert _comissao_linhas(env, dev1) == []                                       # a provisão não é mexida
        [deb1] = env["fin.movimento"].search(Filter.eq("ref", L.referencia("comissao_debito", dev1.id)), limit=5)
        assert deb1.tipo == "lancamento" and deb1.estado == "lancado" and deb1.parceiro_id == vend.id
        assert deb1.origem == F.ORIGEM_DEBITO_COMISSAO and deb1.valor_total == D("6.00")
        [parc] = _debitos(env, vend)
        assert parc.saldo == D("6.00") and parc.parceiro_id == vend.id
        partidas = {(c, d, k) for c, d, k, _t in _partidas(env, deb1)}
        assert len(partidas) == 2 and sum(d - k for _c, d, k, _t in _partidas(env, deb1)) == Z
        assert (F.conta_do_parceiro(env, vend.id, "receber").codigo, D("6.00"), Z) in partidas
        assert (F.conta(env, "despesa_comissao").codigo, Z, D("6.00")) in partidas
        assert DV._debito_da_comissao(env, env["fin.movimento"].browse([dev1.id]), fat).id == deb1.id      # idempotente
        assert len(env["fin.movimento"].search(Filter.eq("origem", F.ORIGEM_DEBITO_COMISSAO), limit=10)) == 1
        # estornar a devolução desfaz o débito
        DV.estornar_devolucao(env, dev1.id)
        assert _debitos(env, vend) == [] and env["fin.movimento"].browse([deb1.id]).estornado
        dev1 = DV.devolver(env, fat.id, {_linha(env, fat): "4"}, "Produto com defeito")   # de novo: 6,00 outra vez, não 12
        dev2 = DV.devolver(env, fat.id, {_linha(env, fat): "6"}, "Produto com defeito")   # fecha a venda: sobram 9,00
        assert sorted(p.saldo for p in _debitos(env, vend)) == [D("6.00"), D("9.00")]
        # a próxima comissão do vendedor desconta os 15,00 de débito (comissão de 20,00 → paga 5,00)
        fat2 = _venda_de(env, cli, prod, 10, "20", vendedor=vend, comissao=10)
        prov2 = next(ln for ln in _comissao_linhas(env, fat2) if ln.credito > 0)
        [fc] = F.gerar_fatura_comissao(env, [prov2.id])
        fc = F.lancar(env, fc)
        ps = {(c, d, k) for c, d, k, _t in _partidas(env, fc)}
        pagar = F.conta_do_parceiro(env, vend.id, "pagar").codigo
        assert (pagar, Z, D("5.00")) in ps and sum(d - k for _c, d, k, _t in _partidas(env, fc)) == Z
        assert _debitos(env, vend) == []
        with pytest.raises(DV.DevolucaoErro, match="débito de comissão"):
            DV.estornar_devolucao(env, dev1.id)                                       # já descontado
        # estornar a fatura de comissão reabre o débito; aí a devolução pode ser estornada
        F.estornar_movimento(env, fc)
        assert sorted(p.saldo for p in _debitos(env, vend)) == [D("6.00"), D("9.00")]
        DV.estornar_devolucao(env, dev2.id)
        assert [p.saldo for p in _debitos(env, vend)] == [D("6.00")]


def test_debito_do_vendedor_aparece_em_comissoes_e_sem_proxima_fica_a_receber(make_env):
    from pathlib import Path

    from mooduo import views
    from mooduo.web import app as web

    todas = views.file_views(Path(web.__file__).resolve().parents[1] / "addons")
    arch, _p, _e = views.resolve(None, "fin.movimento", "search", views=todas)
    assert "debitos_comissao" in {f.get("name") for f in arch.iter("filter")}
    assert ("Débitos de comissão", "/financeiro/movimentos?f=debitos_comissao") in next(
        g for a in web.APPS if a["key"] == "financeiro" for g in a["menus"] if isinstance(g, tuple) and isinstance(g[1], list)
        and any(i[0] == "Comissões a faturar" for i in g[1]))[1]
    with make_env("A") as env:
        cli, vend, prod = _cliente(env), _vendedor(env), _produto(env, "F4-COM-3", valor_compra=D("4.00"))
        env["estoque.movimento"].create({"ponto_id": _ponto(env).id, "produto_id": prod.id, "tipo": "entrada", "quantidade": D("20"),
                                         "custo_unitario": D("4"), "origem": "teste", "criado_em": clock.now()})
        fat = _venda_de(env, cli, prod, 10, "15", vendedor=vend, comissao=10)
        prov = next(ln for ln in _comissao_linhas(env, fat) if ln.credito > 0)
        F.lancar(env, F.gerar_fatura_comissao(env, [prov.id])[0])
        DV.devolver(env, fat.id, {_linha(env, fat): "2"}, "Produto com defeito")          # 30 de 150 → 3,00
        [p] = _debitos(env, vend)
        assert p.situacao == "aberta" and p.saldo == D("3.00")                            # sem próxima: título a receber do vendedor
        diario = F.diarios_de_pagamento(env)[0]
        linha = next(ln for ln in env["fin.movimento_linha"].search(Filter.eq("movimento_id", p.movimento_id), limit=5)
                     if ln.tipo_linha == "contrapartida")
        F.pagar_ou_receber(env, linha.id, diario.id)                                       # recebe do vendedor
        assert _debitos(env, vend) == []


# --------------------------------------------------------------------------- devolução de compra: ST e custos
def _compra_com_st(env):
    """Fatura de fornecedor montada à mão: item de 100 (frete, seguro, outras e IPI já dentro do valor), crédito de ICMS de
    12 e ICMS ST apurado de 18, como a compra por NF-e lança (partidas de imposto a partir da sequência 8000)."""
    forn = env["core.parceiro"].create({"nome": "Fornecedor ST", "tipo_pessoa": "juridica", "eh_fornecedor": True})
    prod = _produto(env, "F4-ST", valor_compra=D("10.00"))
    est, icms, st = F.conta(env, "estoque"), F.conta(env, "icms_recuperar"), F.conta(env, "prov_icms_st")
    contra = F.conta_do_parceiro(env, forn.id, "pagar")
    hoje = F._hoje(env)
    fat = env["fin.movimento"].create({"tipo": "compra", "parceiro_id": forn.id, "data": hoje, "valor_total": D("100.00"), "origem": "teste-st"})
    fat.write({"linha_ids": [
        ("create", {"sequencia": 10, "tipo_linha": "produto", "produto_id": prod.id, "conta_id": est.id, "nome": "Item", "quantidade": D("10"),
                    "preco_unitario": D("10"), "debito": D("100.00"), "credito": Z}),
        ("create", {"sequencia": 8010, "tipo_linha": "imposto", "conta_id": icms.id, "nome": "Crédito ICMS", "debito": D("12.00"), "credito": Z}),
        ("create", {"sequencia": 8011, "tipo_linha": "imposto", "conta_id": est.id, "nome": "Crédito ICMS", "debito": Z, "credito": D("12.00")}),
        ("create", {"sequencia": 8012, "tipo_linha": "imposto", "conta_id": est.id, "nome": "ICMS ST", "debito": D("18.00"), "credito": Z}),
        ("create", {"sequencia": 8013, "tipo_linha": "imposto", "conta_id": st.id, "nome": "ICMS ST", "debito": Z, "credito": D("18.00")}),
        ("create", {"sequencia": 9000, "tipo_linha": "contrapartida", "conta_id": contra.id, "parceiro_id": forn.id, "nome": contra.nome,
                    "debito": Z, "credito": D("100.00")})]})
    env["fin.parcela"].create({"movimento_id": fat.id, "numero": 1, "vencimento": hoje, "valor": D("100.00")})
    return F.lancar(env, env["fin.movimento"].browse([fat.id])), prod


def test_devolucao_de_compra_inverte_credito_e_st_na_proporcao_e_fechar_e_exato(make_env):
    with make_env("A") as env:
        fat, prod = _compra_com_st(env)
        antes = _imposto_por_conta(env, fat)
        assert antes                                                          # tem imposto lançado na compra
        item = DV.itens_devolviveis(env, fat.id)[0]
        dev1 = DV.devolver(env, fat.id, {item["linha_id"]: "3"}, "Mercadoria errada")      # 30% = 30,00 → crédito 3,60 e ST 5,40
        imp1 = {ln.nome: (ln.debito, ln.credito) for ln in env["fin.movimento_linha"].search(
            Filter.and_(Filter.eq("movimento_id", dev1.id), Filter.eq("tipo_linha", "imposto")), limit=20)}
        assert imp1["Estorno — Crédito ICMS"] in {(D("3.60"), Z), (Z, D("3.60"))}
        assert imp1["Estorno — ICMS ST"] in {(D("5.40"), Z), (Z, D("5.40"))}
        assert sum(d - k for _c, d, k, _t in _partidas(env, dev1)) == Z
        dev2 = DV.devolver(env, fat.id, {item["linha_id"]: "7"}, "Mercadoria errada")       # fecha o item
        total = _imposto_por_conta(env, dev1)
        for c, v in _imposto_por_conta(env, dev2).items():
            total[c] = total.get(c, Z) + v
        assert all(total.get(c, Z) == -v for c, v in antes.items())            # inversão exata, sem sobra de centavo
        assert sum(d - k for _c, d, k, _t in _partidas(env, dev2)) == Z
        assert sum(p.pago for p in env["fin.parcela"].search(Filter.eq("movimento_id", fat.id))) == D("100.00")


# --------------------------------------------------------------------------- compra manual com título
def _fornecedor(env):
    return env["core.parceiro"].create({"nome": "Fornecedor Manual", "tipo_pessoa": "juridica", "eh_fornecedor": True})


def test_entrada_manual_de_compra_com_fornecedor_gera_fatura_e_titulo_com_vencimento_informado(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        prod, forn = _produto_00(env, "F4-MAN-1"), _fornecedor(env)
        venc = F._hoje(env) + dt.timedelta(days=12)
        E.lancar(env, produto_id=prod.id, tipo="entrada", quantidade_=D("10"), motivo="compra", custo_unitario=D("4.50"),
                 parceiro_id=forn.id, vencimento=venc)
        [mov] = env["estoque.movimento"].search(Filter.and_(Filter.eq("produto_id", prod.id), Filter.eq("origem", "manual")), limit=5)
        [fat] = env["fin.movimento"].search(Filter.eq("origem", f"{FE.ORIGEM_MANUAL}{mov.id}"), limit=5)
        assert fat.tipo == "compra" and fat.estado == "lancado" and fat.parceiro_id == forn.id and fat.valor_total == D("45.00")
        [p] = env["fin.parcela"].search(Filter.eq("movimento_id", fat.id))
        assert p.vencimento == venc and p.valor == D("45.00") and p.situacao == "aberta"
        saldo = _por_conta(env, fat)
        assert saldo[ESTOQUE_00] == D("45.00") and sum(saldo.values()) == Z
        assert E.saldo(env, prod.id) == D("10")                                # a fatura não soma de novo no estoque
        assert FE.acompanhar(env, env["fin.movimento"].browse([fat.id])) == 0
        assert E.saldo(env, prod.id) == D("10")
        # idempotente: relançar o gancho não cria segunda fatura
        L.lancar_estoque(env, mov)
        assert len(env["fin.movimento"].search(Filter.eq("origem", f"{FE.ORIGEM_MANUAL}{mov.id}"), limit=5)) == 1


def test_entrada_manual_sem_vencimento_vence_no_prazo_padrao_e_sem_fornecedor_nao_gera_titulo(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        prod, forn = _produto_00(env, "F4-MAN-2"), _fornecedor(env)
        E.lancar(env, produto_id=prod.id, tipo="entrada", quantidade_=D("2"), motivo="compra", custo_unitario=D("5"), parceiro_id=forn.id)
        [mov] = env["estoque.movimento"].search(Filter.and_(Filter.eq("produto_id", prod.id), Filter.eq("origem", "manual")), limit=5)
        [fat] = env["fin.movimento"].search(Filter.eq("origem", f"{FE.ORIGEM_MANUAL}{mov.id}"), limit=5)
        [p] = env["fin.parcela"].search(Filter.eq("movimento_id", fat.id))
        assert p.vencimento == F._hoje(env) + dt.timedelta(days=30)
        outro = _produto_00(env, "F4-MAN-3")
        E.lancar(env, produto_id=outro.id, tipo="entrada", quantidade_=D("2"), motivo="compra", custo_unitario=D("5"))
        [mov2] = env["estoque.movimento"].search(Filter.and_(Filter.eq("produto_id", outro.id), Filter.eq("origem", "manual")), limit=5)
        assert not env["fin.movimento"].search(Filter.eq("origem", f"{FE.ORIGEM_MANUAL}{mov2.id}"), limit=5)
        with pytest.raises(E.EstoqueErro, match="fornecedor"):
            E.lancar(env, produto_id=outro.id, tipo="entrada", quantidade_=D("1"), motivo="compra", vencimento=dt.date(2027, 1, 1))
        with pytest.raises(E.EstoqueErro, match="só se informa"):
            E.lancar(env, produto_id=outro.id, tipo="saida", quantidade_=D("1"), motivo="entrega", vencimento=dt.date(2027, 1, 1))
        assert E.vencimento_informado("31/12/2026") == dt.date(2026, 12, 31) and E.vencimento_informado("") is None
        with pytest.raises(E.EstoqueErro):
            E.vencimento_informado("31-12")
