"""QA — faturamento fiscal (mooduo_fiscal_br/faturamento.py) e porta de emissão (servico.py).

Funções de cálculo/validação puras (sem banco) e fluxos com banco real em transação desfeita (``make_env("A")``). SEFAZ/ADN
sempre simulados. Reaproveita o preparo de dados de ``tests/test_fiscal_faturamento.py``. Casos listados em
docs/qa/fiscal_br.md.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal as D

import httpx
import pytest

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroFiscal
from mooduo.orm import Filter

from .test_fiscal_faturamento import CFG_NFSE, _fatura, _fatura_com_servico, preparar

EMISSAO = dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc)


# =========================================================================== funções puras
@pytest.mark.parametrize("entrada, esperado", [(None, D(0)), ("", D(0)), (D("1.5"), D("1.5")), ("17,5", D("17.5")), ("17.5%", D("17.5")),
                                               (" 12 ", D(12)), (3, D(3)), ("0", D(0)), ("-5,5", D("-5.5"))])
def test_d_aceita_texto_do_cadastro_com_virgula_e_percentual(entrada, esperado):
    assert FT._d(entrada) == esperado


def test_d_usa_o_padrao_informado_para_vazio():
    assert FT._d(None, None) is None and FT._d("", D("9")) == D("9")


@pytest.mark.parametrize("ruim", ["abc", "1,2,3", "R$ 5"])
def test_d_com_texto_invalido_levanta_dado_fiscal_ausente(ruim):
    with pytest.raises(FT.DadoFiscalAusente, match="valor numérico inválido"):
        FT._d(ruim)


@pytest.mark.parametrize("entrada, esperado", [("12.345.678/0001-95", "12345678000195"), (None, ""), ("abc", ""), (123, "123")])
def test_digitos(entrada, esperado):
    assert FT._digitos(entrada) == esperado


@pytest.mark.parametrize("valor, esperado", [(None, None), ("", None), (0, None), ("0", None), ("0,00", None), ("12,5", D("12.5")), (D("60"), D("60"))])
def test_opc_percentual_vazio_ou_zero_significa_sem_reducao(valor, esperado):
    assert FT._opc(valor) == esperado


@pytest.mark.parametrize("item, pedido, esperado", [(0, 0, D("0.0000")), (10, 0, D("10.0000")), (0, 10, D("10.0000")), (10, 10, D("19.0000")),
                                                    (None, None, D("0.0000")), ("5,5", "4,5", D("9.7525")), (100, 50, D("100.0000"))])
def test_desconto_efetivo_compoe_item_e_pedido(item, pedido, esperado):
    assert FT._desconto_efetivo(item, pedido) == esperado


@pytest.mark.parametrize("crt, dia, esperado", [(3, dt.date(2026, 8, 3), True), (3, dt.date(2026, 8, 2), False), (1, dt.date(2026, 11, 19), False),
                                                (2, dt.date(2026, 11, 19), False), ("3", dt.date(2027, 1, 1), True)])
def test_ibscbs_obrigatorio_so_para_regime_normal_e_apos_a_vigencia(crt, dia, esperado):
    assert FT.ibscbs_obrigatorio(crt, dia) is esperado


# ---- _icms
def _prod(**kw):
    base = {"nome": "Produto X", "icms_cst_csosn": "00", "icms_aliquota": D("17.5"), "origem_mercadoria": "1"}
    base.update(kw)
    return base


def test_icms_00_calcula_valor_pela_aliquota_do_produto_arredondando_meio_para_cima():
    r = FT._icms(_prod(), D("33.33"), 3, False, None)
    assert r == {"cst": "00", "orig": "1", "base": D("33.33"), "aliquota": D("17.5"), "valor": D("5.83")}


def test_icms_00_interestadual_usa_a_aliquota_do_estado_de_destino():
    assert FT._icms(_prod(), D("100"), 3, True, D("12"))["valor"] == D("12.00")


def test_icms_00_interestadual_sem_aliquota_do_estado_e_barrado():
    with pytest.raises(FT.DadoFiscalAusente, match="interestadual do estado de destino"):
        FT._icms(_prod(), D("100"), 3, True, None)


def test_icms_00_sem_aliquota_no_produto_e_barrado():
    with pytest.raises(FT.DadoFiscalAusente, match="não tem a alíquota do ICMS"):
        FT._icms(_prod(icms_aliquota=None), D("100"), 3, False, None)


@pytest.mark.parametrize("cst", ["40", "41", "50", "60", "102", "500"])
def test_icms_sem_calculo_devolve_so_cst_e_origem(cst):
    assert FT._icms(_prod(icms_cst_csosn=cst), D("100"), 1, False, None) == {"cst": cst, "orig": "1"}


def test_icms_sem_cst_e_com_cst_nao_suportado():
    with pytest.raises(FT.DadoFiscalAusente, match="CST/CSOSN do ICMS de saída"):
        FT._icms(_prod(icms_cst_csosn=""), D("1"), 3, False, None)
    with pytest.raises(NotImplementedError, match="CST/CSOSN 10"):
        FT._icms(_prod(icms_cst_csosn="10"), D("1"), 3, False, None)


def test_icms_origem_padrao_e_zero():
    assert FT._icms(_prod(origem_mercadoria=None, icms_cst_csosn="40"), D("1"), 3, False, None)["orig"] == "0"


# ---- _pis_cofins
@pytest.mark.parametrize("cst", ["01", "02", "49", "50", "99"])
def test_pis_cofins_tributado_calcula_valor(cst):
    r = FT._pis_cofins({"nome": "P", "pis_cst_saida": cst, "pis_percentual_saida": "1,65"}, D("200"), "pis")
    assert r == {"cst": cst, "base": D("200"), "aliquota": D("1.65"), "valor": D("3.30")}


@pytest.mark.parametrize("cst", ["04", "05", "06", "07", "08", "09"])
def test_pis_cofins_nao_tributado_devolve_so_o_cst(cst):
    assert FT._pis_cofins({"nome": "P", "cofins_cst_saida": cst}, D("200"), "cofins") == {"cst": cst}


@pytest.mark.parametrize("tributo", ["pis", "cofins"])
def test_pis_cofins_cst_03_e_barrado_com_mensagem_clara(tributo):
    """CST 03 (por unidade) precisa do grupo PISQtde/COFINSQtde, que o emissor ainda não monta: a emissão para antes."""
    with pytest.raises(FT.DadoFiscalAusente, match="CST 03"):
        FT._pis_cofins({"nome": "P", f"{tributo}_cst_saida": "03"}, D("200"), tributo)


def test_pis_cofins_sem_cst_e_barrado_com_o_nome_do_tributo():
    with pytest.raises(FT.DadoFiscalAusente, match="CST do COFINS"):
        FT._pis_cofins({"nome": "P"}, D("1"), "cofins")


# ---- aplicar_ajustes
def _nf(n_itens=2):
    end = B.Endereco("RUA", "1", "CENTRO", "1100205", "PORTO VELHO", "RO", "76800000")
    itens = [B.Item(f"P{i}", f"Produto {i}", "84713012", "5102", "UN", D("1"), D("10")) for i in range(n_itens)]
    return B.NotaFiscal(emitente=B.Emitente("12345678000195", "E", end), itens=itens, pagamentos=[B.Pagamento("01", D("20"))], numero=1,
                        informacao_complementar="original")


def test_ajustes_vazios_ou_nulos_nao_mudam_a_nota():
    nf = _nf()
    assert FT.aplicar_ajustes(nf, None) is nf and FT.aplicar_ajustes(nf, {}) is nf and nf.natureza == "VENDA DE MERCADORIA"


def test_ajustes_trocam_natureza_informacao_descricao_e_cfop_so_dos_itens_informados():
    nf = FT.aplicar_ajustes(_nf(3), {"natureza": "  REMESSA  ", "informacao": "  nova info  ",
                                     "itens": [{"descricao": " Novo nome ", "cfop": "5.405"}, {}, {"descricao": "", "cfop": ""}]})
    assert nf.natureza == "REMESSA" and nf.informacao_complementar == "nova info"
    assert nf.itens[0].descricao == "Novo nome" and nf.itens[0].cfop == "5405"
    assert nf.itens[1].descricao == "Produto 1" and nf.itens[2].descricao == "Produto 2" and nf.itens[2].cfop == "5102"


def test_ajustes_cortam_textos_longos():
    nf = FT.aplicar_ajustes(_nf(1), {"natureza": "N" * 100, "informacao": "i" * 3000, "itens": [{"descricao": "d" * 200}]})
    assert len(nf.natureza) == 60 and len(nf.informacao_complementar) == 2000 and len(nf.itens[0].descricao) == 120


def test_ajuste_de_informacao_vazia_apaga_a_informacao_e_ausente_preserva():
    assert FT.aplicar_ajustes(_nf(), {"informacao": ""}).informacao_complementar == ""
    assert FT.aplicar_ajustes(_nf(), {"natureza": "X"}).informacao_complementar == "original"


@pytest.mark.parametrize("cfop", ["510", "51022", "5"])
def test_ajuste_de_cfop_com_tamanho_errado_e_recusado_e_nada_e_alterado(cfop):
    nf = _nf(2)
    with pytest.raises(FT.DadoFiscalAusente, match="CFOP do item 2 precisa ter 4 dígitos"):
        FT.aplicar_ajustes(nf, {"natureza": "MUDOU", "itens": [{"descricao": "novo"}, {"cfop": cfop}]})
    assert nf.itens[0].descricao == "Produto 0"                         # a validação vem antes de aplicar o item


def test_ajustes_ignoram_itens_alem_da_nota():
    nf = FT.aplicar_ajustes(_nf(1), {"itens": [{"descricao": "a"}, {"descricao": "b"}, {"cfop": "99"}]})
    assert nf.itens[0].descricao == "a"


def test_emitir_fatura_com_documento_desconhecido_levanta_erro_fiscal():
    with pytest.raises(ErroFiscal, match="documento fiscal desconhecido"):
        FT.emitir_fatura(None, uuid.uuid4(), documento="boleto")


# =========================================================================== numeração
def test_proximo_numero_comeca_em_1_e_segue_a_serie(make_env):
    with make_env("A") as env:
        assert FT.proximo_numero(env, "nfe", 1) == 1
        env["fiscal.emitido"].create({"documento": "nfe", "chave": "1" * 44, "ambiente": 2, "serie": 1, "numero": 7})
        env["fiscal.emitido"].create({"documento": "nfe", "chave": "2" * 44, "ambiente": 2, "serie": 2, "numero": 3})
        assert FT.proximo_numero(env, "nfe", 1) == 8 and FT.proximo_numero(env, "nfe", 2) == 4 and FT.proximo_numero(env, "nfe", 9) == 1
        assert FT.proximo_numero(env, "nfce", 1) == 1                       # cada documento tem a sua numeração


def test_numeracao_de_uma_empresa_nao_afeta_a_de_outra(make_env):
    with make_env("A", allowed="AB") as env:
        env["fiscal.emitido"].create({"documento": "nfe", "chave": "3" * 44, "ambiente": 2, "serie": 1, "numero": 50})
        assert FT.proximo_numero(env, "nfe", 1) == 51
    with make_env("B") as env_b:
        assert FT.proximo_numero(env_b, "nfe", 1) == 1


def test_serie_padrao_da_nfe_e_1_e_da_nfce_vem_da_configuracao(make_env, monkeypatch):
    with make_env("A") as env:
        assert FT.serie_padrao(env, "nfe") == 1
        monkeypatch.setattr("mooduo.addons.mooduo_settings.models.get_values", lambda e, chaves: {"fiscal.serie_nfce": 4})
        assert FT.serie_padrao(env, "nfce") == 4
        monkeypatch.setattr("mooduo.addons.mooduo_settings.models.get_values", lambda e, chaves: {"fiscal.serie_nfce": None})
        assert FT.serie_padrao(env, "nfce") == 1


def test_numero_da_origem_reaproveita_o_numero_reservado_pela_rejeicao(make_env):
    with make_env("A") as env:
        origem = ("fin.movimento", str(uuid.uuid4()))
        assert FT.numero_da_origem(env, origem, "nfe", 1) == (1, 1)
        env["fiscal.emitido"].create({"documento": "nfe", "chave": "4" * 44, "ambiente": 2, "serie": 3, "numero": 12,
                                      "situacao": "rejeitada", "origem_modelo": origem[0], "origem_id": origem[1]})
        assert FT.numero_da_origem(env, origem, "nfe", 1) == (12, 3)           # número e série da tentativa rejeitada
        assert FT.numero_da_origem(env, origem, "nfce", 1)[0] == 1             # outro documento: outra numeração


def test_numero_da_origem_recusa_quando_ja_ha_autorizada(make_env):
    with make_env("A") as env:
        origem = ("fin.movimento", str(uuid.uuid4()))
        env["fiscal.emitido"].create({"documento": "nfe", "chave": "5" * 44, "ambiente": 2, "serie": 1, "numero": 9,
                                      "situacao": "autorizada", "origem_modelo": origem[0], "origem_id": origem[1]})
        with pytest.raises(ErroFiscal, match="Já existe a NF-e 1/9 autorizada"):
            FT.numero_da_origem(env, origem, "nfe", 1)


# =========================================================================== destinatário e cidade do cliente
def _cliente(env, **kw):
    base = {"nome": "Cliente QA", "cpf_cnpj": "98765432000198", "tipo_pessoa": "juridica", "inscricao_estadual": "123456", "estado": "RO",
            "municipio_ibge": "1100205", "logradouro": "RUA B", "numero": "5", "bairro": "CENTRO", "cidade": "Porto Velho", "cep": "76800000"}
    base.update(kw)
    return env["core.parceiro"].create(base)


def _reg(env, parceiro):
    return dict(env["core.parceiro"].browse([parceiro.id])._records[0])


def test_destinatario_nfe_sem_parceiro_e_sem_destinatario(make_env):
    with make_env("A") as env:
        assert FT._destinatario(env, {}, "RO") == (None, "RO", "")


def test_destinatario_nfce_so_leva_cpf_ou_cnpj_valido(make_env):
    with make_env("A") as env:
        d, uf, mun = FT._destinatario(env, _reg(env, _cliente(env, cpf_cnpj="12345678909", tipo_pessoa="fisica")), "RO", 65)
        assert d.documento == "12345678909" and d.endereco is None and d.ind_ie == 9 and (uf, mun) == ("RO", "")
        assert FT._destinatario(env, _reg(env, _cliente(env, cpf_cnpj=None, tipo_pessoa="fisica", nome="Sem doc")), "RO", 65)[0] is None
        assert FT._destinatario(env, {}, "RO", 65) == (None, "RO", "")


@pytest.mark.parametrize("ie, ind, ie_num", [("123.456-7", 1, "1234567"), ("ISENTO", 2, ""), ("isento", 2, ""), ("", 9, "")])
def test_indicador_de_ie_do_destinatario_pessoa_juridica(make_env, ie, ind, ie_num):
    with make_env("A") as env:
        d, _uf, _mun = FT._destinatario(env, _reg(env, _cliente(env, inscricao_estadual=ie)), "RO")
        assert (d.ind_ie, d.ie) == (ind, ie_num)


def test_pessoa_fisica_e_sempre_nao_contribuinte(make_env):
    with make_env("A") as env:
        d, _u, _m = FT._destinatario(env, _reg(env, _cliente(env, cpf_cnpj="12345678909", tipo_pessoa="fisica", inscricao_estadual="999")), "RO")
        assert d.ind_ie == 9 and d.ie == ""


@pytest.mark.parametrize("campo, valor, falta", [("logradouro", None, "Endereço"), ("bairro", None, "Bairro"), ("cep", None, "CEP"),
                                                 ("estado", None, "Estado")])
def test_cadastro_do_cliente_incompleto_e_explicado(make_env, campo, valor, falta):
    with make_env("A") as env:
        with pytest.raises(FT.DadoFiscalAusente, match=falta):
            FT._destinatario(env, _reg(env, _cliente(env, **{campo: valor})), "RO")


@pytest.mark.parametrize("doc", ["123", "1234567890123", None])
def test_cliente_sem_cpf_cnpj_valido_e_barrado_na_nfe(make_env, doc):
    with make_env("A") as env:
        # documento de tamanho errado já é recusado no cadastro (ValueError); sem documento, a NF-e barra
        with pytest.raises((FT.DadoFiscalAusente, ValueError), match="CPF"):
            FT._destinatario(env, _reg(env, _cliente(env, cpf_cnpj=doc)), "RO")


def test_ibge_do_cliente_prioriza_campo_depois_relacao_depois_nome_unico(make_env):
    with make_env("A") as env:
        assert FT._ibge_do_cliente(env, {"municipio_ibge": "1100205"}, "RO") == "1100205"
        cid = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "1200401"), limit=1)
        assert FT._ibge_do_cliente(env, {"municipio_ibge": "12", "cidade_id": cid.id}, "AC") == "1200401"
        assert FT._ibge_do_cliente(env, {"cidade": "Rio Branco"}, "AC") == "1200401"
        assert FT._ibge_do_cliente(env, {"cidade": "rio branco"}, "AC") == "1200401"            # sem diferenciar caixa
        assert FT._ibge_do_cliente(env, {"cidade": "Cidade Que Nao Existe"}, "AC") == ""
        assert FT._ibge_do_cliente(env, {"cidade": "Rio Branco"}, "") == ""                     # sem UF não chuta
        assert FT._ibge_do_cliente(env, {"cidade": "Rio Branco"}, "XX") == ""
        assert FT._ibge_do_cliente(env, {}, "RO") == ""


# =========================================================================== montagem da nota (erros e cálculos)
def test_venda_inexistente_e_fatura_que_nao_e_de_venda(make_env):
    with make_env("A") as env:
        with pytest.raises(FT.DadoFiscalAusente, match="Pedido de venda não encontrado"):
            FT.montar_nota_da_venda(env, uuid.uuid4())
        with pytest.raises(FT.DadoFiscalAusente, match="fatura de cliente"):
            FT.montar_nota_da_fatura(env, uuid.uuid4())
        with pytest.raises(FT.DadoFiscalAusente, match="fatura de cliente"):
            FT.montar_dps_da_fatura(env, uuid.uuid4())


def test_fatura_so_com_servico_nao_gera_nfe(make_env, monkeypatch):
    monkeypatch.setattr(FT, "get_values", lambda env, chaves: dict(CFG_NFSE))
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        env.conn.execute("UPDATE venda_item SET descricao='x' WHERE pedido_id=%s AND descricao='Notebook'", (ped.id,))
        env.conn.execute("DELETE FROM fin_movimento_linha WHERE movimento_id=%s AND nome='Notebook'", (fat.id,))
        with pytest.raises(FT.DadoFiscalAusente, match="só serviço"):
            FT.montar_nota_da_fatura(env, fat.id)


def test_desconto_do_item_e_do_pedido_viram_desconto_da_nota_e_total_confere(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env.conn.execute("UPDATE venda_item SET desconto=10 WHERE pedido_id=%s", (ped.id,))
        env.conn.execute("UPDATE venda_pedido SET desconto_percentual=10 WHERE id=%s", (ped.id,))
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO, numero=1)
        it = nf.itens[0]
        assert it.valor_produto == D("100.00") and it.desconto == D("19.00")        # 100 * (1 - 0,9 * 0,9)
        assert nf.pagamentos[0].valor == D("81.00") and it.icms["base"] == D("81.00")
        assert it.icms["valor"] == D("14.18") and it.pis["valor"] == D("1.34") and it.cofins["valor"] == D("6.16")


def test_quantidade_e_preco_com_casas_decimais_arredondam_o_bruto_para_centavos(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env.conn.execute("UPDATE venda_item SET quantidade=3, preco_unitario=0.335 WHERE pedido_id=%s", (ped.id,))
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO, numero=1)
        assert nf.itens[0].valor_produto == D("1.01") and nf.pagamentos[0].valor == D("1.01")


def test_item_com_valor_zero_gera_nota_com_total_zero(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env.conn.execute("UPDATE venda_item SET preco_unitario=0 WHERE pedido_id=%s", (ped.id,))
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO, numero=1)
        assert nf.pagamentos[0].valor == D("0") and nf.itens[0].icms["valor"] == D("0.00")


def test_pedido_sem_itens_e_barrado(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env.conn.execute("DELETE FROM venda_item WHERE pedido_id=%s", (ped.id,))
        with pytest.raises(FT.DadoFiscalAusente, match="Não há itens de produto"):
            FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO)


def test_cliente_de_outro_estado_usa_cfop_6_e_aliquota_interestadual(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env.conn.execute("UPDATE clientes_estado SET ibs_aliquota=0.1, aliquota_interestadual=12 WHERE codigo='AC'")
        env.conn.execute("UPDATE clientes_cidade SET ibs_aliquota=0 WHERE codigo_ibge='1200401'")
        env.conn.execute("UPDATE core_parceiro SET estado='AC', municipio_ibge='1200401', cidade='Rio Branco' WHERE id=%s", (ped.parceiro_id,))
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO, numero=1)
        assert nf.id_dest == 2 and nf.itens[0].cfop == "6102" and nf.itens[0].icms["aliquota"] == D("12")
        assert nf.itens[0].icms["valor"] == D("12.00") and nf.cod_municipio_ibs == "1200401"


def test_venda_interestadual_a_nao_contribuinte_ainda_nao_e_suportada(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env.conn.execute("UPDATE clientes_estado SET ibs_aliquota=0.1, aliquota_interestadual=12 WHERE codigo='AC'")
        env.conn.execute("UPDATE clientes_cidade SET ibs_aliquota=0 WHERE codigo_ibge='1200401'")
        env.conn.execute("UPDATE core_parceiro SET estado='AC', municipio_ibge='1200401', cidade='Rio Branco', cpf_cnpj='12345678909', "
                         "tipo_pessoa='fisica', inscricao_estadual=NULL WHERE id=%s", (ped.parceiro_id,))
        with pytest.raises(NotImplementedError, match="DIFAL"):
            FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO)


def test_aliquota_ibs_do_estado_e_do_municipio_sao_exigidas(make_env):
    with make_env("A") as env:
        env.conn.execute("UPDATE clientes_estado SET ibs_aliquota=NULL WHERE codigo='RO'")
        with pytest.raises(FT.DadoFiscalAusente, match="estado RO não tem a alíquota do IBS estadual"):
            FT.aliquotas_ibs(env, "RO", "1100205")
        env.conn.execute("UPDATE clientes_estado SET ibs_aliquota=0.1 WHERE codigo='RO'")
        env.conn.execute("UPDATE clientes_cidade SET ibs_aliquota=NULL WHERE codigo_ibge='1100205'")
        with pytest.raises(FT.DadoFiscalAusente, match="município 1100205 não tem a alíquota do IBS municipal"):
            FT.aliquotas_ibs(env, "RO", "1100205")
        env.conn.execute("UPDATE clientes_cidade SET ibs_aliquota=0.05 WHERE codigo_ibge='1100205'")
        assert FT.aliquotas_ibs(env, "RO", "1100205") == (D("0.1"), D("0.05"))
        with pytest.raises(FT.DadoFiscalAusente):
            FT.aliquotas_ibs(env, "ZZ", "1100205")


def test_ibs_cbs_do_produto_herda_do_ncm_e_a_reducao_do_produto_prevalece(make_env):
    with make_env("A") as env:
        ncm = env["fiscal.ncm"].create({"codigo": "99999999", "descricao": "NCM de teste", "ibs_cbs_cst": "200", "ibs_cbs_classe_tributaria": "200003",
                                        "cbs_percentual": D("0.9"), "ibs_reducao_percentual": D("60"), "cbs_reducao_percentual": D("30")})
        r = FT._ibs_cbs_do_produto(env, {"ncm_id": ncm.id})
        assert (r["cst"], r["classe"], r["cbs"]) == ("200", "200003", D("0.9"))
        assert r["red_uf"] == D("60") and r["red_mun"] == D("60") and r["red_cbs"] == D("30")
        r2 = FT._ibs_cbs_do_produto(env, {"ncm_id": ncm.id, "ibs_cbs_cst": "000", "ibs_uf_reducao_percentual": D("10"), "cbs_percentual": D("1")})
        assert r2["cst"] == "000" and r2["red_uf"] == D("10") and r2["red_mun"] == D("60") and r2["cbs"] == D("1")
        vazio = FT._ibs_cbs_do_produto(env, {})
        assert vazio["cst"] is None and vazio["cbs"] is None and vazio["red_cbs"] is None


def test_pendencias_listam_todos_os_produtos_sem_repetir_e_avisam_item_sem_produto(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env["core.produto"].browse([prod.id]).write({"icms_aliquota": None, "cofins_cst_saida": None})
        linhas = [{"produto_id": prod.id, "descricao": "A"}, {"produto_id": prod.id, "descricao": "B"}, {"produto_id": None, "descricao": "Avulso"}]
        out = FT._pendencias(env, linhas, False)
        assert len(out) == 2 and "Notebook: alíquota do ICMS, CST da COFINS" in out[0] and out[1] == "Avulso: sem produto cadastrado"


def test_pendencias_do_ibscbs_so_valem_quando_obrigatorias(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env, cbs=False)
        assert FT._pendencias(env, [{"produto_id": prod.id}], False) == []
        assert "IBS/CBS" in FT._pendencias(env, [{"produto_id": prod.id}], True)[0]


def test_antes_da_vigencia_item_sem_ibscbs_nao_bloqueia_a_nota(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env, cbs=False)
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=dt.datetime(2026, 1, 15, 10, tzinfo=dt.timezone.utc), numero=1)
        assert nf.itens[0].ibscbs is None


def test_forma_de_pagamento_sem_tipo_vira_outros_com_descricao(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO, numero=1)
        assert nf.pagamentos[0].forma == "99" and nf.pagamentos[0].descricao == "OUTROS"


def test_observacao_do_pedido_vira_informacao_complementar_cortada_em_2000(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env.conn.execute("UPDATE venda_pedido SET observacao=%s WHERE id=%s", ("o" * 2500, ped.id))
        assert len(FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO, numero=1).informacao_complementar) == 2000


def test_nfce_nao_exige_endereco_do_consumidor_e_marca_consumidor_final(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO, numero=1, modelo=65)
        assert nf.modelo == 65 and nf.natureza == "VENDA AO CONSUMIDOR" and nf.ind_final == 1 and nf.destinatario.endereco is None


def test_nota_sem_numero_informado_usa_o_proximo_da_serie(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env["fiscal.emitido"].create({"documento": "nfe", "chave": "6" * 44, "ambiente": 2, "serie": 1, "numero": 41})
        assert FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO).numero == 42


# =========================================================================== DPS (NFS-e) – regras
def test_dps_exige_endereco_da_empresa_e_trata_regime_simples(make_env, monkeypatch):
    monkeypatch.setattr(FT, "get_values", lambda env, chaves: dict(CFG_NFSE))
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        env.conn.execute("UPDATE core_company SET cep=NULL WHERE id=%s", (env.company_id,))
        with pytest.raises(FT.DadoFiscalAusente, match="cadastro da empresa está incompleto para a NFS-e"):
            FT.montar_dps_da_fatura(env, fat.id)
        env.conn.execute("UPDATE core_company SET cep='76800000', regime_tributario='simples' WHERE id=%s", (env.company_id,))
        dps = FT.montar_dps_da_fatura(env, fat.id, emissao=EMISSAO)
        assert dps.op_simp_nac == 3 and dps.reg_ap_trib_sn == 1


def test_dps_numero_serie_e_aliquota_vem_da_configuracao_ou_do_argumento(make_env, monkeypatch):
    monkeypatch.setattr(FT, "get_values", lambda env, chaves: {**CFG_NFSE, "fiscal.nfse_serie": 7, "fiscal.nfse_aliquota_iss": "2,5"})
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        dps = FT.montar_dps_da_fatura(env, fat.id, emissao=EMISSAO)
        assert dps.serie == 7 and dps.aliquota_issqn == D("2.5") and dps.numero == 1
        assert FT.montar_dps_da_fatura(env, fat.id, serie=3, emissao=EMISSAO).serie == 3


def test_dps_tomador_sem_endereco_completo_leva_so_documento_e_nome(make_env, monkeypatch):
    monkeypatch.setattr(FT, "get_values", lambda env, chaves: dict(CFG_NFSE))
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        env.conn.execute("UPDATE core_parceiro SET logradouro=NULL WHERE id=%s", (ped.parceiro_id,))
        dps = FT.montar_dps_da_fatura(env, fat.id, emissao=EMISSAO)
        assert dps.tomador.documento == "98765432000198" and dps.tomador.logradouro == "" and dps.tomador.cod_municipio == ""


def test_dps_tomador_sem_documento_vai_sem_tomador(make_env, monkeypatch):
    monkeypatch.setattr(FT, "get_values", lambda env, chaves: dict(CFG_NFSE))
    with make_env("A") as env:
        ped, fat = _fatura_com_servico(env)
        env.conn.execute("UPDATE core_parceiro SET cpf_cnpj=NULL, tipo_pessoa='fisica' WHERE id=%s", (ped.parceiro_id,))
        assert FT.montar_dps_da_fatura(env, fat.id, emissao=EMISSAO).tomador is None


# =========================================================================== emissão por fatura: travas
def test_emitir_fatura_de_documento_nao_habilitado_nao_monta_nada(make_env):
    with make_env("A") as env:
        ped, fat = _fatura(env)
        for doc, campo in (("nfe", "NF-e"), ("nfce", "NFC-e"), ("nfse_nacional", "NFS-e")):
            with pytest.raises(FS.EmissaoNaoHabilitada, match=campo):
                FT.emitir_fatura(env, fat.id, documento=doc)
        assert env["fiscal.emitido"].search_count(Filter.eq("origem_id", str(fat.id))) == 0


# =========================================================================== servico.py
def test_habilitado_com_documento_desconhecido_levanta_erro_fiscal(make_env):
    with make_env("A") as env:
        with pytest.raises(ErroFiscal, match="documento fiscal desconhecido"):
            FS.habilitado(env, "boleto")
        with pytest.raises(ErroFiscal):
            FS.exigir_habilitado(env, "boleto")


@pytest.mark.parametrize("doc, campo", [("nfe", "fiscal_emite_nfe"), ("nfce", "fiscal_emite_nfce"), ("cte", "fiscal_emite_cte"),
                                        ("mdfe", "fiscal_emite_mdfe"), ("nfse_nacional", "fiscal_emite_nfse")])
def test_habilitacao_e_independente_por_documento(make_env, doc, campo):
    with make_env("A") as env:
        assert FS.habilitado(env, doc) is False
        env.conn.execute(f"UPDATE core_company SET {campo}=true WHERE id=%s", (env.company_id,))
        assert FS.habilitado(env, doc) is True
        outros = [d for d in ("nfe", "nfce", "cte", "mdfe", "nfse_nacional") if d != doc]
        assert not any(FS.habilitado(env, o) for o in outros)


def test_habilitacao_de_uma_empresa_nao_vale_para_a_outra(make_env):
    with make_env("A", allowed="AB", rollback=True) as env:
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfe=true WHERE id=%s", (env.company_id,))
        assert FS.habilitado(env, "nfe") is True
        env.conn.execute("SELECT 1")
    with make_env("B") as env_b:
        assert FS.habilitado(env_b, "nfe") is False


def test_mensagem_de_nao_habilitada_cita_a_empresa_e_o_documento(make_env):
    with make_env("A") as env:
        with pytest.raises(FS.EmissaoNaoHabilitada) as e:
            FS.exigir_habilitado(env, "mdfe")
        assert env.company.razao_social in str(e.value) and "MDF-e" in str(e.value) and e.value.codigo == "nao_habilitada"


def test_ambiente_configurado_padrao_e_homologacao_e_producao_so_com_o_valor_certo(make_env, monkeypatch):
    with make_env("A") as env:
        assert FS.ambiente_configurado(env) == 2
        monkeypatch.setattr(FS, "get_values", lambda e, chaves: {"fiscal.ambiente": "producao"})
        assert FS.ambiente_configurado(env) == 1
        for outro in ("homologacao", "", None, "PRODUCAO", "prod"):
            monkeypatch.setattr(FS, "get_values", lambda e, chaves, _v=outro: {"fiscal.ambiente": _v})
            assert FS.ambiente_configurado(env) == 2, outro


# o banco só guarda dígitos ou ISENTO (core_company_inscricao_estadual_check); a máscara sai no cadastro
@pytest.mark.parametrize("ie, esperado", [("ISENTO", ""), ("1234567", "1234567"), (None, "")])
def test_emitente_trata_inscricao_estadual(make_env, ie, esperado):
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET inscricao_estadual=%s WHERE id=%s", (ie, env.company_id))
        assert FS.emitente_da_empresa(env).ie == esperado


def test_emitente_limpa_cep_e_usa_snnumero_quando_sem_numero(make_env):
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET cep='76800000', numero=NULL WHERE id=%s", (env.company_id,))
        e = FS.emitente_da_empresa(env)
        assert e.endereco.cep == "76800000" and e.endereco.numero == "S/N" and e.crt in (1, 3)


def test_prestador_da_nfse_leva_so_digitos_nos_documentos(make_env):
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET cnpj='12345678000195', cep='76800000', telefone='(69) 9999-9999' WHERE id=%s", (env.company_id,))
        p = FS.prestador_da_empresa(env)
        assert p.documento == "12345678000195" and p.cep == "76800000" and p.fone == "6999999999"


def test_credenciais_da_nfce_exigem_o_csc(make_env, monkeypatch):
    with make_env("A") as env:
        monkeypatch.setattr(FS, "get_values", lambda e, chaves: {"fiscal.nfce_csc": "  ", "fiscal.nfce_id_csc": None})
        with pytest.raises(ErroConfiguracao, match="CSC"):
            FS.credenciais_nfce(env, "RO", 2)


def test_credenciais_da_nfce_trazem_token_padrao_1_e_urls_da_uf(make_env, monkeypatch):
    with make_env("A") as env:
        monkeypatch.setattr(FS, "get_values", lambda e, chaves: {"fiscal.nfce_csc": " ABC ", "fiscal.nfce_id_csc": None})
        csc, token, qr, consulta = FS.credenciais_nfce(env, "RO", 2)
        assert csc == "ABC" and token == "1" and qr.startswith("http") and "sefin.ro.gov.br" in consulta
        monkeypatch.setattr(FS, "get_values", lambda e, chaves: {"fiscal.nfce_csc": "X", "fiscal.nfce_id_csc": "000002"})
        assert FS.credenciais_nfce(env, "RO", 2)[1] == "2"
        with pytest.raises(ErroConfiguracao):
            FS.credenciais_nfce(env, "RO", 1)                              # produção sem URL conferida: bloqueada


def _ctx_falso(monkeypatch, assinador=None):
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, httpx.Client(), 2, None))


def test_emitir_nfe_com_emitente_diferente_da_empresa_ativa_e_recusado(make_env, monkeypatch):
    _ctx_falso(monkeypatch)
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfe=true WHERE id=%s", (env.company_id,))
        nf = _nf()
        nf.emitente.cnpj = "99999999000191"
        with pytest.raises(ErroFiscal, match="não é a empresa ativa"):
            FS.emitir_nfe(env, nf)


def test_emitir_nfse_com_prestador_diferente_da_empresa_ativa_e_recusado(make_env, monkeypatch):
    from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import builder as N

    _ctx_falso(monkeypatch)
    with make_env("A") as env:
        dps = N.DPS(prestador=N.Pessoa("99999999000191", "Outro"), servico=N.Servico("010101", "x", D("1"), "1100205"), numero=1)
        with pytest.raises(ErroFiscal, match="prestador da DPS não é a empresa ativa"):
            FS.emitir_nfse(env, dps)


def test_emitir_nfe_forca_o_ambiente_da_configuracao_e_nao_o_da_nota(make_env, monkeypatch):
    capturado = {}

    def falso(nf, assinador, soap, repo, **kw):
        capturado["ambiente"] = nf.ambiente
        return "ok"

    monkeypatch.setattr(FS.nfe_transmitter, "emitir", falso)
    _ctx_falso(monkeypatch)
    with make_env("A") as env:
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfe=true WHERE id=%s", (env.company_id,))
        nf = _nf()
        nf.emitente.cnpj = "".join(c for c in env.company.cnpj if c.isalnum())
        nf.ambiente = 1                                                    # quem monta tentou produção
        assert FS.emitir_nfe(env, nf) == "ok" and capturado["ambiente"] == 2
