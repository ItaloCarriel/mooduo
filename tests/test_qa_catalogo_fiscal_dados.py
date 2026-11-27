"""QA — catálogo: carga de dados fiscais (NCM, tributação por estado, SEFIN-RO, CEST × NCM, segmentos).

Cobre as funções puras de conversão (percentual, alíquota, NCM/CEST) e cada etapa de ``fiscal_dados.garantir``
contra o banco de testes, sempre dentro da transação desfeita do ``make_env``. Os casos estão em docs/qa/catalogo.md.
"""

from __future__ import annotations

import logging
import uuid
from decimal import Decimal as D

import pytest

from mooduo.addons.mooduo_catalogo import fiscal_dados as FD
from mooduo.orm import Filter
from mooduo.seed import cnpj_com_dv


def _empresa_uf(env, uf: str, base: str):
    """Empresa só para o teste, no estado ``uf`` (a carga só olha os estados das empresas cadastradas)."""
    return env["core.company"].create({
        "razao_social": f"QA {uf} Comércio Ltda", "cnpj": cnpj_com_dv(base), "uf": uf, "municipio_ibge": "1100205",
        "segmento": "varejo", "regime_tributario": "normal"})


# ------------------------------------------------------------------ funções puras
@pytest.mark.parametrize("entrada, esperado", [
    (None, None), ("", None), ("   ", None), ("abc", None),
    ("12,5", D("12.5")), ("7%", D("7")), (" 3.25 ", D("3.25")), ("0", D("0")), (0, None),
])
def test_deve_converter_percentual_do_csv_quando_texto_valido_e_none_quando_invalido(entrada, esperado):
    # Arrange / Act
    r = FD._num(entrada)
    # Assert
    assert r == esperado


@pytest.mark.parametrize("entrada, esperado", [
    (None, None), ("", None), ("x", None),
    ("ff", "FF"), (" II ", "II"), ("nn", "NN"),
    ("19", "19"), ("19.50", "19,5"), ("20,00", "20"), ("12%", "12"), ("0", "0"),
])
def test_deve_normalizar_aliquota_para_texto_com_virgula_ou_sigla(entrada, esperado):
    assert FD._aliq(entrada) == esperado


@pytest.mark.parametrize("entrada, esperado", [
    ("0901.21.00", "09012100"), ("09012100", "09012100"), ("123", ""), ("00000000", ""), (None, ""), ("123456789", ""),
])
def test_deve_aceitar_ncm_somente_com_8_digitos_diferentes_de_zero(entrada, esperado):
    assert FD._cod_ncm(entrada) == esperado


@pytest.mark.parametrize("entrada, esperado", [
    ("03.021.00", "0302100"), ("0302100", "0302100"), ("0000000", ""), ("12", ""), (None, ""), ("03021001", ""),
])
def test_deve_aceitar_cest_somente_com_7_digitos_diferentes_de_zero(entrada, esperado):
    assert FD._cod_cest(entrada) == esperado


def test_deve_gerar_id_deterministico_e_distinto_por_chave():
    # Arrange / Act
    a1, a2, b = FD._id("ncm", "09012100"), FD._id("ncm", "09012100"), FD._id("ncm", "22011000")
    # Assert
    assert a1 == a2 != b
    assert str(uuid.UUID(a1)) == a1
    assert FD._id("trib", "a", "b") != FD._id("trib", "ab")


def test_deve_dividir_em_lotes_sem_perder_item():
    # Arrange
    seq = list(range(2500))
    # Act
    lotes = list(FD._lotes(seq, 1000))
    # Assert
    assert [len(x) for x in lotes] == [1000, 1000, 500]
    assert [i for lote in lotes for i in lote] == seq
    assert list(FD._lotes([], 10)) == []


def test_deve_ler_os_csv_de_dados_com_as_colunas_esperadas():
    # Arrange / Act
    ncm, regras = FD._linhas("ncm.csv"), FD._linhas("regras_odoo.csv")
    # Assert
    assert len(ncm) > 10000 and set(ncm[0]) == {"codigo", "descricao"}
    assert {"ncm", "cest", "uf", "cst", "aliquotaicms"} <= set(regras[0])


@pytest.mark.parametrize("cst, cfop_e, cfop_s, apuracao", [
    ("60", "1403", "5405", "st"), ("10", "1403", "5405", "st"), ("30", "1403", "5405", "st"), ("70", "1403", "5405", "st"),
    ("00", "1102", "5102", None), ("", "1102", "5102", None),
])
def test_deve_escolher_cfop_e_apuracao_pela_substituicao_tributaria_do_cst(cst, cfop_e, cfop_s, apuracao):
    # Arrange
    linha = {"aliquotaicms": "19", "mvaOriginal": "35", "mvaAliquota4": "0", "cstIPI": "99"}
    # Act
    icms, fed = FD._valores(linha, cst)
    # Assert
    assert (icms["cfop_entrada"], icms["cfop_saida"], icms["apuracao_icms"]) == (cfop_e, cfop_s, apuracao)
    assert icms["icms_aliquota"] == "19" and icms["mva_original"] == D("35")
    assert icms["mva_4"] is None                         # percentual zero fica em branco
    assert icms["icms_cst_csosn"] == (cst or None) and icms["origem_mercadoria"] == "0"
    assert fed["ipi_cst_entrada"] == "49" and fed["ipi_cst_saida"] == "99"


def test_deve_copiar_cst_pis_e_cofins_igual_nos_dois_tributos_ao_montar_federais():
    # Arrange
    linha = {"cstpiscofinsEntrada": " 50 ", "cstpiscofinsSaida": "01", "aliquotapisSaida": "0.65", "aliquotacofinsSaida": "3"}
    # Act
    _, fed = FD._valores(linha, "00")
    # Assert
    assert fed["pis_cst_entrada"] == fed["cofins_cst_entrada"] == "50"
    assert fed["pis_cst_saida"] == fed["cofins_cst_saida"] == "01"
    assert fed["pis_percentual_saida"] == D("0.65") and fed["cofins_percentual_saida"] == D("3")
    assert fed["pis_percentual_entrada"] is None


def test_deve_devolver_none_nos_federais_quando_linha_vazia():
    _, fed = FD._valores({}, "")
    assert fed["pis_cst_entrada"] is None and fed["ipi_cst_saida"] is None and fed["ipi_percentual_entrada"] is None


@pytest.mark.parametrize("valor, todos, esperado", [
    ("09012100", ["09012100", "22011000"], ["09012100"]),          # 8 dígitos existente vale por si
    ("09012199", ["09012100"], []),                                # 8 dígitos que não existe
    ("0901", ["09012100", "09019000", "22011000"], ["09012100", "09019000"]),   # posição = prefixo
    ("09", ["09012100", "22011000"], ["09012100"]),                # capítulo
    ("0901.21", ["09012100", "09012200"], ["09012100"]),           # pontuação ignorada
    ("9", ["09012100"], []),                                       # curto demais
    ("", ["09012100"], []), (None, ["09012100"], []),
])
def test_deve_expandir_ncm_incompleto_como_prefixo_dos_ncms_cadastrados(valor, todos, esperado):
    assert FD._ncms_de(valor, todos) == esperado


# ------------------------------------------------------------------ carga no banco
def test_deve_nao_cadastrar_ncm_quando_todos_ja_existem(make_env):
    with make_env("A") as env:
        # Arrange: o banco de teste sobe com os NCMs do CSV
        antes = env.conn.execute("SELECT count(*) FROM fiscal_ncm WHERE company_id IS NULL").fetchone()[0]
        # Act
        n = FD.aplicar_ncms(env.conn)
        # Assert
        assert n == 0
        assert env.conn.execute("SELECT count(*) FROM fiscal_ncm WHERE company_id IS NULL").fetchone()[0] == antes


def test_deve_recadastrar_apenas_o_ncm_que_faltava(make_env):
    with make_env("A") as env:
        # Arrange: tira um NCM que nada referencia
        cod = FD._linhas("ncm.csv")[-1]["codigo"]
        env.conn.execute("DELETE FROM fiscal_ncm WHERE codigo = %s AND company_id IS NULL", (cod,))
        # Act
        n = FD.aplicar_ncms(env.conn)
        # Assert
        assert n == 1
        linha = env.conn.execute("SELECT id, descricao, sync_status FROM fiscal_ncm WHERE codigo = %s", (cod,)).fetchone()
        assert str(linha[0]) == FD._id("ncm", cod) and linha[2] == "synced" and linha[1]


def test_deve_ignorar_tributacao_quando_nenhuma_empresa_esta_em_estado_do_csv(make_env):
    with make_env("A") as env:
        # Arrange: as empresas de demonstração são do AM, que não tem regras no CSV
        # Act
        r = FD.aplicar_tributacao(env.conn)
        # Assert
        assert r == {}
        assert env.conn.execute("SELECT count(*) FROM fiscal_tributacao").fetchone()[0] == 0


def test_deve_carregar_tributacao_do_estado_da_empresa_e_nao_repetir(make_env):
    with make_env("A", allowed="A") as env:
        # Arrange
        _empresa_uf(env, "AC", "554433220001")
        # Act
        r = FD.aplicar_tributacao(env.conn)
        # Assert
        assert r["tributacao_ncm"] > 0 and r["tributacao_cest"] > 0 and r["cests_novos"] > 0
        gravadas = env.conn.execute("SELECT count(*) FROM fiscal_tributacao WHERE uf = 'AC'").fetchone()[0]
        assert gravadas == r["tributacao_ncm"] + r["tributacao_cest"]
        assert env.conn.execute("SELECT count(*) FROM fiscal_tributacao WHERE uf <> 'AC'").fetchone()[0] == 0
        # linha de CEST guarda ICMS ST; linha de NCM não tem os dois donos
        assert env.conn.execute("SELECT count(*) FROM fiscal_tributacao WHERE (ncm_id IS NULL) = (cest_id IS NULL)"
                                ).fetchone()[0] == 0
        # Act 2 / Assert: com tributação cadastrada, a carga não roda de novo
        assert FD.aplicar_tributacao(env.conn) == {}


def test_deve_levar_pis_cofins_e_ipi_da_regra_para_o_ncm(make_env):
    with make_env("A", allowed="A") as env:
        # Arrange
        _empresa_uf(env, "AC", "554433220002")
        # Act
        FD.aplicar_tributacao(env.conn)
        # Assert: os federais ficam no NCM/CEST (não por estado)
        n = env.conn.execute("SELECT count(*) FROM fiscal_ncm WHERE pis_cst_saida IS NOT NULL").fetchone()[0]
        assert n > 0


def test_deve_ignorar_isentos_da_sefin_quando_nao_ha_empresa_em_rondonia(make_env):
    with make_env("A") as env:
        assert FD.aplicar_sefin(env.conn) == {}


def test_deve_carregar_isentos_e_st_da_sefin_para_empresa_de_rondonia_uma_vez_so(make_env):
    with make_env("A", allowed="A") as env:
        # Arrange
        _empresa_uf(env, "RO", "554433220003")
        # Act
        r = FD.aplicar_sefin(env.conn)
        # Assert
        assert r["ncms_isentos"] > 0 and r["cests_novos"] > 0
        iso = env.conn.execute("SELECT count(*) FROM fiscal_tributacao WHERE uf='RO' AND ncm_id IS NOT NULL "
                               "AND icms_cst_csosn='40' AND icms_aliquota='II'").fetchone()[0]
        assert iso == r["ncms_isentos"]
        st = env.conn.execute("SELECT count(*) FROM fiscal_tributacao WHERE uf='RO' AND cest_id IS NOT NULL "
                              "AND icms_cst_csosn='60' AND icms_aliquota='FF' AND apuracao_icms='st'").fetchone()[0]
        assert st > 0
        # Act 2 / Assert
        assert FD.aplicar_sefin(env.conn) == {}


def test_deve_completar_mva_em_branco_do_cest_que_ja_existia_sem_mexer_no_preenchido(make_env):
    with make_env("A", allowed="A") as env:
        # Arrange: CEST 0100100 já tem tributação em RO, mas com MVA vazio (4) e preenchido (original)
        _empresa_uf(env, "RO", "554433220004")
        ncm = env["fiscal.ncm"].search(Filter.eq("codigo", "38151210"), limit=1)
        cest = env["fiscal.cest"].create({"codigo": "0100100", "descricao": "Catalisadores", "ncm_id": ncm.id,
                                    "shared": True})                  # a carga só enxerga CEST compartilhado
        env["fiscal.tributacao"].create({"cest_id": cest.id, "uf": "RO", "icms_cst_csosn": "60",
                                         "mva_original": D("10"), "mva_4": None})
        # Act
        r = FD.aplicar_sefin(env.conn)
        # Assert
        assert r["mva_completado"] >= 1
        linha = env.conn.execute("SELECT mva_original, mva_4 FROM fiscal_tributacao WHERE cest_id=%s AND uf='RO'",
                                 (cest.id,)).fetchone()
        assert linha[0] == D("10")                         # o que o usuário preencheu fica
        assert linha[1] == D("60.99")                      # o branco recebe o MVA da SEFIN


def test_deve_zerar_percentual_zero_nas_tres_tabelas_e_manter_os_demais(make_env):
    with make_env("A") as env:
        # Arrange
        ncm = env["fiscal.ncm"].search(Filter.eq("codigo", "09012100"), limit=1)
        env.conn.execute("UPDATE fiscal_ncm SET pis_percentual_entrada = 0, cofins_percentual_entrada = 1.5 WHERE id = %s",
                         (ncm.id,))
        # Act
        n = FD.limpar_zeros(env.conn)
        # Assert
        assert n >= 1
        linha = env.conn.execute("SELECT pis_percentual_entrada, cofins_percentual_entrada FROM fiscal_ncm WHERE id=%s",
                                 (ncm.id,)).fetchone()
        assert linha[0] is None and linha[1] == D("1.5")
        assert FD.limpar_zeros(env.conn) == 0


def test_deve_ligar_cest_aos_ncms_das_regras_quando_a_tabela_esta_vazia(make_env):
    with make_env("A", allowed="A") as env:
        # Arrange: carrega CESTs do AC e limpa as ligações
        _empresa_uf(env, "AC", "554433220005")
        FD.aplicar_tributacao(env.conn)
        env.conn.execute("DELETE FROM fiscal_cest_ncm")
        # Act
        n = FD.vincular_cest_ncm(env.conn)
        # Assert
        assert n > 0
        assert env.conn.execute("SELECT count(*) FROM fiscal_cest_ncm").fetchone()[0] == n
        # já existe CEST com mais de um NCM: não roda de novo
        if env.conn.execute("SELECT 1 FROM fiscal_cest_ncm GROUP BY cest_id HAVING count(*) > 1 LIMIT 1").fetchone():
            assert FD.vincular_cest_ncm(env.conn) == 0


def test_deve_preencher_segmento_do_cest_pelo_prefixo_somente_onde_esta_em_branco(make_env):
    with make_env("A") as env:
        # Arrange
        vazio = env["fiscal.cest"].create({"codigo": "0100200", "descricao": "Sem segmento", "shared": True})
        pronto = env["fiscal.cest"].create({"codigo": "0100300", "descricao": "Com segmento", "segmento": "Meu segmento"})
        # Act
        n = FD.completar_segmentos(env.conn)
        # Assert
        assert n >= 1
        assert env["fiscal.cest"].browse([vazio.id]).segmento == "Autopeças"
        assert env["fiscal.cest"].browse([pronto.id]).segmento == "Meu segmento"
        assert FD.completar_segmentos(env.conn) == 0


def test_deve_nao_migrar_federais_quando_as_colunas_ja_sairam_da_tributacao(make_env):
    with make_env("A") as env:
        assert FD.migrar_federais(env.conn) == 0


def test_garantir_deve_aplicar_a_carga_e_registrar_no_log_sem_repetir(make_env, caplog):
    with make_env("A", allowed="A") as env:
        # Arrange
        _empresa_uf(env, "AC", "554433220006")
        # Act
        with caplog.at_level(logging.INFO, logger="mooduo.catalogo.fiscal"):
            FD.garantir(env.conn)
        # Assert
        assert any("tributação do NCM e do CEST" in m for m in caplog.messages)
        total = env.conn.execute("SELECT count(*) FROM fiscal_tributacao").fetchone()[0]
        assert total > 0
        caplog.clear()
        FD.garantir(env.conn)                              # segunda vez: nada novo
        assert env.conn.execute("SELECT count(*) FROM fiscal_tributacao").fetchone()[0] == total
        assert not any("tributação do NCM e do CEST" in m for m in caplog.messages)
