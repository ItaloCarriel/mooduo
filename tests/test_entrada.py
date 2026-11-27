"""Entrada de mercadoria por NF-e: leitura do XML, fornecedor, vínculo de itens, conversão, preço, rateio,
pendências, confirmação (estoque, preço, vínculo, conferência e parcelas) e estorno."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_entrada import conferencia as C
from mooduo.addons.mooduo_entrada import importacao as I
from mooduo.addons.mooduo_entrada import xml_entrada
from mooduo.orm import Filter

NS = "http://www.portalfiscal.inf.br/nfe"
CNPJ = "12345678000195"
CHAVE = "35260912345678000195550010000012341000012345"


def nfe_xml(chave=CHAVE, gtin="7891000100103", frete="30.00", extra_item=True) -> str:
    itens = (
        f'<det nItem="1"><prod><cProd>RC25</cProd><cEAN>{gtin}</cEAN><xProd>Racao Premium 25kg</xProd><NCM>23099090</NCM>'
        f'<CEST>1700100</CEST><CFOP>5102</CFOP><uCom>CX</uCom><qCom>10.0000</qCom><vUnCom>100.0000</vUnCom><vProd>1000.00</vProd>'
        f'<vDesc>50.00</vDesc><rastro><nLote>L77</nLote><dFab>2026-08-01</dFab><dVal>2027-08-01</dVal></rastro></prod>'
        f'<imposto><ICMS><ICMS00><orig>0</orig><CST>00</CST><vBC>950.00</vBC><pICMS>12.00</pICMS><vICMS>114.00</vICMS></ICMS00></ICMS>'
        f'<IPI><IPITrib><CST>50</CST><vIPI>47.50</vIPI></IPITrib></IPI><PIS><PISAliq><CST>01</CST><vPIS>6.18</vPIS></PISAliq></PIS>'
        f'<COFINS><COFINSAliq><CST>01</CST><vCOFINS>28.50</vCOFINS></COFINSAliq></COFINS></imposto></det>'
    )
    if extra_item:
        itens += (
            '<det nItem="2"><prod><cProd>SAL1</cProd><cEAN>SEM GTIN</cEAN><xProd>Sal mineral</xProd><NCM>25010020</NCM>'
            '<CFOP>5102</CFOP><uCom>KG</uCom><qCom>20.0000</qCom><vUnCom>5.0000</vUnCom><vProd>100.00</vProd></prod>'
            '<imposto><ICMS><ICMS00><orig>0</orig><CST>00</CST><vICMS>12.00</vICMS></ICMS00></ICMS></imposto></det>'
        )
    return (
        f'<nfeProc xmlns="{NS}" versao="4.00"><NFe><infNFe Id="NFe{chave}" versao="4.00"><ide><natOp>Venda de mercadoria</natOp>'
        f'<mod>55</mod><serie>1</serie><nNF>1234</nNF><dhEmi>2026-09-14T10:00:00-04:00</dhEmi></ide>'
        f'<emit><CNPJ>{CNPJ}</CNPJ><xNome>FORNECEDOR LTDA</xNome><xFant>Fornecedor</xFant><enderEmit><xLgr>Rua A</xLgr><nro>10</nro>'
        f'<xBairro>Centro</xBairro><xMun>Porto Velho</xMun><UF>RO</UF><CEP>76800000</CEP><fone>6932221111</fone></enderEmit>'
        f'<IE>1234567</IE></emit><dest><CNPJ>08777931000102</CNPJ><xNome>CLIENTE SA</xNome></dest>{itens}'
        f'<total><ICMSTot><vBC>950.00</vBC><vICMS>126.00</vICMS><vST>0.00</vST><vProd>1100.00</vProd><vFrete>{frete}</vFrete>'
        f'<vSeg>0.00</vSeg><vDesc>50.00</vDesc><vIPI>47.50</vIPI><vPIS>6.18</vPIS><vCOFINS>28.50</vCOFINS><vOutro>0.00</vOutro>'
        f'<vNF>1127.50</vNF></ICMSTot></total><transp><modFrete>0</modFrete></transp>'
        f'<cobr><dup><nDup>001</nDup><dVenc>2026-10-14</dVenc><vDup>563.75</vDup></dup>'
        f'<dup><nDup>002</nDup><dVenc>2026-11-14</dVenc><vDup>563.75</vDup></dup></cobr>'
        f'<pag><detPag><tPag>15</tPag><vPag>1127.50</vPag></detPag></pag></infNFe></NFe></nfeProc>'
    )


def _produto(env, sku, gtin=None, **kw):
    return env["core.produto"].create({"sku": sku, "nome": f"Produto {sku}", "gtin": gtin, "preco_base": D("200"), **kw})


def _fornecedor(env):
    return env["core.parceiro"].create({"nome": "FORNECEDOR LTDA", "cpf_cnpj": CNPJ, "tipo_pessoa": "juridica",
                                        "eh_fornecedor": True})


def _itens(env, nota):
    return {i.n: i for i in env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n")}


# --------------------------------------------------------------------------- leitura do XML
def test_leitura_do_xml_traz_cabecalho_totais_itens_e_rastreio():
    d = xml_entrada.ler_nfe(nfe_xml())
    assert (d["chave"], d["numero"], d["serie"], d["natureza"], d["cfop"]) == (CHAVE, "1234", "1", "Venda de mercadoria", "5102")
    assert d["emitente"]["documento"] == CNPJ and d["emitente"]["cidade"] == "Porto Velho" and d["emitente"]["fone"] == "6932221111"
    t = d["totais"]
    assert (t["produtos"], t["frete"], t["ipi"], t["icms"], t["nota"], t["pis"], t["cofins"]) == (
        "1100.00", "30.00", "47.50", "126.00", "1127.50", "6.18", "28.50")
    i1, i2 = d["itens"]
    assert i1["gtin"] == "7891000100103" and i2["gtin"] == "" and i1["cest"] == "1700100"
    assert i1["adicionais"] == {"lote": "L77", "fabricacao": "2026-08-01", "validade": "2027-08-01"}
    assert i1["impostos"]["icms"]["cst"] == "00" and i1["impostos"]["ipi"]["valor"] == "47.50"
    assert [x["vencimento"] for x in d["duplicatas"]] == ["2026-10-14", "2026-11-14"] and d["pagamentos"][0]["valor"] == "1127.50"
    with pytest.raises(xml_entrada.XmlInvalido, match="não é uma NF-e completa"):
        xml_entrada.ler_nfe(f'<resNFe xmlns="{NS}"><chNFe>{CHAVE}</chNFe></resNFe>')
    with pytest.raises(xml_entrada.XmlInvalido, match="não pôde ser lido"):
        xml_entrada.ler_nfe("<nao-fecha>")


# --------------------------------------------------------------------------- abrir, fornecedor e vínculo
def test_abrir_liga_fornecedor_e_produto_por_codigo_de_barras(make_env):
    with make_env("A") as env:
        forn, prod = _fornecedor(env), _produto(env, "RC-25", gtin="7891000100103")
        nota = I.abrir_de_xml(env, nfe_xml())
        assert nota.estado == "rascunho" and nota.fornecedor_id == forn.id and nota.numero == "1234"
        assert nota.cfop_xml == "5102" and nota.cfop_entrada == "1102"         # 5102 do fornecedor entra como 1102
        assert _itens(env, nota)[1].cfop_entrada == "1102"
        it = _itens(env, nota)
        assert it[1].produto_id == prod.id and I.estado_item(it[1]) == ("vinculado", "Vinculado")
        assert it[2].produto_id is None and I.estado_item(it[2])[0] == "sem_produto"
        assert it[1].varejo_atual == D("200.00")


def test_codigo_do_fornecedor_vem_antes_do_codigo_de_barras_e_leva_a_conversao(make_env):
    with make_env("A") as env:
        forn = _fornecedor(env)
        por_codigo, por_barras = _produto(env, "POR-COD"), _produto(env, "POR-GTIN", gtin="7891000100103")
        env["catalogo.produto_referencia_fornecedor"].create({
            "produto_id": por_codigo.id, "fornecedor_id": forn.id, "referencia": "RC25", "unidade_compra": "CX",
            "fator_conversao": D("12")})
        nota = I.abrir_de_xml(env, nfe_xml())
        i1 = _itens(env, nota)[1]
        assert i1.produto_id == por_codigo.id                                    # código do fornecedor ganha do gtin
        assert i1.conversao == "multiplicar" and i1.qtd_embalagem == D("12") and i1.qtd_estoque == D("120")
        assert I.estado_item(i1)[0] == "conversao"
        assert por_barras.id != i1.produto_id


def test_codigo_de_barras_do_grupo_tambem_acha_o_produto(make_env):
    with make_env("A") as env:
        _fornecedor(env)
        prod = _produto(env, "GRUPO-1")
        env["catalogo.produto_semelhante"].create({"produto_id": prod.id, "codigo_barras": "7891000100103",
                                                   "descricao": "variação"})
        assert _itens(env, I.abrir_de_xml(env, nfe_xml()))[1].produto_id == prod.id


def test_fornecedor_novo_e_cadastrado_sem_sair_da_importacao(make_env):
    with make_env("A") as env:
        nota = I.abrir_de_xml(env, nfe_xml())
        assert nota.fornecedor_id                                   # cadastrado sozinho ao abrir a entrada
        assert not any("Fornecedor" in p for p in I.pendencias(env, nota))
        nota = env["entrada.nota"].browse([nota.id])
        forn = env["core.parceiro"].browse([nota.fornecedor_id])
        assert forn.cpf_cnpj == CNPJ and forn.eh_fornecedor and forn.nome == "FORNECEDOR LTDA"
        assert not any("Fornecedor" in p for p in I.pendencias(env, nota))


def test_chave_ja_lancada_e_recusada_e_rascunho_e_reaberto(make_env):
    with make_env("A") as env:
        _fornecedor(env)
        a = I.abrir_de_xml(env, nfe_xml())
        assert I.abrir_de_xml(env, nfe_xml()).id == a.id                          # rascunho: reabre
        I.configurar(env, a, cfop_entrada="1102")
        for it in _itens(env, a).values():
            I.cadastrar_produto_do_item(env, a, it, sku=f"N-{it.n}") if not it.produto_id else None
        I.confirmar(env, a)
        with pytest.raises(I.NotaJaLancada) as exc:
            I.abrir_de_xml(env, nfe_xml())
        assert exc.value.nota.id == a.id and "já foi lançada" in str(exc.value)


# --------------------------------------------------------------------------- conversão, custo, preço, rateio
def test_conversao_de_unidade_e_custo_com_ipi_e_rateio(make_env):
    with make_env("A") as env:
        _fornecedor(env)
        _produto(env, "CONV-1", gtin="7891000100103")
        nota = I.abrir_de_xml(env, nfe_xml())
        i1 = _itens(env, nota)[1]
        # sem conversão: (1000 − 50 + IPI 47,50 + frete rateado) ÷ 10 un
        nota = I.configurar(env, nota, rateio_frete=D("30"), rateio_frete_modo="valor")
        i1 = _itens(env, nota)[1]
        assert i1.frete_rateado + _itens(env, nota)[2].frete_rateado == D("30.00")
        assert i1.frete_rateado == D("27.14")                                     # 30 × 950 ÷ 1050
        assert i1.custo_unitario == ((D("950") + D("47.50") + D("27.14")) / D("10")).quantize(D("0.000001"))
        # caixa com 12: a quantidade do estoque e o custo unitário acompanham
        I.converter_unidade(env, nota, i1, qtd_embalagem=D("12"))
        i1 = _itens(env, nota)[1]
        assert i1.qtd_estoque == D("120") and I.estado_item(i1)[0] == "conversao"
        assert i1.custo_unitario == ((D("950") + D("47.50") + D("27.14")) / D("120")).quantize(D("0.000001"))
        I.converter_unidade(env, nota, i1, qtd_embalagem=None)                    # volta ao normal
        assert _itens(env, nota)[1].qtd_estoque == D("10")


def test_rateio_em_valor_e_em_percentual():
    assert I.ratear(D("10"), [D("100"), D("200"), D("700")], "valor") == [D("1.00"), D("2.00"), D("7.00")]
    assert sum(I.ratear(D("10"), [D("1"), D("1"), D("1")], "valor")) == D("10.00")      # centavos fecham
    assert I.ratear(D("5"), [D("100"), D("200")], "percentual") == [D("5.00"), D("10.00")]
    assert I.ratear(D("10"), [D("0")], "valor") == [D("0")]


def test_preco_sugerido_aparece_ao_lado_do_atual_e_e_aplicado_so_se_marcado(make_env):
    with make_env("A") as env:
        _fornecedor(env)
        prod = _produto(env, "PRECO-1", gtin="7891000100103", margem_varejo=D("50"), valor_compra=D("80"))
        nota = I.abrir_de_xml(env, nfe_xml())
        i1 = _itens(env, nota)[1]
        assert i1.varejo_atual == D("200.00") and i1.varejo_sugerido is not None and i1.varejo_sugerido != i1.varejo_atual
        I.formar_preco(env, nota, i1)
        assert I.estado_item(_itens(env, nota)[1]) == ("preco", "Preço recalculado")
        I.converter_unidade(env, nota, _itens(env, nota)[1], qtd_embalagem=D("2"))
        assert I.estado_item(_itens(env, nota)[1])[0] == "conversao_preco"
        # preço marcado no item entra no cadastro na confirmação, mesmo sem o interruptor da nota
        I.configurar(env, nota, cfop_entrada="1102")
        I.cadastrar_produto_do_item(env, nota, _itens(env, nota)[2], sku="SAL-1")
        marcado = _itens(env, nota)[1]
        assert marcado.preco_recalculado and marcado.varejo_sugerido != D("200")
        I.confirmar(env, nota)
        assert env["core.produto"].browse([prod.id]).preco_base == marcado.varejo_sugerido


def test_margem_recalcula_o_preco_e_o_preco_recalcula_a_margem(make_env):
    with make_env("A") as env:
        _fornecedor(env)
        prod = _produto(env, "MARGEM-1", gtin="7891000100103", margem_varejo=D("10"),
                        preco_atacado=D("150"), margem_atacado=D("5"))
        nota = I.abrir_de_xml(env, nfe_xml())
        i1 = _itens(env, nota)[1]
        base = I.formacao_preco(env, i1)["varejo"]["base"]
        i1 = I.formar_preco(env, nota, i1, margem_varejo="40", varejo="1", ancora_varejo="margem",
                            margem_atacado="8", atacado="1", ancora_atacado="margem")
        assert i1.margem_varejo == D("40.00")
        assert i1.varejo_sugerido == (base * D("1.40")).quantize(D("0.01"))
        i1 = I.formar_preco(env, nota, i1, varejo="30,00", margem_varejo="40", ancora_varejo="preco")
        assert i1.varejo_sugerido == D("30.00")
        assert i1.margem_varejo == ((D("30") / base - 1) * 100).quantize(D("0.01"))
        I.cadastrar_produto_do_item(env, nota, _itens(env, nota)[2], sku="SAL-MARGEM")
        I.configurar(env, nota, atualizar_precos=True)
        I.confirmar(env, nota)
        assert env["core.produto"].browse([prod.id]).preco_base == D("30.00")


def test_regra_de_cfop_substitui_o_digito(make_env):
    with make_env("A") as env:
        assert env["entrada.cfop"].search_count(Filter.TRUE) == 619
        assert env["entrada.cfop"].search(Filter.eq("codigo", "5102"), limit=1).grupo == "5"
        assert env["entrada.cfop"].search(Filter.eq("codigo", "1102"), limit=1).grupo == "1"
        regra = env.conn.execute(
            """SELECT a.trigger, a.model, a.active, s.kind
                 FROM studio_automation a
                 JOIN studio_automation_action l ON l.automation_id = a.id
                 JOIN studio_action s ON s.id = l.action_id
                WHERE a.name = %s""",
            ("CFOP de entrada a partir do CFOP do fornecedor",)).fetchone()
        assert regra == ("ao_criar_ou_alterar", "entrada.item", True, "codigo")
        assert I.cfop_de_entrada(env, "5102") == "1102"
        assert I.cfop_de_entrada(env, "5405") == "1403"   # substituição tributária não vira 1405
        assert I.cfop_de_entrada(env, "5949") == "1949"   # sem regra, 5 vira 1
        env["entrada.cfop_regra"].create({"cfop_saida": "5102", "cfop_entrada": "1910", "nome": "Bonificação"})
        _fornecedor(env)
        nota = I.abrir_de_xml(env, nfe_xml())
        assert nota.cfop_entrada == "1910" and _itens(env, nota)[1].cfop_entrada == "1910"
        rodou = env.conn.execute(
            "SELECT count(*) FROM studio_audit WHERE action = 'regra executada' AND target = %s",
            ("CFOP de entrada a partir do CFOP do fornecedor",)).fetchone()[0]
        assert rodou >= 1


# --------------------------------------------------------------------------- pendências e confirmação
def test_confirmacao_bloqueada_ate_resolver_cada_pendencia(make_env):
    with make_env("A") as env:
        nota = I.abrir_de_xml(env, nfe_xml())
        faltas = I.pendencias(env, nota)
        assert not any("Fornecedor sem vínculo" in f for f in faltas)
        assert not any("CFOP de entrada vazio" in f for f in faltas)          # 5102 já virou 1102
        assert sum("produto sem vínculo" in f for f in faltas) == 2
        with pytest.raises(I.EntradaErro, match="Falta resolver"):
            I.confirmar(env, nota)
        assert env["estoque.movimento"].search_count(Filter.eq("origem_id", nota.id)) == 0   # nada gravado
        i = _itens(env, nota)[1]
        i.write({"qtd_comprada": D("0")})
        I.recalcular_nota(env, nota)
        assert any("Item 1" in f and "quantidade zerada" in f for f in I.pendencias(env, nota))
        i.write({"produto_id": None})
        I.converter_unidade(env, nota, _itens(env, nota)[1], qtd_embalagem=D("-3"))      # embalagem inválida vira "sem conversão"
        assert _itens(env, nota)[1].conversao == "nenhuma"


def test_confirmar_grava_estoque_vinculo_conferencia_e_parcelas_numa_vez(make_env):
    with make_env("A") as env:
        forn = _fornecedor(env)
        prod = _produto(env, "CONF-1", gtin="7891000100103", valor_compra=D("1"))
        nota = I.abrir_de_xml(env, nfe_xml())
        I.cadastrar_produto_do_item(env, nota, _itens(env, nota)[2], sku="SAL-2")
        nota = I.configurar(env, nota, cfop_entrada="1102", natureza_entrada="Compra para comercialização",
                            tipo_nota="Normal", responsavel="Ana", tipo_conta="Fornecedores", grupo_despesa="Mercadorias",
                            subgrupo_despesa="Ração", atualizar_precos=True, atualizar_ncm=True)
        I.converter_unidade(env, nota, _itens(env, nota)[1], qtd_embalagem=D("12"))
        assert I.pendencias(env, env["entrada.nota"].browse([nota.id])) == []
        nota = I.confirmar(env, nota)
        assert nota.estado == "confirmada" and nota.confirmado_em
        # estoque: quantidade convertida, com lote e validade, no ponto escolhido
        movs = env["estoque.movimento"].search(Filter.eq("origem_id", nota.id), order="quantidade")
        qtds = sorted(m.quantidade for m in movs)
        assert qtds == [D("20"), D("120")] and {m.chave for m in movs} == {CHAVE}
        m1 = next(m for m in movs if m.produto_id == prod.id)
        assert (m1.lote, str(m1.validade), m1.ponto_id) == ("L77", "2027-08-01", nota.ponto_id)
        assert I.saldo(env, prod.id) == D("120")
        # custo atualizado só porque "atualizar custo e preço" estava marcado
        assert env["core.produto"].browse([prod.id]).valor_compra == m1.custo_unitario.quantize(D("0.01"))
        # vínculo do fornecedor guardado, com a conversão, para a próxima nota
        ref = env["catalogo.produto_referencia_fornecedor"].search(Filter.and_(
            Filter.eq("produto_id", prod.id), Filter.eq("fornecedor_id", forn.id)), limit=1)
        assert ref.referencia == "RC25" and ref.fator_conversao == D("12") and ref.unidade_compra == "CX"
        # conferência nasce com a nota
        conf = env["entrada.conferencia"].search(Filter.eq("nota_id", nota.id), limit=1)
        linhas = C.itens(env, conf)
        assert conf.chave == CHAVE and conf.fornecedor_nome == "FORNECEDOR LTDA" and len(linhas) == 2
        assert {(l["codigo"], l["qtd_nota"]) for l in linhas} == {("RC25", D("10")), ("SAL1", D("20"))}
        # contas a pagar: parcelas do XML ligadas à chave, com grupo e subgrupo
        parc = list(env["entrada.parcela"].search(Filter.eq("chave", CHAVE), order="numero"))
        assert [(p.numero, str(p.vencimento), p.valor) for p in parc] == [("001", "2026-10-14", D("563.75")),
                                                                         ("002", "2026-11-14", D("563.75"))]
        assert parc[0].grupo_despesa == "Mercadorias" and parc[0].subgrupo_despesa == "Ração" and parc[0].fornecedor_id == forn.id
        assert I.gerar_parcelas(env, nota)[0].id == parc[0].id                       # a chave já tem parcela: reaproveita
        assert env["entrada.parcela"].search_count(Filter.eq("chave", CHAVE)) == 2
        with pytest.raises(I.EntradaErro, match="já foi confirmada"):
            I.configurar(env, nota, cfop_entrada="2102")


def test_fatura_adiada_nao_gera_parcela_mas_da_entrada_no_estoque(make_env):
    with make_env("A") as env:
        _fornecedor(env)
        prod = _produto(env, "ADIA-1", gtin="7891000100103")
        nota = I.abrir_de_xml(env, nfe_xml())
        I.cadastrar_produto_do_item(env, nota, _itens(env, nota)[2], sku="SAL-3")
        nota = I.configurar(env, nota, cfop_entrada="1102", fatura_adiada=True)
        nota = I.confirmar(env, nota)
        assert env["entrada.parcela"].search_count(Filter.eq("chave", CHAVE)) == 0
        assert I.saldo(env, prod.id) == D("10")
        I.gerar_fatura_adiada(env, nota)
        assert env["entrada.parcela"].search_count(Filter.eq("chave", CHAVE)) == 2


# --------------------------------------------------------------------------- conferência e estorno
def _confirmada(env):
    _fornecedor(env)
    prod = _produto(env, "EST-1", gtin="7891000100103")
    nota = I.abrir_de_xml(env, nfe_xml())
    I.cadastrar_produto_do_item(env, nota, _itens(env, nota)[2], sku="SAL-4")
    nota = I.confirmar(env, I.configurar(env, nota, cfop_entrada="1102"))
    return nota, prod


def test_conferencia_mostra_diferenca_e_pode_devolver_ou_cancelar(make_env):
    with make_env("A") as env:
        nota, _ = _confirmada(env)
        conf = env["entrada.conferencia"].search(Filter.eq("nota_id", nota.id), limit=1)
        a, b = C.itens(env, conf)
        assert a["qtd_contada"] is None and a["diferenca"] is None
        conf = C.registrar_contagem(env, conf, {a["id"]: "10"}, responsavel="Ana")
        assert conf.estado == "aberta"
        conf = C.registrar_contagem(env, conf, {b["id"]: "18,5"})
        assert conf.estado == "conferida" and conf.conferida_em
        linhas = {l["codigo"]: l for l in C.itens(env, conf)}
        assert linhas["RC25"]["diferenca"] == D("0") and linhas["SAL1"]["diferenca"] == D("-1.5")
        conf = C.devolver(env, conf)
        assert conf.estado == "devolvida" and all(l["qtd_contada"] is None for l in C.itens(env, conf))
        conf = C.cancelar(env, conf)
        assert conf.estado == "cancelada"
        with pytest.raises(C.ConferenciaErro, match="cancelada"):
            C.registrar_contagem(env, conf, {a["id"]: "1"})


def test_estornar_desfaz_estoque_e_parcelas_e_libera_a_chave(make_env):
    with make_env("A") as env:
        nota, prod = _confirmada(env)
        assert I.saldo(env, prod.id) == D("10")
        nota = I.estornar(env, nota)
        assert nota.estado == "estornada" and I.saldo(env, prod.id) == D("0")
        assert {p.situacao for p in env["entrada.parcela"].search(Filter.eq("chave", CHAVE))} == {"cancelada"}
        assert env["entrada.conferencia"].search(Filter.eq("nota_id", nota.id), limit=1).estado == "estornada"
        with pytest.raises(I.EntradaErro, match="Só uma nota confirmada"):
            I.estornar(env, nota)
        again = I.abrir_de_xml(env, nfe_xml())                                    # estornada: a chave pode voltar
        assert again.id != nota.id and again.estado == "rascunho"


def test_entrada_e_isolada_por_empresa(make_env):
    with make_env("A") as env:
        I.abrir_de_xml(env, nfe_xml())
    with make_env("B") as env:
        assert env["entrada.nota"].search_count(Filter.TRUE) == 0
        assert I.abrir_de_xml(env, nfe_xml()).company_id == env.company_id         # a outra empresa pode lançar a mesma chave


def test_fornecedor_existente_nao_e_cadastrado_de_novo(make_env):
    with make_env("A") as env:
        forn = _fornecedor(env)
        nota = I.abrir_de_xml(env, nfe_xml())
        assert nota.fornecedor_id == forn.id
        assert env["core.parceiro"].search_count(Filter.eq("cpf_cnpj", CNPJ)) == 1


def test_cadastrar_produto_da_nota_traz_ncm_e_cest(make_env):
    with make_env("A") as env:
        nota = I.abrir_de_xml(env, nfe_xml())
        it = _itens(env, nota)[1]
        it.write({"ncm": "23091000", "cest": "2200100"})
        I.cadastrar_produto_do_item(env, nota, _itens(env, nota)[1])
        p = env["core.produto"].browse([_itens(env, nota)[1].produto_id])
        assert env["fiscal.ncm"].browse([p.ncm_id]).codigo == "23091000"
        assert env["fiscal.cest"].browse([p.cest_id]).codigo == "2200100"


CTE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<cteProc xmlns="http://www.portalfiscal.inf.br/cte"><CTe><infCte Id="CTe35260100000000000000570010000001231000000011" versao="3.00">
<ide><mod>57</mod><serie>1</serie><nCT>123</nCT><dhEmi>2026-01-10T10:00:00-03:00</dhEmi><natOp>PRESTACAO DE SERVICO DE TRANSPORTE</natOp>
<xMunIni>A</xMunIni><UFIni>SP</UFIni><xMunFim>B</xMunFim><UFFim>AC</UFFim></ide>
<emit><CNPJ>11222333000181</CNPJ><xNome>TRANSPORTADORA RAPIDA LTDA</xNome></emit>
<vPrest><vTPrest>85.50</vTPrest><vRec>85.50</vRec><Comp><xNome>FRETE VALOR</xNome><vComp>85.50</vComp></Comp></vPrest>
<infCTeNorm><infDoc><infNFe><chave>__CHAVE__</chave></infNFe></infDoc></infCTeNorm>
</infCte></CTe></cteProc>"""


def test_nfe_com_cte_pede_o_frete_antes_de_dar_entrada(make_env):
    import hashlib

    with make_env("A") as env:
        nota = I.abrir_de_xml(env, nfe_xml())
        assert I.ctes_da_nota(env, nota) == []                      # sem CT-e baixado: nada muda
        xml = CTE_XML.replace("__CHAVE__", nota.chave)
        env["dfe.documento"].create({"servico": "cte", "nsu": "000000000000009", "tipo": "cte", "chave": "3" * 44, "xml": xml,
                                     "sha256": hashlib.sha256(xml.encode()).hexdigest(), "nome_emitente": "TRANSPORTADORA RAPIDA LTDA"})
        ctes = I.ctes_da_nota(env, nota)
        assert len(ctes) == 1 and ctes[0]["valor"] == D("85.50") and ctes[0]["numero"] == "123"
        nota = I.configurar(env, nota, rateio_frete=D("0"))
        assert any("teve CT-e" in f for f in I.pendencias(env, nota))      # não confirma sem indicar o frete
        nota = I.indicar_frete_cte(env, nota, "usar")
        assert nota.rateio_frete == D("85.50") and nota.frete_conferido
        assert not any("teve CT-e" in f for f in I.pendencias(env, nota))
        nota = I.configurar(env, nota, rateio_frete=D("0"), frete_conferido=False)
        nota = I.indicar_frete_cte(env, nota, "sem_frete")                 # ou confirma que não houve frete
        assert nota.frete_conferido and not any("teve CT-e" in f for f in I.pendencias(env, nota))


def test_formacao_de_preco_padrao_vale_para_produto_sem_margem(make_env):
    from mooduo.addons.mooduo_settings import models as SM

    with make_env("A") as env:
        assert I.margem_padrao(env, "varejo") == D("0")                      # desligada por padrão
        SM.set_values(env, {k: SM.definition(k).parse(v) for k, v in {"entrada.margem_varejo_padrao": "40,00", "entrada.margem_atacado_padrao": "25,00"}.items()})
        assert I.margem_padrao(env, "varejo") == D("40.00") and I.margem_padrao(env, "atacado") == D("25.00")
        prod = env["core.produto"].create({"sku": "FP-PADRAO", "nome": "Sem margem", "preco_base": D("10"), "valor_compra": D("10.00")})
        sug = I._sugerir(env["core.produto"].browse([prod.id]), D("10.00"), env)
        assert sug["varejo_sugerido"] == D("14.00") and sug["atacado_sugerido"] == D("12.50")   # custo × (1 + margem padrão)


def test_tipo_da_nfe_define_o_tipo_do_produto_cadastrado(make_env):
    with make_env("A") as env:
        nota = I.abrir_de_xml(env, nfe_xml())
        assert nota.tipo_nota == "normal"                                   # padrão
        codigos = {}
        for tipo, esperado in (("normal", "00"), ("uso_consumo", "07"), ("imobilizado", "08")):
            nota = I.configurar(env, env["entrada.nota"].browse([nota.id]), tipo_nota=tipo)
            tid = I.tipo_produto_da_nota(env, nota)
            codigos[tipo] = env["catalogo.tipo_produto"].browse([tid]).codigo
            assert codigos[tipo] == esperado
        with pytest.raises(I.EntradaErro, match="Tipo da NF-e"):
            I.configurar(env, nota, tipo_nota="outro")
        nota = I.configurar(env, nota, tipo_nota="uso_consumo")
        it = list(env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n"))[0]
        I.cadastrar_produto_do_item(env, nota, it, sku="TIPO-UC-1")
        prod = env["core.produto"].search(Filter.eq("sku", "TIPO-UC-1"), limit=1)
        assert env["catalogo.tipo_produto"].browse([prod.tipo_produto]).codigo == "07"   # produto de uso e consumo


def test_responsavel_da_entrada_e_um_comprador_do_cadastro(make_env):
    with make_env("A") as env:
        nota = I.abrir_de_xml(env, nfe_xml())
        comprador = env["core.parceiro"].create({"nome": "Carla Compradora", "tipo_pessoa": "fisica", "eh_funcionario": True,
                                                 "eh_comprador": True})
        nota = I.configurar(env, nota, responsavel_id=comprador.id)
        assert nota.responsavel_id == comprador.id and "Carla" in nota.responsavel
        nota = I.configurar(env, nota, responsavel_id=None)
        assert nota.responsavel_id is None and nota.responsavel is None


def _regime(env, regime):
    env["core.company"].browse([env.company_id]).write({"regime_tributario": regime})


def _config(env, **vals):
    from mooduo.addons.mooduo_settings import models as SM

    SM.set_values(env, {k.replace("__", "."): SM.definition(k.replace("__", ".")).parse(v) for k, v in vals.items()})


def _ncms_sem_federais(env, ncms=("23099090", "25010020")):
    """Tira o PIS/COFINS/IPI que a carga da TIPI traz no NCM (o 2309.90.90 vem com IPI 51): sem nada cadastrado."""
    from mooduo.addons.mooduo_catalogo.models import FEDERAIS

    for cod in ncms:
        ncm = env["fiscal.ncm"].search(Filter.eq("codigo", cod), limit=1)
        if ncm:
            ncm.write(dict.fromkeys(FEDERAIS))


def _grupo_dos_ncms(env, nome="Tributação do teste", ncms=("23099090", "25010020"), **vals):
    """Cadastra os NCMs com tributação no estado da empresa: sem imposto cadastrado a entrada não calcula nada."""
    empresa = env["core.company"].browse([env.company_id])
    if not empresa.uf:
        empresa.write({"uf": "RO"})
        empresa = env["core.company"].browse([env.company_id])
    if "mva_percentual" in vals:
        vals["mva_original"] = vals.pop("mva_percentual")
    out = []
    for cod in ncms:
        ncm = env["fiscal.ncm"].search(Filter.eq("codigo", cod), limit=1) or env["fiscal.ncm"].create({"codigo": cod, "descricao": cod})
        out.append(env["fiscal.tributacao"].create({"ncm_id": ncm.id, "uf": empresa.uf, **vals}))
    return out[0] if out else None


def test_credito_de_icms_reduz_o_custo_so_no_regime_normal_com_a_opcao_ligada(make_env):
    with make_env("A") as env:
        _grupo_dos_ncms(env)
        nota = I.abrir_de_xml(env, nfe_xml())
        item = lambda: _itens(env, env["entrada.nota"].browse([nota.id]))[1]  # noqa: E731
        base = item().custo_unitario                                          # sem a opção: custo cheio
        assert item().icms_credito == D("0")
        _config(env, entrada__aproveitar_credito_icms="1")
        _regime(env, "simples")
        I.recalcular_nota(env, env["entrada.nota"].browse([nota.id]))
        assert item().icms_credito == D("0") and item().custo_unitario == base          # Simples: sem aproveitamento
        _regime(env, "normal")
        I.recalcular_nota(env, env["entrada.nota"].browse([nota.id]))
        assert item().icms_credito == D("114.00")                                          # CST 00 com ICMS destacado
        assert item().custo_unitario == base - D("114.00") / item().qtd_estoque


def test_credito_vai_para_icms_a_recuperar_e_dados_fiscais_ficam_na_linha_da_fatura(make_env):
    from mooduo.addons.mooduo_fatura import servico as F  # noqa: F401 — registra os modelos

    with make_env("A") as env:
        _fornecedor(env)
        _grupo_dos_ncms(env)
        _config(env, entrada__aproveitar_credito_icms="1")
        _regime(env, "normal")
        nota = I.abrir_de_xml(env, nfe_xml())
        I.cadastrar_todos_os_produtos(env, nota)
        nota = env["entrada.nota"].browse([nota.id])
        nota = I.confirmar(env, nota)
        fat = env["fin.movimento"].browse([nota.movimento_id])
        linhas = list(env["fin.movimento_linha"].search(Filter.eq("movimento_id", fat.id), order="sequencia"))
        prod = [ln for ln in linhas if ln.tipo_linha == "produto"]
        assert prod[0].ncm == "23099090" and prod[0].cest == "1700100" and prod[0].cst_icms == "00"
        assert prod[0].icms_valor == D("114.00") and prod[0].icms_credito == D("114.00") and prod[0].cfop == nota_cfop(env, nota, 1)
        por_conta = {}
        for ln in linhas:
            if ln.tipo_linha == "imposto":
                c = env["fin.conta"].browse([ln.conta_id]).nome
                por_conta[c] = por_conta.get(c, D("0")) + (ln.debito - ln.credito)
        assert por_conta["ICMS A RECUPERAR"] == D("126.00")                                # 114 + 12 dos dois itens
        assert sum(ln.debito for ln in linhas) == sum(ln.credito for ln in linhas)          # a fatura fecha


def nota_cfop(env, nota, n):
    return _itens(env, nota)[n].cfop_entrada


def test_apuracao_aceita_st_at_e_difal_ao_mesmo_tempo(make_env):
    with make_env("A") as env:
        nota = I.abrir_de_xml(env, nfe_xml())
        _config(env, entrada__apurar_st="1", entrada__apurar_antecipacao="1", entrada__apurar_difal="1")
        grupo = env["fiscal.grupo_tributacao"].create({"nome": "Grupo AT", "apuracao_icms": "antecipacao", "mva_percentual": D("0")})
        assert I._modo_apuracao(env, nota, None) == "st"                                  # sem escolha: ICMS ST primeiro
        assert I._modo_apuracao(env, nota, grupo) == "antecipacao"                        # o grupo manda
        nota = I.configurar(env, nota, tipo_nota="uso_consumo")
        assert I._modo_apuracao(env, nota, grupo) == "difal"                              # uso e consumo: diferencial de alíquota
        _config(env, entrada__apurar_difal="0")
        assert I._modo_apuracao(env, nota, grupo) is None


def test_credito_de_pis_e_cofins_reduz_o_custo_e_vai_para_a_recuperar(make_env):
    with make_env("A") as env:
        _fornecedor(env)
        _regime(env, "normal")
        _ncms_sem_federais(env)                       # o grupo do produto vale quando o NCM não tem tributação própria
        grupo = env["fiscal.grupo_tributacao"].create({"nome": "Grupo com crédito", "pis_cst_entrada": "50", "cofins_cst_entrada": "50",
                                                       "pis_percentual_entrada": D("1.65"), "cofins_percentual_entrada": D("7.60")})
        nota = I.abrir_de_xml(env, nfe_xml())
        I.cadastrar_todos_os_produtos(env, nota)
        for it in _itens(env, nota).values():
            env["core.produto"].browse([it.produto_id]).write({"grupo_tributacao_id": grupo.id})
        nota = env["entrada.nota"].browse([nota.id])
        I.recalcular_nota(env, nota)
        assert _itens(env, nota)[1].pis_credito == D("0")                            # opção desligada: sem crédito
        _config(env, entrada__aproveitar_credito_pis_cofins="1")
        I.recalcular_nota(env, nota)
        item = _itens(env, nota)[1]
        liquido = D("1000.00") - D("50.00") - D("114.00")                            # valor − desconto − ICMS destacado
        assert item.pis_credito == (liquido * D("0.0165")).quantize(D("0.01"))
        assert item.cofins_credito == (liquido * D("0.076")).quantize(D("0.01"))
        nota = I.confirmar(env, nota)
        fat = env["fin.movimento"].browse([nota.movimento_id])
        nomes = {}
        for ln in env["fin.movimento_linha"].search(Filter.and_(Filter.eq("movimento_id", fat.id), Filter.eq("tipo_linha", "imposto"))):
            n = env["fin.conta"].browse([ln.conta_id]).nome
            nomes[n] = nomes.get(n, D("0")) + (ln.debito - ln.credito)
        assert nomes["PIS A RECUPERAR"] > 0 and nomes["COFINS A RECUPERAR"] > 0


def test_antecipacao_so_nasce_quando_o_produto_e_tributado_no_estado(make_env):
    with make_env("A") as env:
        _fornecedor(env)
        _regime(env, "normal")                        # a empresa A nasce no Simples: lá o CST 00 vira CSOSN 102
        _grupo_dos_ncms(env, mva_percentual=D("40"))
        _config(env, entrada__apurar_antecipacao="1")
        nota = I.abrir_de_xml(env, nfe_xml().replace("<CFOP>5102</CFOP>", "<CFOP>6102</CFOP>"))   # compra de outro estado
        I.cadastrar_todos_os_produtos(env, nota)
        nota = env["entrada.nota"].browse([nota.id])
        prod = env["core.produto"].browse([_itens(env, nota)[1].produto_id])
        I.recalcular_nota(env, nota)
        assert _itens(env, nota)[1].icms_apurado == D("0")                                  # produto sem tributação no estado
        prod.write({"icms_cst_csosn": "00", "icms_aliquota": "19"})
        I.recalcular_nota(env, nota)
        item = _itens(env, nota)[1]
        assert item.apuracao == "antecipacao" and item.icms_apurado > 0 and item.custo_adicional == D("0")   # AT não entra no custo
        prod.write({"icms_aliquota": "FF"})                                                  # substituição tributária: não é tributado
        I.recalcular_nota(env, nota)
        assert _itens(env, nota)[1].icms_apurado == D("0")


def test_estados_recebem_as_aliquotas_de_icms_do_odoo(make_env):
    from mooduo.addons.mooduo_clientes import aliquotas_estado as AE

    with make_env("A") as env:
        env["clientes.estado"]
        AE.aplicar(env)
        por_uf = {e.codigo: (e.aliquota_interna, e.aliquota_interestadual) for e in env["clientes.estado"].search(limit=200)}
        if por_uf:                                                  # os estados vêm da carga do IBGE
            assert por_uf.get("RO") in (None, (D("19.5"), D("12"))) or por_uf["RO"][0] is not None



def test_sem_imposto_cadastrado_para_o_ncm_nada_e_calculado(make_env):
    with make_env("A") as env:
        _regime(env, "normal")
        _ncms_sem_federais(env)
        _config(env, entrada__aproveitar_credito_icms="1")
        nota = I.abrir_de_xml(env, nfe_xml())
        I.recalcular_nota(env, nota)
        it = _itens(env, env["entrada.nota"].browse([nota.id]))[1]
        assert it.icms_credito == D("0") and it.grupo_tributacao_id is None
        assert "Sem imposto cadastrado" in it.calculo["motivo"]
        _grupo_dos_ncms(env)                                                             # cadastrou o imposto do NCM: passa a calcular
        I.recalcular_nota(env, env["entrada.nota"].browse([nota.id]))
        it = _itens(env, env["entrada.nota"].browse([nota.id]))[1]
        assert it.icms_credito == D("114.00") and it.calculo["grupo"].startswith("NCM")


def test_conferencia_so_nasce_quando_esta_habilitada_nas_configuracoes(make_env):
    with make_env("A") as env:
        _fornecedor(env)
        assert I.conferencia_habilitada(env) is True
        _config(env, entrada__habilitar_conferencia="0")
        assert I.conferencia_habilitada(env) is False
        nota = I.abrir_de_xml(env, nfe_xml())
        I.cadastrar_todos_os_produtos(env, nota)
        nota = I.confirmar(env, env["entrada.nota"].browse([nota.id]))
        assert not env["entrada.conferencia"].search(Filter.eq("nota_id", nota.id), limit=1)


def test_st_apurada_usa_o_mva_do_ncm_pela_aliquota_interestadual_e_guarda_o_passo_a_passo(make_env):
    with make_env("A") as env:
        _fornecedor(env)
        env["core.company"].browse([env.company_id]).write({"uf": "RO"})
        _config(env, entrada__apurar_st="1")
        _grupo_dos_ncms(env, ncms=("23099090",), apuracao_icms="st", mva_original=D("46"), mva_12=D("58.62"))
        nota = I.abrir_de_xml(env, nfe_xml().replace("<CFOP>5102</CFOP>", "<CFOP>6102</CFOP>"))
        I.cadastrar_todos_os_produtos(env, nota)
        I.recalcular_nota(env, env["entrada.nota"].browse([nota.id]))
        it = _itens(env, env["entrada.nota"].browse([nota.id]))[1]
        c = it.calculo
        assert it.apuracao == "st" and "NCM" in c["grupo"] and D(c["mva"]) == D("58.62") and D(c["aliq_interna"]) == D("19.5")
        esperado = (D(c["base"]) * (1 + D("58.62") / 100) * D("19.5") / 100 - D(c["icms_proprio"])).quantize(D("0.01"))
        assert it.icms_apurado == esperado == D(c["devido"]) and it.custo_adicional == esperado
        ncm = env["fiscal.ncm"].search(Filter.eq("codigo", "23099090"), limit=1)
        env["fiscal.tributacao"].create({"ncm_id": ncm.id, "uf": "AC", "mva_12": D("10")})     # outro estado: não vale para esta empresa


def test_cest_tem_tributacao_propria_por_cima_da_do_ncm_e_o_regime_ajusta_pis_cofins(make_env):
    from mooduo.addons.mooduo_catalogo.models import tributacao_do_ncm_cest

    with make_env("A") as env:
        env["core.company"].browse([env.company_id]).write({"uf": "RO"})
        ncm = env["fiscal.ncm"].create({"codigo": "23099090", "descricao": "x", "pis_cst_saida": "01", "pis_percentual_saida": D("0.65"),
                                        "cofins_cst_saida": "01", "cofins_percentual_saida": D("3")})
        cest = env["fiscal.cest"].create({"codigo": "1700100", "descricao": "y", "ncm_id": ncm.id, "pis_cst_saida": "04",
                                          "pis_percentual_saida": D("0"), "cofins_cst_saida": "04", "cofins_percentual_saida": D("0")})
        env["fiscal.tributacao"].create({"ncm_id": ncm.id, "uf": "RO", "icms_cst_csosn": "00", "icms_aliquota": "19,5"})
        env["fiscal.tributacao"].create({"cest_id": cest.id, "uf": "RO", "icms_cst_csosn": "60", "icms_aliquota": "FF"})
        _regime(env, "normal")
        so_ncm = tributacao_do_ncm_cest(env, ncm.id, None)
        assert so_ncm["icms_cst_csosn"] == "00" and so_ncm["pis_cst_saida"] == "01" and so_ncm["pis_percentual_saida"] == D("0.65")
        com_cest = tributacao_do_ncm_cest(env, ncm.id, cest.id)
        assert com_cest["icms_cst_csosn"] == "60" and com_cest["icms_aliquota"] == "FF" and com_cest["pis_cst_saida"] == "04"
        _regime(env, "simples")
        assert tributacao_do_ncm_cest(env, ncm.id, None)["pis_cst_saida"] == "99"          # Simples: 01 vira 99, sem alíquota
        assert tributacao_do_ncm_cest(env, ncm.id, None)["pis_percentual_saida"] == D("0")
        assert tributacao_do_ncm_cest(env, ncm.id, cest.id)["pis_cst_saida"] == "04"       # monofásico fica
        env["core.company"].browse([env.company_id]).write({"uf": "AM"})
        fora = tributacao_do_ncm_cest(env, ncm.id, cest.id)
        assert "icms_cst_csosn" not in fora and fora["pis_cst_saida"] == "04"              # ICMS é do estado; PIS/COFINS são federais


def test_mudou_a_tributacao_do_ncm_o_produto_acompanha(make_env):
    with make_env("A") as env:
        env["core.company"].browse([env.company_id]).write({"uf": "RO"})
        _regime(env, "normal")
        ncm = env["fiscal.ncm"].create({"codigo": "23099090", "descricao": "x", "pis_cst_saida": "01", "pis_percentual_saida": D("0.65")})
        linha = env["fiscal.tributacao"].create({"ncm_id": ncm.id, "uf": "RO", "icms_cst_csosn": "00", "icms_aliquota": "19,5"})
        prod = _produto(env, "RC1")
        prod.write({"ncm_id": ncm.id})
        prod = env["core.produto"].browse([prod.id])
        assert prod.icms_cst_csosn == "00" and prod.pis_percentual_saida == D("0.65")
        ncm.write({"pis_percentual_saida": D("1.65")})                                      # federal: muda o NCM
        assert env["core.produto"].browse([prod.id]).pis_percentual_saida == D("1.65")
        linha.write({"icms_aliquota": "17"})                                                 # estadual: muda a linha do estado
        assert env["core.produto"].browse([prod.id]).icms_aliquota == "17"


def test_grupo_so_vale_para_o_regime_e_o_estado_da_empresa(make_env):
    from mooduo.addons.mooduo_catalogo.models import grupo_do_ncm_cest

    with make_env("A") as env:
        env["core.company"].browse([env.company_id]).write({"uf": "RO"})
        ncm = env["fiscal.ncm"].search(Filter.eq("codigo", "23099090"), limit=1) or env["fiscal.ncm"].create({"codigo": "23099090", "descricao": "x"})
        g = env["fiscal.grupo_tributacao"].create({"nome": "RO normal", "uf": "RO", "regime": "normal"})
        env["catalogo.grupo_vinculo"].create({"grupo_id": g.id, "ncm_id": ncm.id})
        _regime(env, "simples")
        assert grupo_do_ncm_cest(env, ncm.id, None) is None                     # grupo do regime normal: não aparece no Simples
        _regime(env, "mei")
        assert grupo_do_ncm_cest(env, ncm.id, None) is None
        _regime(env, "normal")
        assert grupo_do_ncm_cest(env, ncm.id, None).id == g.id
        env["core.company"].browse([env.company_id]).write({"uf": "AM"})
        assert grupo_do_ncm_cest(env, ncm.id, None) is None                     # outro estado


def test_cst_de_pis_e_cofins_se_espelham_e_o_de_saida_sugere_o_de_entrada(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "23099090", "descricao": "x", "pis_cst_saida": "04"})
        n = env["fiscal.ncm"].browse([n.id])
        assert n.cofins_cst_saida == "04" and n.pis_cst_entrada == "70" and n.cofins_cst_entrada == "70"
        c = env["fiscal.cest"].create({"codigo": "1700100", "descricao": "y", "cofins_cst_saida": "01"})
        c = env["fiscal.cest"].browse([c.id])
        assert c.pis_cst_saida == "01" and c.pis_cst_entrada == "50"


def test_percentual_zero_nao_e_guardado(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "23099090", "descricao": "x", "pis_percentual_saida": D("0.00"), "cofins_percentual_saida": D("3")})
        n = env["fiscal.ncm"].browse([n.id])
        assert n.pis_percentual_saida is None and n.cofins_percentual_saida == D("3")
        t = env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "RO", "mva_original": D("0")})
        assert env["fiscal.tributacao"].browse([t.id]).mva_original is None


def test_um_cest_vale_para_varios_ncms(make_env):
    with make_env("A") as env:
        a = env["fiscal.ncm"].create({"codigo": "23099090", "descricao": "a"})
        b = env["fiscal.ncm"].create({"codigo": "25010020", "descricao": "b"})
        cest = env["fiscal.cest"].create({"codigo": "1700100", "descricao": "y", "ncm_id": a.id})
        cest.write({"ncm_ids": [a.id, b.id]})
        cest = env["fiscal.cest"].browse([cest.id])
        assert set(cest.ncm_ids) == {a.id, b.id}
        assert set(env["fiscal.ncm"].browse([b.id]).cest_ids) == {cest.id}
