"""QA — entrada de NF-e: o que vira dinheiro (fatura de fornecedor, parcelas a pagar, impostos e estorno).

Complementa tests/test_entrada.py e tests/test_fatura.py sem repetir o fluxo feliz padrão. Foco: divergência
entre total dos itens e duplicatas, duplicatas atípicas, itens sem valor, rateio de frete/outras, ST/IPI no valor
da fatura, partidas dobradas, confirmar/estornar duas vezes, pagamento depois do estorno e isolamento por empresa.
Casos em docs/qa/entrada.md. Bugs em docs/qa/BUGS_entrada_dfe_studio.md.
"""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_entrada import importacao as I
from mooduo.addons.mooduo_entrada import xml_entrada
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Environment, Filter
from tests.test_entrada import CHAVE, CNPJ, NS, _fornecedor

DEST = "08777931000102"


# ------------------------------------------------------------------ construtor de NF-e sob medida
def item_xml(n, codigo, desc, qtd, vun, vprod, *, desconto="0.00", ipi=None, st=None, gtin="SEM GTIN", ncm="23099090",
             icms=None):
    ipi_x = f'<IPI><IPITrib><CST>50</CST><vIPI>{ipi}</vIPI></IPITrib></IPI>' if ipi else ""
    if st:
        icms_x = (f'<ICMS><ICMS10><orig>0</orig><CST>10</CST><vBC>{vprod}</vBC><pICMS>12.00</pICMS><vICMS>{icms or "0.00"}</vICMS>'
                  f'<vBCST>{vprod}</vBCST><vICMSST>{st}</vICMSST></ICMS10></ICMS>')
    else:
        icms_x = f'<ICMS><ICMS00><orig>0</orig><CST>00</CST><vBC>{vprod}</vBC><pICMS>12.00</pICMS><vICMS>{icms or "0.00"}</vICMS></ICMS00></ICMS>'
    return (f'<det nItem="{n}"><prod><cProd>{codigo}</cProd><cEAN>{gtin}</cEAN><xProd>{desc}</xProd><NCM>{ncm}</NCM>'
            f'<CFOP>5102</CFOP><uCom>UN</uCom><qCom>{qtd}</qCom><vUnCom>{vun}</vUnCom><vProd>{vprod}</vProd>'
            f'<vDesc>{desconto}</vDesc></prod><imposto>{icms_x}{ipi_x}</imposto></det>')


def nfe(itens, dups=(), *, chave=CHAVE, frete="0.00", outras="0.00", vnf="0.00", emissao="2026-09-14T10:00:00-04:00",
        tpag="15", cnpj=CNPJ):
    cobr = "".join(f'<dup><nDup>{n}</nDup><dVenc>{v}</dVenc><vDup>{val}</vDup></dup>' for n, v, val in dups)
    cobr = f"<cobr>{cobr}</cobr>" if cobr else ""
    return (
        f'<nfeProc xmlns="{NS}" versao="4.00"><NFe><infNFe Id="NFe{chave}" versao="4.00"><ide><natOp>Venda</natOp><mod>55</mod>'
        f'<serie>1</serie><nNF>777</nNF><dhEmi>{emissao}</dhEmi></ide>'
        f'<emit><CNPJ>{cnpj}</CNPJ><xNome>FORNECEDOR LTDA</xNome><xFant>Fornecedor</xFant><enderEmit><xLgr>Rua A</xLgr><nro>10</nro>'
        f'<xBairro>Centro</xBairro><xMun>Porto Velho</xMun><UF>RO</UF><CEP>76800000</CEP></enderEmit><IE>1234567</IE></emit>'
        f'<dest><CNPJ>{DEST}</CNPJ><xNome>CLIENTE SA</xNome></dest>{"".join(itens)}'
        f'<total><ICMSTot><vProd>0</vProd><vFrete>{frete}</vFrete><vOutro>{outras}</vOutro><vNF>{vnf}</vNF></ICMSTot></total>'
        f'<transp><modFrete>0</modFrete></transp>{cobr}<pag><detPag><tPag>{tpag}</tPag><vPag>{vnf}</vPag></detPag></pag>'
        f'</infNFe></NFe></nfeProc>')


def _abrir(env, xml, **opcoes):
    """Fornecedor + nota aberta + produtos cadastrados + CFOP: pronta para confirmar."""
    if not I.achar_fornecedor(env, CNPJ):
        _fornecedor(env)
    nota = I.abrir_de_xml(env, xml)
    I.cadastrar_todos_os_produtos(env, nota)
    return I.configurar(env, env["entrada.nota"].browse([nota.id]), cfop_entrada="1102", **opcoes)


def _confirmar(env, xml, **opcoes):
    return I.confirmar(env, _abrir(env, xml, **opcoes))


def _fatura(env, nota):
    return env["fin.movimento"].browse([nota.movimento_id])


def _linhas(env, mov):
    return list(env["fin.movimento_linha"].search(Filter.eq("movimento_id", mov.id), order="sequencia, id"))


def _parcelas_fin(env, mov):
    return list(env["fin.parcela"].search(Filter.eq("movimento_id", mov.id), order="numero"))


def _balanceada(env, mov) -> D:
    ls = _linhas(env, mov)
    d, c = sum((ln.debito or D("0") for ln in ls), D("0")), sum((ln.credito or D("0") for ln in ls), D("0"))
    assert d == c, f"partidas desbalanceadas: débito {d} x crédito {c}"
    return d


DUP2 = (("001", "2026-10-14", "500.00"), ("002", "2026-11-14", "500.00"))
ITENS_1000 = [item_xml(1, "A1", "Item A", "10.0000", "50.0000", "500.00"), item_xml(2, "B1", "Item B", "5.0000", "100.0000", "500.00")]


# ------------------------------------------------------------------ fatura x duplicatas
def test_deve_faturar_pelo_total_das_duplicatas_quando_ha_acrescimo_na_cobranca(make_env):
    with make_env("A") as env:
        # Arrange: itens somam 1000,00 mas a cobrança (duplicatas) soma 1050,00 (juros/embalagem fora dos itens)
        xml = nfe(ITENS_1000, (("001", "2026-10-14", "525.00"), ("002", "2026-11-14", "525.00")), vnf="1050.00")
        # Act
        nota = _confirmar(env, xml)
        fat = _fatura(env, nota)
        # Assert: a fatura fecha com o que será pago; o ajuste fica no último item
        assert fat.estado == "lancado" and fat.valor_total == D("1050.00")
        assert _balanceada(env, fat) == D("1050.00")
        assert [p.valor for p in _parcelas_fin(env, fat)] == [D("525.00"), D("525.00")]
        assert sum(p.valor for p in env["entrada.parcela"].search(Filter.eq("chave", CHAVE))) == D("1050.00")


def test_deve_faturar_pelo_total_das_duplicatas_quando_ha_desconto_na_cobranca(make_env):
    with make_env("A") as env:
        xml = nfe(ITENS_1000, (("001", "2026-10-14", "450.00"), ("002", "2026-11-14", "450.00")), vnf="900.00")
        nota = _confirmar(env, xml)
        fat = _fatura(env, nota)
        assert fat.valor_total == D("900.00") and _balanceada(env, fat) == D("900.00")


def test_deve_recusar_confirmacao_quando_duplicatas_zeram_o_ultimo_item(make_env):
    with make_env("A") as env:
        # Arrange: duplicata de 1,00 contra itens de 1000,00 → o ajuste deixaria o último item negativo
        xml = nfe(ITENS_1000, (("001", "2026-10-14", "1.00"),), vnf="1.00")
        nota = _abrir(env, xml)
        # Act / Assert
        with pytest.raises(F.FaturaErro, match="não fecha com as duplicatas"):
            I.confirmar(env, nota)


def test_deve_faturar_pelo_total_dos_itens_quando_nota_nao_tem_duplicata(make_env):
    with make_env("A") as env:
        # Arrange
        xml = nfe(ITENS_1000, (), vnf="1000.00")
        # Act
        nota = _confirmar(env, xml)
        fat = _fatura(env, nota)
        # Assert: uma contrapartida só, vencendo na data de entrega; uma parcela no valor da nota
        contras = [ln for ln in _linhas(env, fat) if ln.tipo_linha == "contrapartida"]
        assert len(contras) == 1 and contras[0].credito == D("1000.00") and contras[0].vencimento == nota.data_entrega
        pf = _parcelas_fin(env, fat)
        assert len(pf) == 1 and pf[0].valor == D("1000.00") and pf[0].vencimento == nota.data_entrega
        assert env["entrada.parcela"].search_count(Filter.eq("chave", CHAVE)) == 0       # sem duplicata: nada de conta a pagar do XML


def test_deve_ignorar_duplicata_zerada_ou_negativa_na_fatura(make_env):
    with make_env("A") as env:
        # Arrange: duas duplicatas válidas + uma zerada + uma negativa (lixo do emissor)
        dups = (("001", "2026-10-14", "500.00"), ("002", "2026-11-14", "0.00"), ("003", "2026-12-14", "-10.00"),
                ("004", "2027-01-14", "500.00"))
        nota = _confirmar(env, nfe(ITENS_1000, dups, vnf="1000.00"))
        fat = _fatura(env, nota)
        # Assert
        assert [p.valor for p in _parcelas_fin(env, fat)] == [D("500.00"), D("500.00")]
        assert fat.valor_total == D("1000.00") and _balanceada(env, fat) == D("1000.00")


def test_deve_numerar_parcelas_em_sequencia_quando_duplicata_vem_sem_numero(make_env):
    with make_env("A") as env:
        dups = (("", "2026-10-14", "500.00"), ("", "2026-11-14", "500.00"))
        nota = _confirmar(env, nfe(ITENS_1000, dups, vnf="1000.00"))
        assert [p.numero for p in env["entrada.parcela"].search(Filter.eq("chave", CHAVE), order="numero")] == ["1", "2"]
        assert [p.numero for p in _parcelas_fin(env, _fatura(env, nota))] == [1, 2]


def test_deve_manter_parcelas_na_ordem_de_vencimento_do_xml(make_env):
    with make_env("A") as env:
        dups = tuple((f"{i:03d}", f"2026-{9 + i:02d}-10", "250.00") for i in range(1, 4)) + (("004", "2027-01-10", "250.00"),)
        nota = _confirmar(env, nfe(ITENS_1000, dups, vnf="1000.00"))
        vencs = [str(p.vencimento) for p in env["entrada.parcela"].search(Filter.eq("chave", CHAVE), order="vencimento")]
        assert vencs == ["2026-10-10", "2026-11-10", "2026-12-10", "2027-01-10"]
        assert sum(p.valor for p in _parcelas_fin(env, _fatura(env, nota))) == D("1000.00")


def test_deve_gerar_uma_conta_a_pagar_por_duplicata_mesmo_com_numero_repetido(make_env):
    with make_env("A") as env:
        # Arrange: o fornecedor repete o número da nota (nDup) em todas as parcelas, o que é comum e válido no XML
        dups = (("777", "2026-10-14", "500.00"), ("777", "2026-11-14", "500.00"))
        # Act
        nota = _confirmar(env, nfe(ITENS_1000, dups, vnf="1000.00"))
        # Assert: a fatura tem 2 parcelas (1000,00) e as contas a pagar também deveriam somar 1000,00
        assert sum(p.valor for p in _parcelas_fin(env, _fatura(env, nota))) == D("1000.00")
        ep = list(env["entrada.parcela"].search(Filter.eq("chave", CHAVE), order="vencimento"))
        assert sum(p.valor for p in ep) == D("1000.00")
        assert [p.numero for p in ep] == ["777", "777/2"]          # chave+número é único: o repetido ganha sufixo


def test_deve_guardar_vencimento_vazio_quando_data_da_duplicata_e_invalida(make_env):
    with make_env("A") as env:
        # Arrange: vencimento impossível no XML
        dups = (("001", "2026-13-45", "500.00"), ("002", "2026-11-14", "500.00"))
        # Act
        nota = _confirmar(env, nfe(ITENS_1000, dups, vnf="1000.00"))
        # Assert: a conta a pagar nasce sem vencimento (a tela permite corrigir); a fatura usa a data de entrega/emissão
        ep = {p.numero: p for p in env["entrada.parcela"].search(Filter.eq("chave", CHAVE))}
        assert ep["001"].vencimento is None and str(ep["002"].vencimento) == "2026-11-14"
        pf = _parcelas_fin(env, _fatura(env, nota))
        assert len(pf) == 2 and all(p.vencimento for p in pf)


# ------------------------------------------------------------------ valor da fatura: IPI, ST, frete, desconto
def test_deve_somar_ipi_e_st_ao_valor_da_fatura(make_env):
    with make_env("A") as env:
        # Arrange: 1 item de 200,00 com IPI 10,00 e ICMS-ST 25,00 → a pagar 235,00
        itens = [item_xml(1, "ST1", "Item com ST", "2.0000", "100.0000", "200.00", ipi="10.00", st="25.00")]
        xml = nfe(itens, (("001", "2026-10-14", "235.00"),), vnf="235.00")
        # Act
        nota = _confirmar(env, xml)
        fat = _fatura(env, nota)
        # Assert
        assert fat.valor_total == D("235.00") and _balanceada(env, fat) == D("235.00")
        it = list(env["entrada.item"].search(Filter.eq("nota_id", nota.id)))[0]
        assert it.impostos["icms"]["st_valor"] == "25.00" and it.impostos["ipi"]["valor"] == "10.00"


def test_deve_abater_desconto_do_item_no_valor_da_fatura(make_env):
    with make_env("A") as env:
        itens = [item_xml(1, "D1", "Item", "10.0000", "10.0000", "100.00", desconto="15.00")]
        nota = _confirmar(env, nfe(itens, (("001", "2026-10-14", "85.00"),), vnf="85.00"))
        assert _fatura(env, nota).valor_total == D("85.00")


def test_deve_ratear_frete_e_outras_despesas_entre_os_itens_no_valor_da_fatura(make_env):
    with make_env("A") as env:
        # Arrange: itens 500 + 500, frete 30 e outras 10 → fatura 1040
        xml = nfe(ITENS_1000, (("001", "2026-10-14", "1040.00"),), frete="30.00", outras="10.00", vnf="1040.00")
        # Act
        nota = _confirmar(env, xml)
        itens = list(env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n"))
        # Assert
        assert [i.frete_rateado for i in itens] == [D("15.00"), D("15.00")]
        assert [i.outras_rateado for i in itens] == [D("5.00"), D("5.00")]
        assert _fatura(env, nota).valor_total == D("1040.00")


def test_deve_somar_frete_digitado_nas_opcoes_ao_valor_da_fatura(make_env):
    with make_env("A") as env:
        # frete digitado depois de abrir a nota; a duplicata do XML (1000) não o inclui → o ajuste do último item mantém a soma
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"), rateio_frete=D("20.00"))
        itens = list(env["entrada.item"].search(Filter.eq("nota_id", nota.id), order="n"))
        assert sum(i.frete_rateado for i in itens) == D("20.00")
        assert _fatura(env, nota).valor_total == D("1000.00")


def test_deve_aceitar_valor_muito_grande_sem_perder_centavos(make_env):
    with make_env("A") as env:
        grande = "9999999999.99"
        itens = [item_xml(1, "G1", "Item caro", "1.0000", grande, grande)]
        nota = _confirmar(env, nfe(itens, (("001", "2026-10-14", grande),), vnf=grande))
        fat = _fatura(env, nota)
        assert fat.valor_total == D(grande) and _balanceada(env, fat) == D(grande)


def test_deve_usar_quantidade_um_quando_preco_unitario_nao_fecha_o_total_da_linha(make_env):
    with make_env("A") as env:
        # Arrange: 3.000.000 un por R$ 1,00 → preço unitário (6 casas) arredonda para 0 e perderia o total;
        # a linha da compra vai com qtd 1 e preço 1,00 (o centavo é preservado)
        itens = [item_xml(1, "R1", "Granel", "3000000.0000", "0.0000003", "1.00")]
        nota = _confirmar(env, nfe(itens, (("001", "2026-10-14", "1.00"),), vnf="1.00"))
        ci = list(env["compra.item"].search(Filter.eq("pedido_id", nota.compra_id)))[0]
        assert (ci.quantidade, ci.preco_unitario) == (D("1"), D("1.00"))
        assert _fatura(env, nota).valor_total == D("1.00")


def test_deve_manter_quantidade_e_preco_quando_unitario_com_seis_casas_fecha_o_total(make_env):
    with make_env("A") as env:
        # 3 × 3,333333 = 9,999999 → arredonda para 10,00: mantém a quantidade da nota
        itens = [item_xml(1, "R3", "Dizima", "3.0000", "3.3333", "10.00")]
        nota = _confirmar(env, nfe(itens, (("001", "2026-10-14", "10.00"),), vnf="10.00"))
        ci = list(env["compra.item"].search(Filter.eq("pedido_id", nota.compra_id)))[0]
        assert ci.quantidade == D("3.0000") and (ci.quantidade * ci.preco_unitario).quantize(D("0.01")) == D("10.00")


def test_deve_manter_quantidade_da_nota_quando_preco_fecha_o_total(make_env):
    with make_env("A") as env:
        itens = [item_xml(1, "R2", "Exato", "4.0000", "2.5000", "10.00")]
        nota = _confirmar(env, nfe(itens, (("001", "2026-10-14", "10.00"),), vnf="10.00"))
        ci = list(env["compra.item"].search(Filter.eq("pedido_id", nota.compra_id)))[0]
        assert (ci.quantidade, ci.preco_unitario) == (D("4.0000"), D("2.5000"))


# ------------------------------------------------------------------ itens sem valor (bonificação)
def test_deve_dar_entrada_no_estoque_sem_faturar_item_bonificado(make_env):
    with make_env("A") as env:
        # Arrange: item B bonificado (valor 0): entra no estoque, não entra na fatura
        itens = [item_xml(1, "A1", "Item A", "10.0000", "50.0000", "500.00"),
                 item_xml(2, "BON", "Brinde", "3.0000", "0.0000", "0.00")]
        nota = _confirmar(env, nfe(itens, (("001", "2026-10-14", "500.00"),), vnf="500.00"))
        # Assert
        fat = _fatura(env, nota)
        assert fat.valor_total == D("500.00") and _balanceada(env, fat) == D("500.00")
        assert env["estoque.movimento"].search_count(Filter.eq("origem_id", nota.id)) == 2
        ci = list(env["compra.item"].search(Filter.eq("pedido_id", nota.compra_id)))
        assert len(ci) == 1


def test_deve_recusar_faturar_quando_todos_os_itens_tem_valor_zero(make_env):
    with make_env("A") as env:
        itens = [item_xml(1, "Z1", "Amostra", "5.0000", "0.0000", "0.00")]
        nota = _abrir(env, nfe(itens, (), vnf="0.00"))
        with pytest.raises(F.FaturaErro, match="não tem valor para faturar"):
            I.confirmar(env, nota)


# ------------------------------------------------------------------ partidas, impostos e conta do fornecedor
def test_deve_creditar_a_conta_a_pagar_do_fornecedor_pelo_total_da_nota(make_env):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"))
        fat = _fatura(env, nota)
        forn = env["core.parceiro"].browse([nota.fornecedor_id])
        conta_pagar = env["fin.conta"].browse([forn.conta_pagamento_id])
        creditos = [ln for ln in _linhas(env, fat) if ln.tipo_linha == "contrapartida"]
        assert {ln.conta_id for ln in creditos} == {conta_pagar.id}
        assert {ln.parceiro_id for ln in creditos} == {forn.id}
        assert sum(ln.credito for ln in creditos) == D("1000.00") and all(not ln.debito for ln in creditos)


def test_deve_ligar_cada_contrapartida_a_sua_parcela(make_env):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"))
        fat = _fatura(env, nota)
        contras = [ln for ln in _linhas(env, fat) if ln.tipo_linha == "contrapartida"]
        parcelas = {p.id: p for p in _parcelas_fin(env, fat)}
        assert len(contras) == 2 and all(ln.parcela_id in parcelas for ln in contras)
        assert len({ln.parcela_id for ln in contras}) == 2
        assert all(parcelas[ln.parcela_id].valor == ln.credito for ln in contras)


def test_deve_gravar_dados_fiscais_do_xml_na_linha_da_fatura(make_env):
    with make_env("A") as env:
        itens = [item_xml(1, "F1", "Item fiscal", "1.0000", "100.0000", "100.00", icms="12.00")]
        nota = _confirmar(env, nfe(itens, (("001", "2026-10-14", "100.00"),), vnf="100.00"))
        prod = [ln for ln in _linhas(env, _fatura(env, nota)) if ln.tipo_linha == "produto"][0]
        assert prod.ncm == "23099090" and prod.cfop == "1102" and prod.cst_icms == "00"
        assert prod.icms_base == D("100.00") and prod.icms_aliquota == D("12.00") and prod.icms_valor == D("12.00")


def test_deve_usar_data_de_emissao_da_nota_como_data_da_fatura(make_env):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00", emissao="2026-03-05T08:00:00-04:00"))
        assert str(_fatura(env, nota).data) == "2026-03-05"


def test_deve_amarrar_compra_fatura_e_forma_de_pagamento_da_nota(make_env):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00", tpag="01"))        # 01 = dinheiro
        ped = env["compra.pedido"].browse([nota.compra_id])
        fat = _fatura(env, nota)
        assert ped.chave == CHAVE and ped.nota_entrada_id == nota.id and ped.estado == "faturado"
        assert ped.forma_pagamento_id and fat.forma_pagamento_id == ped.forma_pagamento_id
        forma = env["pgto.forma"].browse([ped.forma_pagamento_id])
        assert forma.tipo == "dinheiro"


def test_deve_ficar_sem_forma_de_pagamento_quando_tpag_nao_e_reconhecido(make_env):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00", tpag="99"))
        assert env["compra.pedido"].browse([nota.compra_id]).forma_pagamento_id is None


# ------------------------------------------------------------------ confirmar e estornar: repetição e ordem
def test_deve_recusar_confirmar_duas_vezes_sem_duplicar_fatura_nem_estoque(make_env):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"))
        with pytest.raises(I.EntradaErro, match="já foi confirmada"):
            I.confirmar(env, nota)
        assert env["fin.movimento"].search_count(Filter.eq("compra_id", nota.compra_id)) == 1
        assert env["estoque.movimento"].search_count(Filter.eq("origem_id", nota.id)) == 2
        assert env["entrada.parcela"].search_count(Filter.eq("chave", CHAVE)) == 2


def test_deve_recusar_estornar_rascunho_e_nao_mexer_em_nada(make_env):
    with make_env("A") as env:
        nota = _abrir(env, nfe(ITENS_1000, DUP2, vnf="1000.00"))
        with pytest.raises(I.EntradaErro, match="Só uma nota confirmada"):
            I.estornar(env, nota)
        assert env["entrada.nota"].browse([nota.id]).estado == "rascunho"


def test_deve_estornar_na_ordem_certa_fatura_compra_parcelas_e_estoque(make_env):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"))
        fat = _fatura(env, nota)
        # Act
        I.estornar(env, nota)
        # Assert
        assert env["fin.movimento"].browse([fat.id]).estornado is True
        rev = env["fin.movimento"].search(Filter.eq("estorno_de", fat.id), limit=1)
        assert rev.estado == "lancado" and rev.tipo == "devolucao_compra" and rev.valor_total == D("1000.00")
        assert _balanceada(env, rev) == D("1000.00")
        assert env["compra.pedido"].browse([nota.compra_id]).estado == "cancelado"
        assert {p.situacao for p in env["entrada.parcela"].search(Filter.eq("chave", CHAVE))} == {"cancelada"}
        movs = list(env["estoque.movimento"].search(Filter.eq("origem_id", nota.id)))
        assert sum(m.quantidade for m in movs) == D("0")                          # entrada e estorno se anulam
        assert {m.tipo for m in movs} == {"entrada", "estorno"}


def test_deve_estornar_nota_com_fatura_adiada_sem_gerar_estorno_financeiro(make_env):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"), fatura_adiada=True)
        assert not nota.movimento_id
        I.estornar(env, nota)
        assert env["compra.pedido"].browse([nota.compra_id]).estado == "cancelado"
        assert env["fin.movimento"].search_count(Filter.eq("compra_id", nota.compra_id)) == 0
        assert env["entrada.nota"].browse([nota.id]).estado == "estornada"


def test_deve_refaturar_apos_estorno_ao_reimportar_a_mesma_chave(make_env):
    with make_env("A") as env:
        xml = nfe(ITENS_1000, DUP2, vnf="1000.00")
        nota = _confirmar(env, xml)
        I.estornar(env, nota)
        # a chave volta a ser importável; a nova nota gera outra compra e outra fatura, sem herdar a estornada
        nova = I.confirmar(env, _abrir(env, xml))
        assert nova.id != nota.id and nova.compra_id != nota.compra_id and nova.movimento_id != nota.movimento_id
        assert env["fin.movimento"].browse([nova.movimento_id]).estornado is False
        assert env["entrada.nota"].search_count(Filter.and_(Filter.eq("chave", CHAVE), Filter.eq("estado", "confirmada"))) == 1


def test_deve_gerar_fatura_adiada_apenas_uma_vez(make_env):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"), fatura_adiada=True)
        I.gerar_fatura_adiada(env, nota)
        I.gerar_fatura_adiada(env, env["entrada.nota"].browse([nota.id]))            # clique duplo / repetição
        assert env["fin.movimento"].search_count(Filter.eq("compra_id", nota.compra_id)) == 1
        assert env["entrada.parcela"].search_count(Filter.eq("chave", CHAVE)) == 2


def test_deve_recusar_gerar_fatura_adiada_de_nota_em_rascunho(make_env):
    with make_env("A") as env:
        nota = _abrir(env, nfe(ITENS_1000, DUP2, vnf="1000.00"), fatura_adiada=True)
        with pytest.raises(I.EntradaErro, match="Só uma nota confirmada gera a fatura"):
            I.gerar_fatura_adiada(env, nota)


# ------------------------------------------------------------------ pagamento x estorno
def _diario_banco(env):
    cb = env["fin.conta_bancaria"].create({"nome": "Banco QA", "tipo_conta": "corrente", "conta_id": F.conta(env, "banco").id})
    return env["fin.diario"].create({"tipo": "banco", "codigo": "QAB", "nome": "Banco QA", "conta_bancaria_id": cb.id})


def test_deve_baixar_parcela_da_fatura_da_entrada_e_reduzir_o_saldo(make_env):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"))
        fat = _fatura(env, nota)
        dia = _diario_banco(env)
        contra = [ln for ln in _linhas(env, fat) if ln.tipo_linha == "contrapartida"][0]
        pag = F.pagar_ou_receber(env, contra.id, dia.id)
        assert pag.estado == "lancado" and pag.valor_total == D("500.00")
        p1 = env["fin.parcela"].browse([contra.parcela_id])
        assert p1.situacao == "paga" and p1.pago == D("500.00")
        assert sum(p.valor for p in _parcelas_fin(env, fat) if p.situacao == "aberta") == D("500.00")


def test_deve_recusar_pagar_parcela_de_fatura_ja_estornada_pela_entrada(make_env):
    with make_env("A") as env:
        # Arrange: nota confirmada e depois estornada: a dívida deixou de existir
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"))
        fat = _fatura(env, nota)
        dia = _diario_banco(env)
        contra = [ln for ln in _linhas(env, fat) if ln.tipo_linha == "contrapartida"][0]
        I.estornar(env, nota)
        # Act / Assert: pagar a parcela do documento estornado mandaria dinheiro por uma dívida inexistente
        with pytest.raises(F.FaturaErro):
            F.pagar_ou_receber(env, contra.id, dia.id)


def test_deve_cancelar_parcelas_financeiras_quando_a_entrada_e_estornada(make_env):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"))
        fat = _fatura(env, nota)
        I.estornar(env, nota)
        # as parcelas da fatura estornada não podem continuar "abertas" (apareceriam em contas a pagar)
        assert {p.situacao for p in _parcelas_fin(env, fat)} <= {"cancelada"}


def test_deve_gerar_contas_a_pagar_da_nova_nota_ao_reimportar_chave_estornada(make_env):
    with make_env("A") as env:
        xml = nfe(ITENS_1000, DUP2, vnf="1000.00")
        velha = _confirmar(env, xml)
        I.estornar(env, velha)
        nova = I.confirmar(env, _abrir(env, xml))
        # chave+número é único por empresa: a nova nota reaproveita as parcelas canceladas da estornada e as reabre
        novas = list(env["entrada.parcela"].search(Filter.eq("nota_id", nova.id)))
        assert len(novas) == 2 and {p.situacao for p in novas} == {"aberta"}
        assert sum(p.valor for p in novas) == D("1000.00")
        assert env["entrada.parcela"].search_count(Filter.eq("nota_id", velha.id)) == 0
        assert env["entrada.parcela"].search_count(Filter.eq("chave", CHAVE)) == 2


# BUG-ENTRADA-03 corrigido: o estorno da fatura de fornecedor já cancela as parcelas abertas (era xfail strict)
def test_deve_cancelar_parcelas_abertas_da_fatura_estornada_pela_propria_fatura(make_env):
    """Estorno direto da fatura de fornecedor (fora da entrada): as parcelas também deveriam sair de "abertas"."""
    with make_env("A") as env:
        forn = _fornecedor(env)
        prod = env["core.produto"].create({"sku": "ESTF-1", "nome": "Item", "preco_base": D("10")})
        ped = env["compra.pedido"].create({"parceiro_id": forn.id, "item_ids": [("create", {
            "produto_id": prod.id, "descricao": "Mercadoria", "quantidade": D("2"), "preco_unitario": D("10")})]})
        fat = F.lancar(env, F.confirmar_compra(env, ped))
        assert [p.situacao for p in _parcelas_fin(env, fat)] == ["aberta"]
        F.estornar_movimento(env, fat)
        assert {p.situacao for p in _parcelas_fin(env, fat)} <= {"cancelada"}


# ------------------------------------------------------------------ isolamento por empresa
def test_deve_isolar_nota_fatura_parcelas_e_conferencia_por_empresa(make_env, companies):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"))
        outra = Environment(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]],
                            node_id=env.node_id, node_tag=env.node_tag)
        outra.apply_db_context()
        assert outra["entrada.nota"].search_count(Filter.eq("id", nota.id)) == 0
        assert outra["entrada.parcela"].search_count(Filter.eq("chave", CHAVE)) == 0
        assert outra["fin.movimento"].search_count(Filter.eq("id", nota.movimento_id)) == 0
        assert outra["fin.parcela"].search_count(Filter.eq("movimento_id", nota.movimento_id)) == 0
        assert outra["estoque.movimento"].search_count(Filter.eq("origem_id", nota.id)) == 0
        # a empresa B pode importar a mesma chave sem esbarrar na A (a chave é por empresa)
        _fornecedor(outra)
        b = I.abrir_de_xml(outra, nfe(ITENS_1000, DUP2, vnf="1000.00"))
        assert b.id != nota.id and b.estado == "rascunho"


def test_nao_deve_estornar_nota_de_outra_empresa(make_env, companies):
    with make_env("A") as env:
        nota = _confirmar(env, nfe(ITENS_1000, DUP2, vnf="1000.00"))
        outra = Environment(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]],
                            node_id=env.node_id, node_tag=env.node_tag)
        outra.apply_db_context()
        invisivel = outra["entrada.nota"].browse([nota.id])
        assert not invisivel                                                     # RLS: a B nem enxerga a nota da A


# ------------------------------------------------------------------ leitura do XML: bordas
@pytest.mark.parametrize("xml,msg", [
    ("", "não pôde ser lido"), ("   ", "não pôde ser lido"), ("<a><b></a>", "não pôde ser lido"), ("texto solto", "não pôde ser lido"),
    (f'<cteProc xmlns="{NS}"><CTe><infCte Id="CTe{CHAVE}"/></CTe></cteProc>', "não é uma NF-e completa"),
    (f'<procEventoNFe xmlns="{NS}"><evento/></procEventoNFe>', "não é uma NF-e completa"),
])
def test_deve_recusar_xml_que_nao_e_nfe_completa(xml, msg):
    with pytest.raises(xml_entrada.XmlInvalido, match=msg):
        xml_entrada.ler_nfe(xml)


def test_deve_aceitar_xml_em_bytes_e_com_bom_utf8():
    d = xml_entrada.ler_nfe(nfe(ITENS_1000, DUP2, vnf="1000.00").encode("utf-8"))
    assert d["chave"] == CHAVE and len(d["itens"]) == 2


def test_deve_ler_nfe_sem_namespace():
    xml = nfe(ITENS_1000, DUP2, vnf="1000.00").replace(f' xmlns="{NS}"', "")
    d = xml_entrada.ler_nfe(xml)
    assert d["chave"] == CHAVE and d["itens"][0]["codigo"] == "A1"


def test_deve_devolver_chave_vazia_quando_id_nao_tem_44_digitos(make_env):
    with make_env("A") as env:
        xml = nfe(ITENS_1000, DUP2, chave="1234", vnf="1000.00")
        d = xml_entrada.ler_nfe(xml)
        assert d["chave"] == ""
        with pytest.raises(I.EntradaErro, match="chave de acesso de 44"):
            I.abrir_de_xml(env, xml)


def test_deve_tratar_numeros_com_virgula_e_campos_vazios_como_zero():
    d = xml_entrada.ler_nfe(nfe([item_xml(1, "V1", "Virgula", "2,5000", "4,00", "10,00", desconto="")],
                                (("001", "2026-10-14", "10,00"),), vnf="10,00"))
    it = d["itens"][0]
    assert it["qtd"] == D("2.5") and it["valor_total"] == D("10.00") and it["desconto"] == D("0")
    assert d["duplicatas"][0]["valor"] == "10.00"


def test_deve_ler_numero_invalido_como_zero_sem_estourar():
    d = xml_entrada.ler_nfe(nfe([item_xml(1, "X1", "Lixo", "abc", "1.00", "xyz")], vnf="0"))
    assert d["itens"][0]["qtd"] == D("0") and d["itens"][0]["valor_total"] == D("0")


def test_deve_ler_nota_sem_itens_e_sem_totais_sem_estourar():
    xml = (f'<NFe xmlns="{NS}"><infNFe Id="NFe{CHAVE}"><ide><nNF>1</nNF></ide></infNFe></NFe>')
    d = xml_entrada.ler_nfe(xml)
    assert d["itens"] == [] and d["cfop"] == "" and d["totais"]["nota"] == "0" and d["duplicatas"] == []
    assert d["emissao"] is None and d["emitente"] == {} and d["transporte"]["frete"] == ""


def test_deve_ler_dados_adicionais_de_medicamento_combustivel_e_veiculo():
    xml = (f'<NFe xmlns="{NS}"><infNFe Id="NFe{CHAVE}"><ide><nNF>1</nNF></ide>'
           f'<det nItem="1"><prod><cProd>M</cProd><cEAN>7891000100103</cEAN><xProd>Remedio</xProd><med><cProdANVISA>123</cProdANVISA></med></prod></det>'
           f'<det nItem="2"><prod><cProd>C</cProd><xProd>Gas</xProd><comb><cProdANP>210</cProdANP><pGLP>10</pGLP></comb></prod></det>'
           f'<det nItem="3"><prod><cProd>V</cProd><xProd>Carro</xProd><veicProd><chassi>9BW</chassi><xCor>Azul</xCor><anoMod>2026</anoMod>'
           f'<anoFab>2025</anoFab></veicProd></prod></det></infNFe></NFe>')
    i1, i2, i3 = xml_entrada.ler_nfe(xml)["itens"]
    assert i1["adicionais"] == {"anvisa": "123"} and i1["gtin"] == "7891000100103"
    assert i2["adicionais"] == {"anp": "210", "glp": "10"}
    assert i3["adicionais"]["veiculo"] == {"chassi": "9BW", "cor": "Azul", "ano_modelo": "2026", "ano_fabricacao": "2025"}


def test_deve_ler_cpf_do_emitente_e_destinatario_e_transporte():
    xml = (f'<NFe xmlns="{NS}"><infNFe Id="NFe{CHAVE}"><ide><nNF>1</nNF><dhEmi>lixo</dhEmi></ide>'
           f'<emit><CPF>123.456.789-09</CPF><xNome>Produtor</xNome></emit><dest><CPF>98765432100</CPF><xNome>Cli</xNome>'
           f'<enderDest><xLgr>Rua</xLgr><fone>(69) 9 9999-0000</fone></enderDest></dest>'
           f'<transp><modFrete>1</modFrete><transporta><xNome>Rapido</xNome></transporta>'
           f'<vol><qVol>3</qVol><esp>CX</esp><pesoB>12.5</pesoB></vol></transp><infAdic><infCpl>Obs</infCpl></infAdic></infNFe></NFe>')
    d = xml_entrada.ler_nfe(xml)
    assert d["emitente"]["documento"] == "12345678909" and d["destinatario"]["documento"] == "98765432100"
    assert d["destinatario"]["fone"] == "69999990000" and d["emissao"] is None
    assert d["transporte"] == {"frete": "1", "transportadora": "Rapido", "volumes": "3", "especie": "CX", "peso_bruto": "12.5"}
    assert d["informacoes"] == "Obs"


# ------------------------------------------------------------------ rateio (função pura): invariantes
@pytest.mark.parametrize("valor,base", [
    (D("100"), [D("1"), D("1"), D("1")]), (D("0.01"), [D("1"), D("1"), D("1")]), (D("10.00"), [D("333.33"), D("666.67")]),
    (D("99.99"), [D("0.01"), D("0.01"), D("100")]), (D("1"), [D("7")]), (D("50"), [D("10"), D("0"), D("30")]),
    (D("12345.67"), [D("1"), D("2"), D("3"), D("4"), D("5"), D("6"), D("7")]),
])
def test_deve_ratear_em_valor_sem_perder_nem_criar_centavo(valor, base):
    partes = I.ratear(valor, base, "valor")
    assert len(partes) == len(base) and sum(partes, D("0")) == valor
    assert all(p >= 0 for p in partes)


@pytest.mark.parametrize("valor,base,modo,esperado", [
    (D("0"), [D("1"), D("2")], "valor", [D("0"), D("0")]),
    (D("50"), [D("0"), D("0")], "valor", [D("0"), D("0")]),
    (D("50"), [], "valor", []),
    (D("10"), [D("200"), D("100")], "percentual", [D("20.00"), D("10.00")]),
    (D("2.5"), [D("100")], "percentual", [D("2.50")]),
])
def test_deve_tratar_bordas_do_rateio(valor, base, modo, esperado):
    assert I.ratear(valor, base, modo) == esperado


def test_deve_ratear_valor_negativo_como_abatimento():
    # frete negativo (crédito do fornecedor) divide-se igual aos positivos: a soma bate
    partes = I.ratear(D("-10.00"), [D("50"), D("50")], "valor")
    assert sum(partes, D("0")) == D("-10.00")
