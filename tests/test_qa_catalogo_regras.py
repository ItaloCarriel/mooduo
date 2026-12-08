"""QA — catálogo: regras de negócio dos cadastros fiscais, grupos, tipos de produto e do produto.

Cobre os formatadores (NCM/CEST), a alíquota de ICMS, as validações de NCM/CEST/tributação/vínculo/tipo de produto,
o ajuste ao regime da empresa, a herança de tributação NCM/CEST → produto, o cálculo custo × preço × margem, a promoção
e a leitura do PDV. Os casos estão em docs/qa/catalogo.md.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import psycopg
import pytest

import mooduo.addons.mooduo_core.models  # noqa: F401  (registra core.produto antes do catálogo estendê-lo)
from mooduo.addons.mooduo_catalogo import models as M
from mooduo.addons.mooduo_catalogo.campos import calc_custo
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.orm import Filter


def _produto(env, sku="QA-P1", **kw):
    return env["core.produto"].create({"sku": sku, "nome": f"Produto {sku}", **kw})


# ------------------------------------------------------------------ formatadores
@pytest.mark.parametrize("entrada, esperado", [
    ("09012100", "0901.21.00"), ("0901", "0901"), ("", ""), (None, ""), ("090121001", "090121001"),
])
def test_deve_formatar_ncm_com_pontos_somente_quando_tem_8_digitos(entrada, esperado):
    assert M.fmt_ncm(entrada) == esperado


@pytest.mark.parametrize("entrada, esperado", [
    ("0302100", "03.021.00"), ("03021", "03021"), ("", ""), (None, ""),
])
def test_deve_formatar_cest_com_pontos_somente_quando_tem_7_digitos(entrada, esperado):
    assert M.fmt_cest(entrada) == esperado


# ------------------------------------------------------------------ alíquota de ICMS
@pytest.mark.parametrize("entrada, esperado", [
    ("19", "19"), (19, "19"), ("19,5", "19,5"), ("19.50", "19,5"), ("20%", "20"), (" 7 ", "7"),
    ("ff", "FF"), ("II", "II"), ("nn", "NN"), ("0", "0"), ("100", "100"),
    ("", None), ("   ", None), (None, None),
])
def test_deve_normalizar_aliquota_de_icms_para_texto_com_virgula_ou_sigla(entrada, esperado):
    # Arrange
    vals = {"icms_aliquota": entrada}
    # Act
    M.limpar_aliquota_icms(vals)
    # Assert
    assert vals["icms_aliquota"] == esperado


@pytest.mark.parametrize("entrada, mensagem", [("abc", "informe um percentual"), ("100,01", "vai de 0 a 100"),
                                                ("-1", "vai de 0 a 100"), ("1,2,3", "informe um percentual")])
def test_deve_recusar_aliquota_de_icms_invalida_ou_fora_de_0_a_100(entrada, mensagem):
    with pytest.raises(ValueError, match=mensagem):
        M.limpar_aliquota_icms({"icms_aliquota": entrada})


def test_nao_deve_mexer_no_vals_quando_aliquota_nao_foi_informada():
    vals = {"nome": "x"}
    M.limpar_aliquota_icms(vals)
    assert vals == {"nome": "x"}


# ------------------------------------------------------------------ custo
def test_deve_calcular_custo_de_varejo_com_percentuais_e_icms_st():
    # Arrange: 100 × (1 + (10 + 5 + 12 − 12)/100) + 3
    row = {"valor_compra": "100", "ipi_compra_percentual": "10", "frete_percentual": "5", "icms_venda_percentual": "12",
           "icms_compra_percentual": "12", "icms_st_compra_valor": "3"}
    # Act / Assert
    assert calc_custo(row, "varejo") == D("118.00")


def test_deve_usar_comissao_de_atacado_so_no_custo_de_atacado():
    row = {"valor_compra": "200", "comissao_varejo_percentual": "5", "comissao_atacado_percentual": "10"}
    assert calc_custo(row, "varejo") == D("210.00")
    assert calc_custo(row, "atacado") == D("220.00")


@pytest.mark.parametrize("row", [{}, {"valor_compra": None}, {"valor_compra": ""}, {"valor_compra": "0"}])
def test_deve_devolver_custo_zero_quando_nao_ha_valor_de_compra(row):
    assert calc_custo(row) == D("0.00")


def test_deve_tratar_percentual_ilegivel_como_zero_no_custo():
    assert calc_custo({"valor_compra": "100", "frete_percentual": "lixo"}) == D("100.00")


# ------------------------------------------------------------------ ajuste ao regime
def test_cst_06_continua_06_e_mantem_aliquotas_no_regime_normal():
    # CST 06 é alíquota zero; 05 é substituição tributária. A conversão antiga (06 → 05) foi retirada.
    out = M.ajustar_ao_regime({"pis_cst_saida": "06", "cofins_cst_saida": "01", "cofins_percentual_saida": D("3")}, "normal")
    assert out["pis_cst_saida"] == "06" and out["cofins_cst_saida"] == "01" and out["cofins_percentual_saida"] == D("3")


def test_cst_01_sem_aliquota_fica_01_como_pendencia_do_cadastro():
    out = M.ajustar_ao_regime({"pis_cst_saida": "01", "pis_percentual_saida": D("0")}, "normal")
    assert out["pis_cst_saida"] == "01"


def test_deve_zerar_pis_cofins_no_simples_e_entrada_sem_credito():
    # Arrange
    vals = {"pis_cst_saida": "01", "pis_percentual_saida": D("1.65"), "cofins_cst_saida": "01",
            "cofins_percentual_saida": D("7.6"), "pis_cst_entrada": "50", "pis_percentual_entrada": D("1.65"),
            "cofins_cst_entrada": "98"}
    # Act
    out = M.ajustar_ao_regime(vals, "simples")
    # Assert
    assert (out["pis_cst_saida"], out["pis_percentual_saida"]) == ("99", D("0"))
    assert (out["cofins_cst_saida"], out["cofins_percentual_saida"]) == ("99", D("0"))
    assert out["pis_cst_entrada"] == "70" and out["pis_percentual_entrada"] == D("0")
    assert out["cofins_cst_entrada"] == "98"             # CST que não gera crédito fica como estava
    assert vals["pis_cst_saida"] == "01"                  # não altera o dicionário recebido


# ------------------------------------------------------------------ promoção e preço atual
HOJE = dt.date(2026, 11, 20)


@pytest.mark.parametrize("row, esperado", [
    ({}, False),
    ({"em_promocao": True}, False),                                         # sem preço promocional
    ({"em_promocao": False, "preco_promocao": D("5")}, False),
    ({"em_promocao": True, "preco_promocao": D("5")}, True),                # sem datas
    ({"em_promocao": True, "preco_promocao": D("5"), "promocao_inicio": dt.date(2026, 11, 21)}, False),
    ({"em_promocao": True, "preco_promocao": D("5"), "promocao_fim": dt.date(2026, 11, 19)}, False),
    ({"em_promocao": True, "preco_promocao": D("5"), "promocao_inicio": HOJE, "promocao_fim": HOJE}, True),
])
def test_deve_decidir_se_a_promocao_esta_valendo_pela_data(row, esperado):
    assert M.promocao_vigente(row, HOJE) is esperado


def test_deve_usar_preco_promocional_quando_vigente_e_preco_base_quando_nao():
    base = {"preco_base": D("10"), "preco_promocao": D("7"), "em_promocao": True}
    assert M.preco_venda_atual(base, HOJE) == D("7")
    assert M.preco_venda_atual({**base, "em_promocao": False}, HOJE) == D("10")
    assert M.preco_venda_atual({}, HOJE) == D("0")


# ------------------------------------------------------------------ NCM / CEST
def test_deve_aceitar_ncm_com_pontos_e_gravar_so_os_digitos(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "9999.99.01", "descricao": "NCM de teste"})
        assert n.codigo == "99999901"
        assert n.display_name == "9999.99.01 — NCM de teste"


@pytest.mark.parametrize("codigo", ["1234567", "123456789", "abcdefgh", ""])
def test_deve_recusar_ncm_que_nao_tem_8_numeros(make_env, codigo):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="O NCM precisa ter 8 números"):
            env["fiscal.ncm"].create({"codigo": codigo, "descricao": "x"})


def test_deve_recusar_ncm_duplicado_na_mesma_empresa(make_env):
    with make_env("A") as env:
        env["fiscal.ncm"].create({"codigo": "99999902", "descricao": "primeiro"})
        with pytest.raises(psycopg.errors.UniqueViolation):
            env["fiscal.ncm"].create({"codigo": "99999902", "descricao": "segundo"})


def test_deve_recusar_ncm_sem_descricao(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError):
            env["fiscal.ncm"].create({"codigo": "99999903"})


@pytest.mark.parametrize("classe, esperado", [("010.001", "010001"), ("010001", "010001")])
def test_deve_guardar_classificacao_tributaria_so_com_digitos(make_env, classe, esperado):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999904", "descricao": "x", "ibs_cbs_classe_tributaria": classe})
        assert n.ibs_cbs_classe_tributaria == esperado


@pytest.mark.parametrize("classe", ["12345", "1234567", "abc"])
def test_deve_recusar_classificacao_tributaria_que_nao_tem_6_numeros(make_env, classe):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="cClassTrib"):
            env["fiscal.ncm"].create({"codigo": "99999905", "descricao": "x", "ibs_cbs_classe_tributaria": classe})


def test_deve_guardar_percentual_zero_como_vazio_no_ncm(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999906", "descricao": "x", "cbs_percentual": D("0"),
                                      "ibpt_aliquota_nacional": "0,00",
                                      "pis_percentual_saida": D("1.65")})
        assert n.cbs_percentual is None and n.ibpt_aliquota_nacional is None
        assert n.pis_percentual_saida == D("1.65")


def test_deve_espelhar_cst_de_pis_em_cofins_e_sugerir_cst_de_entrada(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999907", "descricao": "x", "pis_cst_saida": "01"})
        assert n.cofins_cst_saida == "01"
        assert n.pis_cst_entrada == n.cofins_cst_entrada == "50"      # saída tributada → entrada com crédito


def test_deve_espelhar_cst_de_cofins_em_pis_e_manter_cst_de_entrada_informado(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999908", "descricao": "x", "cofins_cst_saida": "04",
                                      "pis_cst_entrada": "70", "cofins_cst_entrada": "70"})
        assert n.pis_cst_saida == "04"
        assert n.pis_cst_entrada == "70"


@pytest.mark.parametrize("codigo", ["123456", "12345678", "abcdefg"])
def test_deve_recusar_cest_que_nao_tem_7_numeros(make_env, codigo):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="O CEST precisa ter 7 números"):
            env["fiscal.cest"].create({"codigo": codigo, "descricao": "x"})


def test_deve_incluir_ncm_principal_na_lista_de_ncms_do_cest(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999910", "descricao": "x"})
        c = env["fiscal.cest"].create({"codigo": "9900100", "descricao": "y", "ncm_id": n.id})
        assert list(c.ncm_ids) == [n.id]
        assert c.display_name == "99.001.00 — y"


def test_deve_arquivar_cest_ao_tentar_apagar(make_env):
    with make_env("A") as env:
        c = env["fiscal.cest"].create({"codigo": "9900200", "descricao": "y"})
        c.unlink()
        assert not env["fiscal.cest"].search(Filter.eq("codigo", "9900200"))      # saiu das buscas
        assert env.conn.execute("SELECT deleted_at IS NOT NULL FROM fiscal_cest WHERE id=%s", (c.id,)).fetchone()[0]


# ------------------------------------------------------------------ tributação por estado
def test_deve_normalizar_uf_da_tributacao(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999911", "descricao": "x"})
        t = env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "r-o", "icms_aliquota": "19,5"})
        assert t.uf == "RO" and t.icms_aliquota == "19,5"


def test_deve_recusar_tributacao_sem_uf_de_2_letras(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999912", "descricao": "x"})
        with pytest.raises(ValueError, match="UF com 2 letras"):
            env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "R"})


def test_deve_recusar_tributacao_sem_dono_ou_com_dois_donos(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999913", "descricao": "x"})
        c = env["fiscal.cest"].create({"codigo": "9900300", "descricao": "y"})
        with pytest.raises(ValueError, match="NCM ou do CEST, não dos dois"):
            env["fiscal.tributacao"].create({"uf": "RO"})
        with pytest.raises(ValueError, match="NCM ou do CEST, não dos dois"):
            env["fiscal.tributacao"].create({"uf": "RO", "ncm_id": n.id, "cest_id": c.id})


def test_deve_recusar_segunda_tributacao_do_mesmo_ncm_no_mesmo_estado(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999914", "descricao": "x"})
        env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "RO"})
        with pytest.raises(psycopg.errors.UniqueViolation):
            env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "RO"})


def test_deve_recusar_aliquota_de_icms_invalida_na_tributacao(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999915", "descricao": "x"})
        with pytest.raises(ValueError, match="Alíquota de ICMS"):
            env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "RO", "icms_aliquota": "muito"})


# ------------------------------------------------------------------ contexto e dados fiscais
def test_deve_ler_estado_e_regime_da_empresa_ativa(make_env):
    with make_env("A") as env:
        assert M.contexto_fiscal(env) == ("AM", "simples")
    with make_env("C") as env:
        assert M.contexto_fiscal(env) == ("AM", "normal")


def test_deve_considerar_normal_quando_nao_ha_empresa(make_env):
    with make_env(None) as env:
        assert M.contexto_fiscal(env) == ("", "normal")


def test_deve_devolver_vazio_e_nao_achou_quando_nada_esta_cadastrado(make_env):
    with make_env("C") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999916", "descricao": "x"})
        assert M.dados_fiscais(env, n.id, None) == ({}, False)
        assert M.dados_fiscais(env, None, None) == ({}, False)


def test_deve_juntar_federais_do_ncm_com_icms_do_estado_e_cest_por_cima(make_env):
    with make_env("C") as env:                                # empresa C: AM, regime normal
        # Arrange
        n = env["fiscal.ncm"].create({"codigo": "99999917", "descricao": "x", "pis_percentual_saida": D("1.65"),
                                      "pis_cst_saida": "01"})
        c = env["fiscal.cest"].create({"codigo": "9900400", "descricao": "y", "ncm_id": n.id})
        env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "AM", "icms_aliquota": "20", "cfop_saida": "5102"})
        env["fiscal.tributacao"].create({"cest_id": c.id, "uf": "AM", "icms_aliquota": "FF", "cfop_saida": "5405"})
        env["fiscal.tributacao"].create({"ncm_id": env["fiscal.ncm"].create({"codigo": "99999918", "descricao": "z"}).id,
                                         "uf": "SP", "icms_aliquota": "18"})
        # Act
        so_ncm, achou1 = M.dados_fiscais(env, n.id, None)
        com_cest, achou2 = M.dados_fiscais(env, n.id, c.id)
        # Assert
        assert achou1 and so_ncm["icms_aliquota"] == "20" and so_ncm["pis_percentual_saida"] == D("1.65")
        assert achou2 and com_cest["icms_aliquota"] == "FF" and com_cest["cfop_saida"] == "5405"
        assert "id" not in com_cest and "ncm_id" not in com_cest and "cest_id" not in com_cest


def test_deve_ignorar_tributacao_de_outro_estado(make_env):
    with make_env("C") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999919", "descricao": "x"})
        env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "SP", "icms_aliquota": "18"})
        assert M.dados_fiscais(env, n.id, None) == ({}, False)


def test_deve_ajustar_federais_ao_regime_simples_da_empresa_a(make_env):
    with make_env("A") as env:                                # empresa A: Simples
        n = env["fiscal.ncm"].create({"codigo": "99999920", "descricao": "x", "pis_cst_saida": "01",
                                      "pis_percentual_saida": D("1.65")})
        dados, achou = M.dados_fiscais(env, n.id, None)
        assert achou and dados["pis_cst_saida"] == "99"
        assert "pis_percentual_saida" not in dados or dados["pis_percentual_saida"] == D("0")


def test_deve_devolver_so_campos_de_tributacao_copiaveis_ao_produto(make_env):
    with make_env("C") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999921", "descricao": "x", "pis_cst_saida": "01",
                                      "pis_percentual_saida": D("1.65")})
        env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "AM", "icms_aliquota": "20", "apuracao_icms": "st",
                                         "mva_original": D("30")})
        trib = M.tributacao_do_ncm_cest(env, n.id, None)
        assert trib["icms_aliquota"] == "20" and "mva_original" not in trib and "apuracao_icms" not in trib


# ------------------------------------------------------------------ herança NCM/CEST → produto
def test_deve_copiar_tributacao_do_ncm_para_produto_novo_e_reaplicar_quando_ela_muda(make_env):
    with make_env("C") as env:
        # Arrange
        n = env["fiscal.ncm"].create({"codigo": "99999922", "descricao": "x"})
        t = env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "AM", "icms_aliquota": "18", "cfop_saida": "5102"})
        # Act
        p = _produto(env, "QA-HER-1", ncm_id=n.id)
        # Assert
        assert p.icms_aliquota == "18" and p.cfop_saida == "5102"
        # Act 2: muda a tributação do NCM
        t.write({"icms_aliquota": "25"})
        # Assert 2
        assert env["core.produto"].browse([p.id]).icms_aliquota == "25"


def test_nao_deve_reaplicar_em_produto_com_grupo_de_tributacao_escolhido(make_env):
    with make_env("C") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999923", "descricao": "x"})
        g = env["fiscal.grupo_tributacao"].create({"nome": "Grupo fixo QA", "icms_aliquota": "12"})
        p = _produto(env, "QA-HER-2", ncm_id=n.id, grupo_tributacao_id=g.id)
        t = env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "AM", "icms_aliquota": "30"})
        t.write({"icms_aliquota": "31"})
        assert env["core.produto"].browse([p.id]).icms_aliquota == "12"


def test_deve_reaplicar_ao_mudar_pis_do_ncm(make_env):
    with make_env("C") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999924", "descricao": "x", "pis_cst_saida": "01",
                                      "pis_percentual_saida": D("1.65"), "cofins_percentual_saida": D("7.6")})
        p = _produto(env, "QA-HER-3", ncm_id=n.id)
        assert p.pis_percentual_saida == D("1.65")
        n.write({"pis_percentual_saida": D("0.65")})
        assert env["core.produto"].browse([p.id]).pis_percentual_saida == D("0.65")


def test_reaplicar_deve_devolver_zero_sem_ncm_nem_cest(make_env):
    with make_env("C") as env:
        assert M.reaplicar_em_produtos(env, (), ()) == 0


def test_deve_pular_produto_que_usa_tributacao_padrao_ao_reaplicar(make_env):
    with make_env("C") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999925", "descricao": "x"})
        env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "AM", "icms_aliquota": "18"})
        p = _produto(env, "QA-HER-4", ncm_id=n.id)
        env.conn.execute("UPDATE core_produto SET usar_tributacao_padrao = true, grupo_tributacao_id = NULL, "
                         "icms_aliquota = '99' WHERE id = %s", (p.id,))
        assert M.reaplicar_em_produtos(env, [n.id]) == 0


# ------------------------------------------------------------------ vínculos do grupo
def test_deve_exigir_cest_ou_ncm_na_linha_do_grupo(make_env):
    with make_env("A") as env:
        g = env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA vazio"})
        with pytest.raises(ValueError, match="Escolha o CEST"):
            env["catalogo.grupo_vinculo"].create({"grupo_id": g.id})


def test_deve_recusar_ncm_que_nao_pertence_ao_cest_escolhido(make_env):
    with make_env("A") as env:
        g = env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA 1"})
        n1 = env["fiscal.ncm"].create({"codigo": "99999930", "descricao": "a"})
        n2 = env["fiscal.ncm"].create({"codigo": "99999931", "descricao": "b"})
        c = env["fiscal.cest"].create({"codigo": "9900500", "descricao": "c", "ncm_id": n1.id})
        with pytest.raises(ValueError, match="pertence a outro NCM"):
            env["catalogo.grupo_vinculo"].create({"grupo_id": g.id, "cest_id": c.id, "ncm_id": n2.id})


def test_deve_recusar_ncm_ja_vinculado_a_outro_grupo_do_mesmo_estado(make_env):
    with make_env("A") as env:
        g1 = env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA A"})
        g2 = env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA B"})
        n = env["fiscal.ncm"].create({"codigo": "99999932", "descricao": "a"})
        env["catalogo.grupo_vinculo"].create({"grupo_id": g1.id, "ncm_id": n.id})
        with pytest.raises(ValueError, match='já está no grupo "Grupo QA A"'):
            env["catalogo.grupo_vinculo"].create({"grupo_id": g2.id, "ncm_id": n.id})


def test_deve_permitir_mesmo_ncm_em_grupos_de_estados_diferentes(make_env):
    with make_env("A") as env:
        g1 = env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA RO", "uf": "RO"})
        g2 = env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA AC", "uf": "AC"})
        n = env["fiscal.ncm"].create({"codigo": "99999933", "descricao": "a"})
        env["catalogo.grupo_vinculo"].create({"grupo_id": g1.id, "ncm_id": n.id})
        v2 = env["catalogo.grupo_vinculo"].create({"grupo_id": g2.id, "ncm_id": n.id})
        assert v2.grupo_id == g2.id


def test_deve_trazer_o_ncm_do_cest_de_um_ncm_so(make_env):
    with make_env("A") as env:
        g = env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA CEST"})
        n = env["fiscal.ncm"].create({"codigo": "99999934", "descricao": "a"})
        c = env["fiscal.cest"].create({"codigo": "9900600", "descricao": "c", "ncm_id": n.id})
        v = env["catalogo.grupo_vinculo"].create({"grupo_id": g.id, "cest_id": c.id})
        assert v.ncm_id == n.id


# ------------------------------------------------------------------ grupo de tributação
def test_deve_normalizar_aliquota_e_classe_tributaria_do_grupo(make_env):
    with make_env("A") as env:
        g = env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA norm", "icms_aliquota": "17.5",
                                                   "ibs_cbs_classe_tributaria": "000.001"})
        assert g.icms_aliquota == "17,5" and g.ibs_cbs_classe_tributaria == "000001"


def test_deve_recusar_classe_tributaria_invalida_no_grupo(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="cClassTrib"):
            env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA ruim", "ibs_cbs_classe_tributaria": "12"})


def test_deve_escolher_o_grupo_do_estado_e_regime_da_empresa(make_env):
    with make_env("C") as env:                                # AM, regime normal
        n = env["fiscal.ncm"].create({"codigo": "99999935", "descricao": "x"})
        certo = env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA certo", "uf": "AM", "regime": "normal"})
        errado_uf = env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA outro UF", "uf": "SP"})
        errado_reg = env["fiscal.grupo_tributacao"].create({"nome": "Grupo QA simples", "regime": "simples"})
        for g in (errado_uf, errado_reg, certo):                    # o mesmo NCM em três grupos
            env["catalogo.grupo_vinculo"].create({"grupo_id": g.id, "ncm_id": n.id})
        achado = M.grupo_do_ncm_cest(env, n.id, None)
        assert achado.id == certo.id


def test_deve_devolver_none_quando_nenhum_grupo_serve(make_env):
    with make_env("C") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999936", "descricao": "x"})
        assert M.grupo_do_ncm_cest(env, n.id, None) is None
        assert M.grupo_do_ncm_cest(env, None, None) is None


def test_deve_devolver_vazio_quando_grupo_nao_existe(make_env):
    import uuid

    with make_env("A") as env:
        assert M.valores_do_grupo(env, uuid.uuid4()) == {}


# ------------------------------------------------------------------ tipo de produto
def _conta_propria(env, codigo="9.9.99.901"):
    tipo = F.conta(env, "receita").tipo
    return env["fin.conta"].create({"codigo": codigo, "nome": "Conta QA", "tipo": tipo})


def test_deve_recusar_tipo_de_produto_sem_nome(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Informe o nome do tipo"):
            env["catalogo.tipo_produto"].create({"nome": "   "})


def test_deve_guardar_codigo_do_tipo_em_branco_como_vazio(make_env):
    with make_env("A") as env:
        t = env["catalogo.tipo_produto"].create({"nome": "Tipo QA branco", "codigo": "  "})
        assert t.codigo is None
        assert t.display_name == "Tipo QA branco" or "Tipo QA branco" in t.display_name


def test_deve_recusar_conta_de_outra_empresa_no_tipo_de_produto(make_env, companies):
    with make_env("A", allowed="AB") as env:
        conta = _conta_propria(env)                           # conta da empresa A
        with pytest.raises(ValueError, match="A conta é de outra empresa"):
            env["catalogo.tipo_produto"].create({"nome": "Tipo QA B", "company_id": companies["B"],
                                                 "conta_receita_id": conta.id})


def test_deve_recusar_conta_de_empresa_em_tipo_compartilhado(make_env):
    with make_env("A") as env:
        conta = _conta_propria(env, "9.9.99.902")
        with pytest.raises(ValueError, match="Tire .vale para todas"):
            env["catalogo.tipo_produto"].create({"nome": "Tipo QA global", "shared": True, "conta_cmv_id": conta.id})


def test_deve_aceitar_conta_da_mesma_empresa_e_conta_compartilhada(make_env):
    with make_env("A") as env:
        propria = _conta_propria(env, "9.9.99.903")
        comp = F.conta(env, "estoque")
        t = env["catalogo.tipo_produto"].create({"nome": "Tipo QA ok", "conta_receita_id": propria.id,
                                                 "conta_estoque_id": comp.id})
        assert t.conta_receita_id == propria.id


def test_deve_recusar_conta_inexistente_no_tipo_de_produto(make_env):
    import uuid

    with make_env("A") as env:
        with pytest.raises(ValueError, match="Conta não encontrada"):
            env["catalogo.tipo_produto"].create({"nome": "Tipo QA fantasma", "conta_despesa_id": uuid.uuid4()})


# ------------------------------------------------------------------ produto: regras de gravação
def test_deve_marcar_produto_como_inativo_com_data_e_reativar(make_env):
    with make_env("A") as env:
        p = _produto(env, "QA-ATV-1", inativo=True)
        assert p.ativo is False and p.inativo_desde is not None
        p.write({"inativo": False})
        p = env["core.produto"].browse([p.id])
        assert p.ativo is True and p.inativo_desde is None


def test_deve_derivar_inativo_quando_so_ativo_e_informado(make_env):
    with make_env("A") as env:
        p = _produto(env, "QA-ATV-2")
        p.write({"ativo": False})
        p = env["core.produto"].browse([p.id])
        assert p.inativo is True and p.inativo_desde is not None


def test_deve_calcular_preco_a_partir_da_margem_e_margem_a_partir_do_preco(make_env):
    with make_env("A") as env:
        # Arrange / Act
        p = _produto(env, "QA-PRC-1", valor_compra=D("100"), margem_varejo=D("25"))
        # Assert
        assert p.preco_base == D("125.00")
        p.write({"preco_base": D("150")})
        assert env["core.produto"].browse([p.id]).margem_varejo == D("50.00")


def test_deve_recalcular_margem_quando_o_custo_muda_e_o_preco_fica(make_env):
    with make_env("A") as env:
        p = _produto(env, "QA-PRC-2", valor_compra=D("100"), preco_base=D("200"))
        assert p.margem_varejo == D("100.00")
        p.write({"valor_compra": D("160")})
        assert env["core.produto"].browse([p.id]).margem_varejo == D("25.00")


def test_deve_calcular_preco_de_atacado_pelo_percentual(make_env):
    with make_env("A") as env:
        p = _produto(env, "QA-PRC-3", valor_compra=D("50"), preco_base=D("100"), percentual_atacado=D("10"))
        assert p.preco_atacado == D("90.00")


def test_nao_deve_calcular_preco_quando_nao_ha_custo(make_env):
    with make_env("A") as env:
        p = _produto(env, "QA-PRC-4", margem_varejo=D("30"))
        assert p.preco_base in (None, D("0"), D("0.00"))


def test_deve_aceitar_numero_com_virgula_vindo_do_formulario(make_env):
    with make_env("A") as env:
        p = _produto(env, "QA-PRC-5", valor_compra="10,50", margem_varejo="10")
        assert p.valor_compra == D("10.5000") or p.valor_compra == D("10.50")
        assert p.preco_base == D("11.55")


def test_deve_recusar_valor_nao_numerico_no_calculo_de_preco(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError):
            _produto(env, "QA-PRC-6", valor_compra=D("10"), margem_varejo="abc")


def test_deve_calcular_preco_promocional_pelo_percentual_e_o_inverso(make_env):
    with make_env("A") as env:
        p = _produto(env, "QA-PRM-1", preco_base=D("100"), percentual_promocao=D("20"), em_promocao=True)
        assert p.preco_promocao == D("80.00")
        p.write({"preco_promocao": D("75")})
        assert env["core.produto"].browse([p.id]).percentual_promocao == D("25.00")


def test_deve_recusar_promocao_ligada_sem_preco(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Informe o preço promocional"):
            _produto(env, "QA-PRM-2", preco_base=D("100"), em_promocao=True)


def test_deve_recusar_promocao_que_termina_antes_de_comecar(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="termina antes de começar"):
            _produto(env, "QA-PRM-3", preco_base=D("100"), preco_promocao=D("90"), em_promocao=True,
                     promocao_inicio=dt.date(2026, 12, 10), promocao_fim=dt.date(2026, 12, 1))


def test_deve_calcular_preco_atual_do_produto_na_promocao_vigente(make_env):
    with make_env("A") as env:
        p = _produto(env, "QA-PRM-4", preco_base=D("100"), preco_promocao=D("70"), em_promocao=True)
        assert p.promocao_vigente is True and p.preco_venda_atual == D("70")
        p.write({"em_promocao": False})
        p = env["core.produto"].browse([p.id])
        assert p.promocao_vigente is False and p.preco_venda_atual == D("100")


def test_deve_registrar_data_da_ultima_alteracao_de_preco_somente_quando_o_preco_muda(make_env):
    with make_env("A") as env:
        p = _produto(env, "QA-AUD-1", preco_base=D("10"))
        antes = env["core.produto"].browse([p.id]).preco_alterado_em
        assert antes is not None
        p.write({"observacao": "só texto"})
        assert env["core.produto"].browse([p.id]).preco_alterado_em == antes
        p.write({"preco_base": D("11")})
        assert env["core.produto"].browse([p.id]).preco_alterado_em >= antes


def test_deve_recusar_tributacao_padrao_quando_nenhum_grupo_e_padrao(make_env):
    with make_env("A") as env:
        for g in env["fiscal.grupo_tributacao"].search(Filter.eq("padrao", True)):
            g.write({"padrao": False})
        with pytest.raises(ValueError, match="Nenhum grupo de tributação está marcado como padrão"):
            _produto(env, "QA-GRP-1", usar_tributacao_padrao=True)


def test_deve_usar_o_grupo_padrao_quando_tributacao_padrao_esta_ligada(make_env):
    with make_env("A") as env:
        padrao = env["fiscal.grupo_tributacao"].create({"nome": "Padrão QA", "padrao": True, "icms_aliquota": "11"})
        for g in env["fiscal.grupo_tributacao"].search(Filter.eq("padrao", True)):
            if g.id != padrao.id:
                g.write({"padrao": False})
        p = _produto(env, "QA-GRP-2", usar_tributacao_padrao=True)
        assert p.grupo_tributacao_id == padrao.id and p.icms_aliquota == "11"


def test_deve_preencher_a_linha_pela_sublinha_e_recusar_sublinha_de_outra_linha(make_env):
    with make_env("A") as env:
        l1 = env["catalogo.linha"].create({"nome": "Linha QA 1"})
        l2 = env["catalogo.linha"].create({"nome": "Linha QA 2"})
        sub = env["catalogo.sublinha"].create({"nome": "Sub QA", "linha_id": l1.id})
        p = _produto(env, "QA-LIN-1", sublinha_id=sub.id)
        assert p.linha_id == l1.id
        with pytest.raises(ValueError, match="não pertence à linha"):
            _produto(env, "QA-LIN-2", sublinha_id=sub.id, linha_id=l2.id)


def test_deve_sugerir_ibpt_do_ncm_no_produto_novo_sem_sobrescrever_o_informado(make_env):
    with make_env("A") as env:
        n = env["fiscal.ncm"].create({"codigo": "99999940", "descricao": "x", "ibpt_aliquota_nacional": D("13.45"),
                                      "ibpt_aliquota_importada": D("20")})
        sugerido = _produto(env, "QA-IBPT-1", ncm_id=n.id)
        informado = _produto(env, "QA-IBPT-2", ncm_id=n.id, ibpt_aliquota_nacional=D("5"))
        assert sugerido.ibpt_aliquota_nacional == D("13.45") and sugerido.ibpt_aliquota_importada == D("20")
        assert informado.ibpt_aliquota_nacional == D("5")


def test_deve_recusar_codigo_de_barras_so_com_letras_nos_semelhantes(make_env):
    with make_env("A") as env:
        p = _produto(env, "QA-SEM-1")
        with pytest.raises(ValueError, match="só números"):
            env["catalogo.produto_semelhante"].create({"produto_id": p.id, "codigo_barras": "abc"})
        s = env["catalogo.produto_semelhante"].create({"produto_id": p.id, "codigo_barras": "7891-000 0"})
        assert s.codigo_barras == "78910000"


def test_deve_recusar_produto_com_sku_duplicado_na_mesma_empresa(make_env):
    with make_env("A") as env:
        _produto(env, "QA-DUP-1")
        with pytest.raises(psycopg.errors.UniqueViolation):
            _produto(env, "QA-DUP-1")


# ------------------------------------------------------------------ estoque e PDV
def test_deve_registrar_estoque_so_dos_produtos_existentes(make_env):
    import uuid

    with make_env("A") as env:
        p = _produto(env, "QA-EST-1")
        n = M.registrar_estoque(env, {p.id: "7.250", uuid.uuid4(): 3})
        assert n == 1
        p = env["core.produto"].browse([p.id])
        assert p.estoque_atual == D("7.250") and p.estoque_importado_em is not None
        assert M.registrar_estoque(env, {}) == 0


def test_deve_montar_visao_do_pdv_com_promocao_barras_e_tributacao(make_env):
    with make_env("A") as env:
        # Arrange
        n = env["fiscal.ncm"].create({"codigo": "99999941", "descricao": "x"})
        p = _produto(env, "QA-PDV-1", gtin="7891234567895", ncm_id=n.id, preco_base=D("10"), preco_promocao=D("8"),
                     em_promocao=True, promocao_inicio=dt.date(2026, 1, 1), promocao_fim=dt.date(2026, 12, 31),
                     icms_aliquota="18", cfop_saida="5102")
        env["catalogo.produto_semelhante"].create({"produto_id": p.id, "codigo_barras": "123456"})
        env["catalogo.produto_semelhante"].create({"produto_id": p.id, "codigo_barras": "7891234567895"})   # repetido
        env["catalogo.produto_reducao_uf"].create({"produto_id": p.id, "uf": "RO", "reducao_icms_percentual": D("12")})
        # Act
        d = M.pdv_record(env, env["core.produto"].browse([p.id]), hoje=dt.date(2026, 6, 1))
        # Assert
        assert d["codigo"] == "QA-PDV-1" and d["ativo"] is True and d["ncm"] == "99999941" and d["cest"] is None
        assert d["codigos_barras"] == ["7891234567895", "123456"]
        assert d["precos"]["varejo"] == "10.00" and d["precos"]["venda_atual"] == "8.00"
        assert d["promocao"]["vigente"] is True and d["promocao"]["fim"] == "2026-12-31"
        assert d["tributacao"]["icms_aliquota"] == "18" and d["cfop"] == "5102"
        assert d["tributacao"]["reducoes_uf"] == [{"uf": "RO", "reducao_icms": "12.0000", "reducao_st": None}]
        fora = M.pdv_record(env, env["core.produto"].browse([p.id]), hoje=dt.date(2027, 1, 1))
        assert fora["promocao"]["vigente"] is False and fora["precos"]["venda_atual"] == "10.00"


def test_deve_marcar_produto_inativo_no_pdv_e_sem_barras_quando_nao_tem_gtin(make_env):
    with make_env("A") as env:
        p = _produto(env, "QA-PDV-2", inativo=True)
        d = M.pdv_record(env, p)
        assert d["ativo"] is False and d["codigos_barras"] == [] and d["codigo_barras"] is None
        assert d["promocao"]["inicio"] is None and d["estoque"]["valida"] is True
