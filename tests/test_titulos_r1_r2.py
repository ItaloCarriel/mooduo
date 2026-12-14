"""Plano A Pagar/A Receber: ressalvas R1 e R2 e lacunas de teste T1-T7 do parecer do Contador (seção 7), e o rastro
do desconto do débito de comissão (seção 8).

R1: o documento de estorno e o lançamento estornado não ficam com parcela aberta, e não se baixa título deles.
R2: a conciliação bancária escolhe o lado pelo critério único (``titulos_em_aberto``), não pelo tipo do documento."""

from __future__ import annotations

import datetime as dt
import types
from decimal import Decimal as D

import pytest

from mooduo import clock
from mooduo.addons.mooduo_fatura import conciliacao as C
from mooduo.addons.mooduo_fatura import devolucao as DV
from mooduo.addons.mooduo_fatura import rastro_titulos as RT
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import apuracao as AP
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import tesouraria as T
from mooduo.orm import Filter
from tests.test_contabilidade_lacunas import _auto, _emitido, _regime
from tests.test_devolucao_modulos import _compra_com_credito, _linha, _venda
from tests.test_entrada import _produto
from tests.test_fase4_lote_comissao_titulo import _comissao_linhas, _ponto, _venda_de, _vendedor
from tests.test_fatura import _cliente
from tests.test_lado_do_titulo import _confere_card_filtro_botao, _contra, _lado_no_card, _titulo_lancamento

Z = D("0")


def _args(aplicar=True):
    return types.SimpleNamespace(aplicar=aplicar, por="teste")


def _parcelas(env, mov):
    return sorted(env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), limit=50),
                  key=lambda p: (p.numero or 0, str(p.vencimento)))


def _baixas_vivas(env, parcela_id):
    return list(env["fin.parcela_baixa"].search(Filter.and_(Filter.eq("parcela_id", parcela_id),
                                                            Filter.eq("estornada", False)), limit=100))


def _soma_baixas_igual_pago(env, mov):
    for p in _parcelas(env, mov):
        if p.situacao != "cancelada":
            assert sum((b.valor for b in _baixas_vivas(env, p.id)), Z) == p.pago, (p.numero, p.pago)


def _abertas(env, mov):
    return [p for p in _parcelas(env, mov) if p.situacao == "aberta"]


def _diario_banco(env):
    """Diário de banco com conta bancária, criado se faltar. ``diarios_de_pagamento`` só cria o Banco quando a empresa não
    tem nenhum diário de banco/caixa; na suíte inteira a Empresa A já tem outros (de caixa, ou banco sem conta), então o
    primeiro da lista não servia para baixar nem para o extrato (falha só no CI, com banco de teste compartilhado)."""
    achado = next((d for d in F.diarios_de_pagamento(env) if d.tipo == "banco" and d.conta_bancaria_id), None)
    if achado:
        return achado
    cb = env["fin.conta_bancaria"].create({"nome": "Banco R2", "tipo_conta": "corrente", "conta_id": F.conta(env, "banco").id})
    return env["fin.diario"].create({"tipo": "banco", "codigo": "BNKR2", "nome": "Banco R2", "conta_bancaria_id": cb.id})


def _pagar_tudo(env, mov):
    dia = _diario_banco(env)
    for ln in _contra(env, mov):
        if F.residual_da_linha(env, ln, mov) > 0:
            F.pagar_ou_receber(env, ln.id, dia.id)


def _extrato(env, *linhas):
    """Extrato com linhas (valor, "credito"|"debito", descrição) na conta do diário de banco."""
    if "fin.extrato_bancario" not in env:
        pytest.skip("extrato bancário não instalado nesta versão")
    dia = _diario_banco(env)
    ext = env["fin.extrato"].create({"conta_bancaria_id": dia.conta_bancaria_id, "nome": "Extrato", "formato": "ofx"})
    out = []
    for i, (valor, tipo, texto) in enumerate(linhas):
        out.append(env["fin.extrato_bancario"].create({
            "extrato_id": ext.id, "conta_bancaria_id": dia.conta_bancaria_id, "identificador_externo": f"r2-{i}",
            "data": F._hoje(env), "valor": D(valor), "tipo": tipo, "descricao": texto}))
    return ext, out


def _sugeridas(env, ext, linha):
    item = next(i for i in C.ficha(env, ext) if i["linha"].id == linha.id)
    return {s["movimento"].id for s in item["sugestoes"]}


# --------------------------------------------------------------------------- R1
def test_r1_estorno_de_fatura_paga_nao_deixa_parcela_aberta_nem_sugestao_na_conciliacao(make_env):     # T5
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        _pagar_tudo(env, fat)
        rev = F.estornar_movimento(env, fat)
        assert rev.tipo == "devolucao_venda" and rev.estorno_de == fat.id
        assert _abertas(env, rev) == [] and all(p.situacao == "cancelada" for p in _parcelas(env, fat))
        assert not _lado_no_card(env, fat) and not _lado_no_card(env, rev)
        ext, [saida, entrada] = _extrato(env, (str(fat.valor_total), "debito", "PIX DEVOLVIDO"),
                                         (str(fat.valor_total), "credito", "PIX RECEBIDO"))
        assert not ({fat.id, rev.id} & (_sugeridas(env, ext, saida) | _sugeridas(env, ext, entrada)))
        for ln in [*_contra(env, fat), *_contra(env, rev)]:
            with pytest.raises(F.FaturaErro):
                F.pagar_ou_receber(env, ln.id, _diario_banco(env).id)


def test_r1_lancamento_estornado_cancela_o_titulo_e_nao_aceita_baixa(make_env):                        # T5
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "simples")
        cli = env["core.parceiro"].create({"nome": "Cliente ST R1", "tipo_pessoa": "juridica", "eh_cliente": True})
        fat = env["fin.movimento"].create({"tipo": "venda", "parceiro_id": cli.id, "valor_total": D("1000")})
        em = _emitido(env, "35261100000000000100550010000000181000000181", icms="0.00", st="45.00",
                      origem_modelo="fin.movimento", origem_id=str(fat.id))
        [mov] = _auto(env, "st_ipi_venda", em.chave)
        assert [p.situacao for p in _parcelas(env, mov)] == ["aberta"]
        em.write({"situacao": "cancelada"})                                    # a nota cancelada estorna o lançamento
        mov = env["fin.movimento"].browse([mov.id])
        assert mov.estornado and [p.situacao for p in _parcelas(env, mov)] == ["cancelada"]
        with pytest.raises(F.FaturaErro, match="estornado"):
            F.pagar_ou_receber(env, _contra(env, mov)[0].id, _diario_banco(env).id)


def test_r1_baixa_recusa_documento_estornado_mesmo_com_parcela_aberta(make_env):
    with make_env("A") as env:
        guia = _titulo_lancamento(env, a_receber=False, valor="70.00", nome="Guia R1")
        F.estornar_movimento(env, guia)
        [p] = _parcelas(env, guia)
        assert p.situacao == "cancelada"
        p.write({"situacao": "aberta"})                                         # como a regra antiga deixava
        with pytest.raises(F.FaturaErro, match="estornado"):
            F.pagar_ou_receber(env, _contra(env, guia)[0].id, _diario_banco(env).id)


def test_r1_correcao_cancela_parcela_aberta_de_estorno_e_reverte(make_env):
    with make_env("A") as env:
        guia = _titulo_lancamento(env, a_receber=False, valor="70.00", nome="Guia antiga")
        rev = F.estornar_movimento(env, guia)
        fat, _p, _c = _venda(env)
        rev_fat = F.estornar_movimento(env, fat)
        # como a regra antiga deixava: a guia estornada com a parcela aberta e o estorno da fatura com parcela própria
        [pg] = _parcelas(env, guia)
        pg.write({"situacao": "aberta"})
        nova = env["fin.parcela"].create({"movimento_id": rev_fat.id, "numero": 1, "vencimento": F._hoje(env),
                                          "valor": rev_fat.valor_total})
        sim = RT.corrigir(env, env.company_id, _args(aplicar=False))
        assert {x["parcela_id"] for x in sim["parcelas_de_estorno_canceladas"]} == {str(pg.id), str(nova.id)}
        assert env["fin.parcela"].browse([pg.id]).situacao == "aberta"            # simulação não grava
        doc = RT.corrigir(env, env.company_id, _args())
        assert doc["resumo"]["parcelas_de_estorno_canceladas"] == 2
        assert {env["fin.parcela"].browse([i]).situacao for i in (pg.id, nova.id)} == {"cancelada"}
        assert RT.corrigir(env, env.company_id, _args())["parcelas_de_estorno_canceladas"] == []      # idempotente
        RT.reverter(env, env.company_id, _args())
        assert {env["fin.parcela"].browse([i]).situacao for i in (pg.id, nova.id)} == {"aberta"}
        assert rev.estorno_de == guia.id


# --------------------------------------------------------------------------- R2
def test_r2_conciliacao_sugere_titulo_em_lancamento_pelo_lado(make_env):
    with make_env("A") as env:
        guia = _titulo_lancamento(env, a_receber=False, valor="80.00", nome="Guia R2")
        st = _titulo_lancamento(env, a_receber=True, valor="45.00", nome="ICMS-ST R2")
        ext, [saida, entrada, saida45] = _extrato(env, ("80.00", "debito", "PAGAMENTO GUIA"),
                                                  ("45.00", "credito", "PIX RECEBIDO"),
                                                  ("45.00", "debito", "PIX ENVIADO"))
        assert guia.id in _sugeridas(env, ext, saida)
        assert st.id in _sugeridas(env, ext, entrada) and st.id not in _sugeridas(env, ext, saida45)
        C.conciliar_linha(env, ext, saida.id, _parcelas(env, guia)[0].id)
        assert [p.situacao for p in _parcelas(env, guia)] == ["paga"]
        _soma_baixas_igual_pago(env, guia)
        with pytest.raises(C.ExtratoErro, match="sentido"):
            C.conciliar_linha(env, ext, saida45.id, _parcelas(env, st)[0].id)


def test_r2_devolucao_de_venda_paga_concilia_com_saida_e_estorno_nao_entra(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        _pagar_tudo(env, fat)
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "2"}, "Produto errado")           # 20 a pagar ao cliente
        ext, [saida, entrada] = _extrato(env, ("20.00", "debito", "PIX DEVOLUCAO"), ("20.00", "credito", "PIX"))
        assert dev.id in _sugeridas(env, ext, saida) and dev.id not in _sugeridas(env, ext, entrada)
        DV.estornar_devolucao(env, dev.id)
        assert dev.id not in _sugeridas(env, ext, saida)
        with pytest.raises(C.ExtratoErro, match="em aberto"):
            C.conciliar_linha(env, ext, saida.id, _parcelas(env, dev)[-1].id)


# --------------------------------------------------------------------------- T1
def test_t1_baixa_parcial_mantem_o_lado_e_o_card_soma_so_o_saldo(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        antes = F.contas_em_aberto(env)["receber"]["total"]
        F.pagar_ou_receber(env, _contra(env, fat)[0].id, _diario_banco(env).id, valor=D("40"))
        assert all(p.situacao == "aberta" for p in _parcelas(env, fat))
        assert sum((p.saldo for p in _parcelas(env, fat)), Z) == fat.valor_total - D("40")
        _confere_card_filtro_botao(env, fat, "receber")
        assert antes - F.contas_em_aberto(env)["receber"]["total"] == D("40.00")


# --------------------------------------------------------------------------- T2: os geradores reais
def test_t2_guia_da_apuracao_entra_a_pagar(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "real")
        hoje = F._hoje(env)
        _emitido(env, "35261100000000000100550010000000191000000191")                           # ICMS 180 a recolher
        antes = F.contas_em_aberto(env)["pagar"]["total"]
        res = {r["imposto"]: r for r in AP.apurar_mes(env, hoje.year, hoje.month)}
        guia = res["icms"]["guia_movimento"]
        assert guia is not None and guia.tipo == "lancamento" and res["icms"]["guia"] > 0
        assert _lado_no_card(env, guia) == {"pagar"}
        assert all(F.lado_do_titulo(env, p) == "pagar" for p in _parcelas(env, guia))
        assert F.contas_em_aberto(env)["pagar"]["total"] - antes >= res["icms"]["guia"]


def test_t2_icms_st_e_ipi_da_venda_entram_a_receber(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "real")
        cli = env["core.parceiro"].create({"nome": "Cliente ST T2", "tipo_pessoa": "juridica", "eh_cliente": True})
        fat = env["fin.movimento"].create({"tipo": "venda", "parceiro_id": cli.id, "valor_total": D("1000")})
        em = _emitido(env, "35261100000000000100550010000000201000000201", icms="0.00", st="45.00", ipi="5.00",
                      origem_modelo="fin.movimento", origem_id=str(fat.id))
        [mov] = _auto(env, "st_ipi_venda", em.chave)
        _confere_card_filtro_botao(env, mov, "receber")
        assert sum((t["saldo"] for t in F.titulos_em_aberto(env) if t["movimento_id"] == mov.id), Z) == D("50.00")


def _comissao_com_debito(env, devolver="4"):
    """Venda de 150 com 10% de comissão já faturada ao vendedor e devolução de 4 (débito do vendedor: 6,00)."""
    cli, vend, prod = _cliente(env), _vendedor(env), _produto(env, "R1R2-COM", valor_compra=D("4.00"))
    env["estoque.movimento"].create({"ponto_id": _ponto(env).id, "produto_id": prod.id, "tipo": "entrada",
                                     "quantidade": D("40"), "custo_unitario": D("4"), "origem": "teste",
                                     "criado_em": clock.now()})
    fat = _venda_de(env, cli, prod, 10, "15", vendedor=vend, comissao=10)
    prov = next(ln for ln in _comissao_linhas(env, fat) if ln.credito > 0)
    F.lancar(env, F.gerar_fatura_comissao(env, [prov.id])[0])
    DV.devolver(env, fat.id, {_linha(env, fat): devolver}, "Produto com defeito")
    [deb] = F.debitos_de_comissao_abertos(env, vend.id)
    return cli, vend, prod, env["fin.movimento"].browse([deb.movimento_id])


def test_t2_debito_de_comissao_entra_a_receber_do_vendedor(make_env):
    with make_env("A") as env:
        _cli, _vend, _prod, deb = _comissao_com_debito(env)
        assert deb.origem == F.ORIGEM_DEBITO_COMISSAO
        _confere_card_filtro_botao(env, deb, "receber")


# --------------------------------------------------------------------------- T3
def test_t3_adiantamento_de_cliente_e_a_fornecedor_ficam_fora_do_card(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        antes = F.contas_em_aberto(env)
        parcelas_antes = env["fin.parcela"].search_count(Filter.TRUE)
        ext, [cli, forn] = _extrato(env, ("300.00", "credito", "PIX ADIANTAMENTO CLIENTE"),
                                    ("200.00", "debito", "TED ADIANTAMENTO FORNECEDOR"))
        m1 = T.lancar_linha(env, cli.id, "adiantamento_cliente")
        m2 = T.lancar_linha(env, forn.id, "adiantamento_fornecedor")
        assert m1 and m2 and m1.estado == m2.estado == "lancado"
        assert env["fin.parcela"].search_count(Filter.TRUE) == parcelas_antes
        depois = F.contas_em_aberto(env)
        for papel in ("pagar", "receber"):
            assert depois[papel]["total"] == antes[papel]["total"]
            assert str(m1.id) not in depois[papel]["movimentos"] and str(m2.id) not in depois[papel]["movimentos"]


# --------------------------------------------------------------------------- T4
def _lancamento_dois_lados(env, *, ligar: bool):
    parceiro = env["core.parceiro"].create({"nome": "Parceiro dois lados", "tipo_pessoa": "juridica"})
    receber = F.conta_do_parceiro(env, parceiro.id, "receber")
    pagar = F.conta_do_parceiro(env, parceiro.id, "pagar")
    outra = F.conta(env, "despesa_comissao")
    mov = env["fin.movimento"].create({"tipo": "lancamento", "parceiro_id": parceiro.id, "data": dt.date.today(),
                                       "ref": "teste:dois-lados", "valor_total": D("50")})
    p = env["fin.parcela"].create({"movimento_id": mov.id, "numero": 1, "vencimento": dt.date.today(), "valor": D("50")})
    mov.write({"linha_ids": [
        ("create", {"sequencia": 10, "tipo_linha": "contrapartida", "conta_id": receber.id, "parceiro_id": parceiro.id,
                    "nome": "A receber", "debito": D("50"), "credito": Z, "parcela_id": p.id if ligar else None}),
        ("create", {"sequencia": 20, "tipo_linha": "contrapartida", "conta_id": pagar.id, "parceiro_id": parceiro.id,
                    "nome": "A pagar", "debito": Z, "credito": D("30")}),
        ("create", {"sequencia": 30, "tipo_linha": "lancamento", "conta_id": outra.id, "parceiro_id": parceiro.id,
                    "nome": "Outra", "debito": Z, "credito": D("20")})]})
    return env["fin.movimento"].browse([mov.id]), p


def test_t4_documento_com_titulos_dos_dois_lados_sem_vinculo_e_recusado(make_env):
    with make_env("A") as env:
        mov, _p = _lancamento_dois_lados(env, ligar=False)
        with pytest.raises(F.FaturaErro, match="título a receber e título a pagar"):
            F.lancar(env, mov)
        assert env["fin.movimento"].browse([mov.id]).estado == "rascunho"


def test_t4_documento_com_titulos_dos_dois_lados_com_vinculo_lanca_parcela_a_parcela(make_env):
    with make_env("A") as env:
        mov, p = _lancamento_dois_lados(env, ligar=True)
        mov = F.lancar(env, mov)
        assert mov.estado == "lancado"
        assert F.lado_do_titulo(env, env["fin.parcela"].browse([p.id])) == "receber"


# --------------------------------------------------------------------------- T6
def test_t6_devolucao_de_venda_nao_paga_abate_a_original_e_so_a_sobra_fica_a_pagar(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)                                                # 100 em aberto
        F.pagar_ou_receber(env, _contra(env, fat)[0].id, _diario_banco(env).id, valor=D("80"))
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "3"}, "Produto com defeito")   # 30: abate 20, sobram 10
        assert all(p.situacao == "paga" for p in _parcelas(env, fat))
        assert not _lado_no_card(env, fat)
        titulos = [t for t in F.titulos_em_aberto(env) if t["movimento_id"] == dev.id]
        assert [(t["lado"], t["saldo"]) for t in titulos] == [("pagar", D("10.00"))]
        _soma_baixas_igual_pago(env, fat)
        _soma_baixas_igual_pago(env, dev)


# --------------------------------------------------------------------------- T7
def test_t7_total_do_card_bate_com_o_razao_de_clientes_e_fornecedores(make_env):
    with make_env("A") as env:
        fat, _p, cli = _venda(env)                                               # 100 a receber
        F.pagar_ou_receber(env, _contra(env, fat)[0].id, _diario_banco(env).id, valor=D("40"))
        fat2, _p2, _c2 = _venda(env, qtd=5, preco="12", cliente=cli)
        _pagar_tudo(env, fat2)
        DV.devolver(env, fat2.id, {_linha(env, fat2): "1"}, "Produto errado")   # 12 a pagar ao cliente
        _nota, compra, _item, _orig = _compra_com_credito(env)                  # a pagar ao fornecedor
        F.estornar_movimento(env, _venda(env, qtd=2, preco="9", cliente=cli)[0])  # estorno: some do card e do Razão
        conf = RT.conferencia(env)
        card = F.contas_em_aberto(env)
        assert D(conf["card"]["receber"]) == card["receber"]["total"] and D(conf["card"]["pagar"]) == card["pagar"]["total"]
        contas = {ln["conta"]: ln for ln in conf["por_conta"]}
        usadas = {F.conta_do_parceiro(env, cli.id, "receber").codigo,
                  F.conta_do_parceiro(env, compra.parceiro_id, "pagar").codigo}
        for cod in usadas:
            assert D(contas[cod]["diferenca"]) == Z, contas[cod]
        assert D(conf["sem_conta"]) == Z


# --------------------------------------------------------------------------- débito de comissão com rastro (seção 8)
def test_desconto_do_debito_de_comissao_grava_baixa_e_o_estorno_reabre_uma_vez(make_env):
    with make_env("A") as env:
        cli, vend, prod, deb = _comissao_com_debito(env)
        fat2 = _venda_de(env, cli, prod, 10, "20", vendedor=vend, comissao=10)  # comissão 20, desconta 6
        prov2 = next(ln for ln in _comissao_linhas(env, fat2) if ln.credito > 0)
        [fc] = F.gerar_fatura_comissao(env, [prov2.id])
        [p] = _parcelas(env, deb)
        assert (p.situacao, p.pago) == ("aberta", Z) and not _baixas_vivas(env, p.id)   # G2: rascunho não desconta
        fc = F.lancar(env, fc)
        [p] = _parcelas(env, deb)
        [b] = _baixas_vivas(env, p.id)
        assert (p.situacao, p.pago, b.pagamento_id, b.valor) == ("paga", D("6.00"), fc.id, D("6.00"))
        F.estornar_movimento(env, fc)
        p = env["fin.parcela"].browse([p.id])
        assert (p.situacao, p.pago, p.saldo) == ("aberta", Z, D("6.00"))           # reabre 6, não 12
        assert not _baixas_vivas(env, p.id) and not env["fin.movimento"].browse([deb.id]).estornado


def test_cancelar_rascunho_da_fatura_de_comissao_reabre_o_debito_uma_vez(make_env):
    with make_env("A") as env:
        cli, vend, prod, deb = _comissao_com_debito(env)
        fat2 = _venda_de(env, cli, prod, 10, "20", vendedor=vend, comissao=10)
        prov2 = next(ln for ln in _comissao_linhas(env, fat2) if ln.credito > 0)
        [fc] = F.gerar_fatura_comissao(env, [prov2.id])
        F.cancelar(env, fc)
        [p] = _parcelas(env, deb)
        assert (p.situacao, p.pago, p.saldo) == ("aberta", Z, D("6.00")) and not _baixas_vivas(env, p.id)


def test_correcao_grava_rastro_do_desconto_de_comissao_antigo_com_detalhe_no_json(make_env):
    with make_env("A") as env:
        cli, vend, prod, deb = _comissao_com_debito(env)
        fat2 = _venda_de(env, cli, prod, 10, "20", vendedor=vend, comissao=10)
        prov2 = next(ln for ln in _comissao_linhas(env, fat2) if ln.credito > 0)
        fc = F.lancar(env, F.gerar_fatura_comissao(env, [prov2.id])[0])
        [p] = _parcelas(env, deb)
        env.conn.execute("UPDATE fin_parcela_baixa SET estornada = true WHERE pagamento_id = %s", (fc.id,))  # antigo
        sim = RT.corrigir(env, env.company_id, _args(aplicar=False))
        assert sim["faturas_de_comissao_examinadas"] >= 1 and sim["devolucoes_examinadas"] >= 1
        [det] = [b for b in sim["baixas"] if b["origem"] == "desconto_de_comissao"]
        assert (det["parcela_id"], det["valor"], det["pagamento_id"]) == (str(p.id), "6.00", str(fc.id))
        assert det["documento"] == deb.nome and det["vencimento"]
        assert not _baixas_vivas(env, p.id)                                        # simulação não grava
        doc = RT.corrigir(env, env.company_id, _args())
        assert doc["resumo"]["baixas_de_desconto_de_comissao"] == 1
        [b] = _baixas_vivas(env, p.id)
        assert (b.pagamento_id, b.valor) == (fc.id, D("6.00")) and env["fin.parcela"].browse([p.id]).pago == D("6.00")
        assert RT.corrigir(env, env.company_id, _args())["descontos_de_comissao"] == []       # idempotente
        RT.reverter(env, env.company_id, _args())
        assert not _baixas_vivas(env, p.id)


def test_json_da_correcao_traz_cada_baixa_da_devolucao_e_quantas_foram_examinadas(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "3"}, "Produto com defeito")
        outra, _p2, _c2 = _venda(env, qtd=4)
        _pagar_tudo(env, outra)
        DV.devolver(env, outra.id, {_linha(env, outra): "1"}, "Produto errado")        # paga: nada a rastrear
        env.conn.execute("UPDATE fin_parcela_baixa SET estornada = true WHERE pagamento_id = %s", (dev.id,))
        sim = RT.corrigir(env, env.company_id, _args(aplicar=False))
        assert sim["devolucoes_examinadas"] == 2 and sim["resumo"]["devolucoes_examinadas"] == 2
        dets = sorted((b["origem"], b["documento"], b["valor"], b["pagamento"]) for b in sim["baixas"])
        assert dets == [("devolucao_na_original", fat.nome, "30.00", dev.nome),
                        ("devolucao_na_propria", dev.nome, "30.00", dev.nome)]
        assert sim["resumo"]["baixas"] == 2 and sim["resumo"]["valor_das_baixas"] == "60.00"

# --------------------------------------------------------------------------- G1 e G2 (parecer do Contador, §10)
def _saldo_razao(env, conta_id):
    row = env.conn.execute(
        """SELECT COALESCE(SUM(l.debito - l.credito), 0) FROM fin_movimento_linha l
             JOIN fin_movimento m ON m.id = l.movimento_id
            WHERE l.conta_id = %s AND m.estado = 'lancado' AND m.company_id = %s""", (conta_id, env.company_id)).fetchone()
    return D(str(row[0]))


def test_g1_estorno_de_fatura_paga_em_parte_zera_o_razao_e_cancela_a_parcela(make_env):
    with make_env("A") as env:
        fat, _p, cli = _venda(env)                                               # 100
        F.pagar_ou_receber(env, _contra(env, fat)[0].id, F.diarios_de_pagamento(env)[0].id, valor=D("40"))
        conta = F.conta_do_parceiro(env, cli.id, "receber")
        assert _saldo_razao(env, conta.id) == D("60.00")
        F.estornar_movimento(env, fat)
        assert all(p.situacao == "cancelada" for p in _parcelas(env, fat))
        assert _saldo_razao(env, conta.id) == Z
        assert not _lado_no_card(env, fat)


def test_g1_estorno_de_fatura_com_devolucao_em_vigor_e_recusado(make_env):
    with make_env("A") as env:
        fat, _p, _c = _venda(env)                                                # 100
        dev = DV.devolver(env, fat.id, {_linha(env, fat): "3"}, "Produto com defeito")   # 30 abatidos
        antes = [(p.situacao, p.pago) for p in _parcelas(env, fat)]
        with pytest.raises(F.FaturaErro, match=f"Estorne antes a devolução {dev.nome}"):
            F.estornar_movimento(env, fat)
        fat = env["fin.movimento"].browse([fat.id])
        assert not fat.estornado and [(p.situacao, p.pago) for p in _parcelas(env, fat)] == antes
        DV.estornar_devolucao(env, dev.id)                                        # estornada a devolução, o estorno passa
        F.estornar_movimento(env, env["fin.movimento"].browse([fat.id]))
        assert env["fin.movimento"].browse([fat.id]).estornado


def test_g1_estorno_de_debito_de_comissao_descontado_e_recusado(make_env):
    with make_env("A") as env:
        cli, vend, prod, deb = _comissao_com_debito(env)
        fat2 = _venda_de(env, cli, prod, 10, "20", vendedor=vend, comissao=10)
        prov2 = next(ln for ln in _comissao_linhas(env, fat2) if ln.credito > 0)
        fc = F.lancar(env, F.gerar_fatura_comissao(env, [prov2.id])[0])
        with pytest.raises(F.FaturaErro, match=f"Estorne antes a fatura de comissão {fc.nome}"):
            F.estornar_movimento(env, deb)
        assert not env["fin.movimento"].browse([deb.id]).estornado
        assert [p.situacao for p in _parcelas(env, deb)] == ["paga"]
        F.estornar_movimento(env, fc)                                             # a fatura de comissão se estorna
        [p] = _parcelas(env, deb)
        assert (p.situacao, p.pago) == ("aberta", Z)


def test_g2_rascunho_da_fatura_de_comissao_nao_desconta_e_o_lancamento_desconta(make_env):
    with make_env("A") as env:
        cli, vend, prod, deb = _comissao_com_debito(env)
        fat2 = _venda_de(env, cli, prod, 10, "20", vendedor=vend, comissao=10)
        prov2 = next(ln for ln in _comissao_linhas(env, fat2) if ln.credito > 0)
        [fc] = F.gerar_fatura_comissao(env, [prov2.id])
        [p] = _parcelas(env, deb)
        assert (p.situacao, p.saldo) == ("aberta", D("6.00")) and not _baixas_vivas(env, p.id)
        fc = F.lancar(env, fc)
        [p] = _parcelas(env, deb)
        [b] = _baixas_vivas(env, p.id)
        assert (p.situacao, p.pago, b.pagamento_id) == ("paga", D("6.00"), fc.id)


def test_g2_rascunho_antigo_que_ja_descontou_o_pago_nao_desconta_de_novo_ao_lancar(make_env):
    with make_env("A") as env:
        cli, vend, prod, deb = _comissao_com_debito(env)
        fat2 = _venda_de(env, cli, prod, 10, "20", vendedor=vend, comissao=10)
        prov2 = next(ln for ln in _comissao_linhas(env, fat2) if ln.credito > 0)
        [fc] = F.gerar_fatura_comissao(env, [prov2.id])
        [p] = _parcelas(env, deb)
        p.write({"pago": D("6.00"), "situacao": "paga"})                          # como a regra antiga deixava o rascunho
        assert _marcar_rascunhos_antigos(env) == 1                                 # a migração 0039 na subida
        sim = RT.corrigir(env, env.company_id, _args(aplicar=False))
        assert sim["descontos_de_comissao"] == []
        [c] = sim["descontos_de_comissao_para_conferir"]
        assert (c["parcela_id"], c["valor"], c["fatura_comissao_id"]) == (str(p.id), "6.00", str(fc.id))
        assert (c["marcacao"], c["valor_marcado"]) == ("marcado", "6.00")
        F.lancar(env, fc)
        [p] = _parcelas(env, deb)
        [b] = _baixas_vivas(env, p.id)
        assert (p.situacao, p.pago, b.valor) == ("paga", D("6.00"), D("6.00"))   # não 12


def test_g2_segunda_fatura_de_comissao_em_rascunho_nao_desconta_o_mesmo_debito(make_env):
    with make_env("A") as env:
        cli, vend, prod, deb = _comissao_com_debito(env)
        fat2 = _venda_de(env, cli, prod, 10, "20", vendedor=vend, comissao=10)
        prov2 = next(ln for ln in _comissao_linhas(env, fat2) if ln.credito > 0)
        [fc1] = F.gerar_fatura_comissao(env, [prov2.id])
        fat3 = _venda_de(env, cli, prod, 10, "20", vendedor=vend, comissao=10)
        prov3 = next(ln for ln in _comissao_linhas(env, fat3) if ln.credito > 0)
        [fc2] = F.gerar_fatura_comissao(env, [prov3.id])                          # os dois rascunhos preveem o mesmo débito
        F.lancar(env, fc1)
        with pytest.raises(F.FaturaErro, match="não tem mais saldo"):
            F.lancar(env, fc2)
        [p] = _parcelas(env, deb)
        assert p.pago == D("6.00") and len(_baixas_vivas(env, p.id)) == 1


# --------------------------------------------------------------------------- E1/E2 (parecer do Contador, §11.2)
def _marcar_rascunhos_antigos(env, corte="infinity"):
    """O que a migração 0039 faz na subida, com o corte dado (no teste, tudo o que existe é anterior)."""
    return env.conn.execute("SELECT fin_marcar_comissao_rascunhos_antigos(%s::timestamptz)", (corte,)).fetchone()[0]


def _marcacao(env, fc):
    return env.conn.execute("SELECT valor, situacao, resolucao FROM fin_comissao_rascunho_antigo WHERE movimento_id = %s",
                            (fc.id,)).fetchall()


def _debito_de_10_com_rascunho_antigo_de_4(env, *, regra_antiga=True):
    """Venda de 250 com 10% de comissão faturada; devolução de 4 (débito do vendedor: 10,00). Comissão nova de 4,00
    em rascunho: pela regra antiga (antes do #244), o rascunho já somava os 4 ao pago do débito, sem baixa."""
    cli, vend, prod = _cliente(env), _vendedor(env), _produto(env, "E1E2-COM", valor_compra=D("4.00"))
    env["estoque.movimento"].create({"ponto_id": _ponto(env).id, "produto_id": prod.id, "tipo": "entrada",
                                     "quantidade": D("40"), "custo_unitario": D("4"), "origem": "teste",
                                     "criado_em": clock.now()})
    fat = _venda_de(env, cli, prod, 10, "25", vendedor=vend, comissao=10)
    prov = next(ln for ln in _comissao_linhas(env, fat) if ln.credito > 0)
    F.lancar(env, F.gerar_fatura_comissao(env, [prov.id])[0])
    DV.devolver(env, fat.id, {_linha(env, fat): "4"}, "Produto com defeito")
    [d] = F.debitos_de_comissao_abertos(env, vend.id)
    deb = env["fin.movimento"].browse([d.movimento_id])
    fat2 = _venda_de(env, cli, prod, 2, "20", vendedor=vend, comissao=10)
    prov2 = next(ln for ln in _comissao_linhas(env, fat2) if ln.credito > 0)
    [fc] = F.gerar_fatura_comissao(env, [prov2.id])
    [p] = _parcelas(env, deb)
    assert (p.valor, p.pago, p.situacao) == (D("10.00"), Z, "aberta")
    [ln] = [x for x in F._linhas(env, fc) if x.parcela_id == p.id]
    assert ln.credito == D("4.00")                                                # desconta 4 de 10: débito parcial
    if regra_antiga:
        p.write({"pago": D("4.00")})                                              # como a regra antiga deixava
    return deb, fc, p


def test_e1_rascunho_antigo_parcial_lanca_com_pago_4_e_baixa_4(make_env):
    with make_env("A") as env:
        deb, fc, p = _debito_de_10_com_rascunho_antigo_de_4(env)
        assert _marcar_rascunhos_antigos(env) == 1
        assert _marcacao(env, fc) == [(D("4.00"), "marcado", None)]
        F.lancar(env, fc)
        p = env["fin.parcela"].browse([p.id])
        [b] = _baixas_vivas(env, p.id)
        assert (p.pago, p.saldo, p.situacao) == (D("4.00"), D("6.00"), "aberta")  # não 8
        assert (b.valor, b.pagamento_id) == (D("4.00"), fc.id)
        _soma_baixas_igual_pago(env, deb)
        assert _marcacao(env, fc) == [(D("4.00"), "marcado", "lancado")]
        F.estornar_movimento(env, fc)                                              # o estorno reabre uma vez só
        p = env["fin.parcela"].browse([p.id])
        assert (p.pago, p.saldo, p.situacao) == (Z, D("10.00"), "aberta") and not _baixas_vivas(env, p.id)


def test_e2_rascunho_antigo_parcial_cancelado_devolve_o_pago_a_zero(make_env):
    with make_env("A") as env:
        deb, fc, p = _debito_de_10_com_rascunho_antigo_de_4(env)
        assert _marcar_rascunhos_antigos(env) == 1
        F.cancelar(env, fc)
        p = env["fin.parcela"].browse([p.id])
        assert (p.pago, p.saldo, p.situacao) == (Z, D("10.00"), "aberta") and not _baixas_vivas(env, p.id)
        assert _marcacao(env, fc) == [(D("4.00"), "marcado", "cancelado")]
        assert [d.id for d in F.debitos_de_comissao_abertos(env, deb.parceiro_id)] == [p.id]


def test_e2_rascunho_antigo_parcial_cancelado_pelo_estorno_devolve_o_pago(make_env):
    with make_env("A") as env:
        _deb, fc, p = _debito_de_10_com_rascunho_antigo_de_4(env)
        assert _marcar_rascunhos_antigos(env) == 1
        F.estornar_movimento(env, fc)                                              # rascunho: o estorno cancela
        p = env["fin.parcela"].browse([p.id])
        assert (p.pago, p.saldo, p.situacao) == (Z, D("10.00"), "aberta")


def test_e1e2_rascunho_novo_nao_e_marcado_e_segue_a_regra_nova(make_env):
    with make_env("A") as env:
        _deb, fc, p = _debito_de_10_com_rascunho_antigo_de_4(env, regra_antiga=False)
        assert _marcar_rascunhos_antigos(env, "2000-01-01") == 0                  # criado depois do corte
        F.lancar(env, fc)
        p = env["fin.parcela"].browse([p.id])
        [b] = _baixas_vivas(env, p.id)
        assert (p.pago, b.valor) == (D("4.00"), D("4.00"))


def test_e1e2_rascunho_antigo_sem_pago_que_o_sustente_e_recusado_ate_a_conferencia(make_env):
    with make_env("A") as env:
        _deb, fc, p = _debito_de_10_com_rascunho_antigo_de_4(env, regra_antiga=False)
        assert _marcar_rascunhos_antigos(env) == 1                                 # anterior, mas o pago não mostra
        assert _marcacao(env, fc) == [(D("4.00"), "conferir", None)]
        with pytest.raises(F.FaturaErro, match="[Rr]ascunho anterior à regra nova; aguarde a conferência"):
            F.lancar(env, fc)
        with pytest.raises(F.FaturaErro, match="[Rr]ascunho anterior à regra nova; aguarde a conferência"):
            F.cancelar(env, fc)
        sim = RT.corrigir(env, env.company_id, _args(aplicar=False))
        assert sim["descontos_de_comissao_para_conferir"] == []                     # pago sem baixa: nada a listar


def test_e1e2_migracao_0039_nao_altera_lancamento_nem_parcela(make_env):
    with make_env("A") as env:
        _deb, fc, p = _debito_de_10_com_rascunho_antigo_de_4(env)
        antes = env.conn.execute("SELECT md5(string_agg(p::text, ',' ORDER BY id)) FROM fin_parcela p").fetchone()[0]
        mov = env.conn.execute("SELECT md5(string_agg(m::text, ',' ORDER BY id)) FROM fin_movimento m").fetchone()[0]
        lin = env.conn.execute("SELECT md5(string_agg(l::text, ',' ORDER BY id)) FROM fin_movimento_linha l").fetchone()[0]
        _marcar_rascunhos_antigos(env)
        assert _marcar_rascunhos_antigos(env) == 0                                 # idempotente
        assert env.conn.execute("SELECT md5(string_agg(p::text, ',' ORDER BY id)) FROM fin_parcela p").fetchone()[0] == antes
        assert env.conn.execute("SELECT md5(string_agg(m::text, ',' ORDER BY id)) FROM fin_movimento m").fetchone()[0] == mov
        assert env.conn.execute("SELECT md5(string_agg(l::text, ',' ORDER BY id)) FROM fin_movimento_linha l").fetchone()[0] == lin


def test_a1_estorno_de_rascunho_antigo_a_conferir_recusa_antes_de_cancelar_nota(make_env, monkeypatch):
    with make_env("A") as env:
        _deb, fc, p = _debito_de_10_com_rascunho_antigo_de_4(env, regra_antiga=False)
        assert _marcar_rascunhos_antigos(env) == 1
        assert _marcacao(env, fc) == [(D("4.00"), "conferir", None)]
        chamadas = []
        monkeypatch.setattr(F, "_cancelar_notas_fiscais", lambda *a, **k: chamadas.append(a))
        with pytest.raises(F.FaturaErro, match="[Rr]ascunho anterior à regra nova; aguarde a conferência"):
            F.estornar_movimento(env, fc)
        assert chamadas == []                                                      # nenhuma escrita antes da recusa
        assert env["fin.movimento"].browse([fc.id]).estado == "rascunho"
        assert _marcacao(env, fc) == [(D("4.00"), "conferir", None)]


def _foto(env, fc, p):
    m = env["fin.movimento"].browse([fc.id])
    q = env["fin.parcela"].browse([p.id])
    return (m.estado, m.nome, q.pago, q.situacao, len(_baixas_vivas(env, p.id)),
            len(list(env["fin.parcela"].search(Filter.eq("movimento_id", fc.id), limit=50))))


def test_a2_debito_marcado_com_pago_consumido_recusa_e_nao_grava_nada(make_env):
    with make_env("A") as env:
        _deb, fc, p = _debito_de_10_com_rascunho_antigo_de_4(env)
        assert _marcar_rascunhos_antigos(env) == 1
        assert _marcacao(env, fc) == [(D("4.00"), "marcado", None)]
        p.write({"pago": Z})                                                       # alguém consumiu o pago sem baixa
        antes = _foto(env, fc, p)
        assert antes[0] == "rascunho"
        with pytest.raises(F.FaturaErro, match="[Rr]ascunho anterior à regra nova; aguarde a conferência"):
            F.lancar(env, fc)
        assert _foto(env, fc, p) == antes                                          # estado, nome, pago e baixas iguais
        assert _marcacao(env, fc) == [(D("4.00"), "marcado", None)]


def test_a2_debito_sem_saldo_recusa_e_nao_grava_nada(make_env):
    with make_env("A") as env:
        _deb, fc, p = _debito_de_10_com_rascunho_antigo_de_4(env, regra_antiga=False)
        p.write({"pago": D("10.00"), "situacao": "paga"})                          # o saldo do débito acabou
        antes = _foto(env, fc, p)
        with pytest.raises(F.FaturaErro, match="não tem mais saldo"):
            F.lancar(env, fc)
        assert _foto(env, fc, p) == antes
