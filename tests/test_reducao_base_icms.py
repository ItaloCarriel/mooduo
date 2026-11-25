"""Redução da base de cálculo do ICMS (CST 20): campo na regra do NCM/CEST, no grupo e no produto; propagação pelo
dados_fiscais/ajustar_ao_regime/reaplicar_em_produtos; cálculo da base reduzida; XML da NF-e com CST 20 e pRedBC; Simples
sem redução (20 → 102); migração idempotente e telas."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from pathlib import Path

import pytest

import mooduo.addons.mooduo_core.models  # noqa: F401  (registra core.produto antes do catálogo estendê-lo)
from mooduo import views as V
from mooduo.addons.mooduo_catalogo import models as M
from mooduo.addons.mooduo_catalogo.campos import GRUPO_COPIA, REDUCAO_BASE
from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import validator as XV
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import xsd
from mooduo.orm import Filter

from .test_fiscal_faturamento import preparar
from .test_fiscal_nfe import HOJE, assinador, nota  # noqa: F401

FUND = "RICMS/RO, Anexo II, Parte 2, item 08 (peixes): carga de 5% = redução de 58,3333% sobre 12% (art. 12, I, 'b', 3)"
COND = "Exceto as espécies isentas (Anexo I, Parte 3, item 45); o sistema não confere a espécie."
EMISSAO = dt.datetime(2026, 11, 19, 10, tzinfo=dt.timezone.utc)


@pytest.fixture(scope="module")
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("nfe"):
        pytest.skip("XSD oficiais da NF-e não instalados")


def _regra(env, codigo="99999977", **extra):
    n = env["fiscal.ncm"].search(Filter.eq("codigo", codigo), limit=1) or \
        env["fiscal.ncm"].create({"codigo": codigo, "descricao": "Peixe de teste (redução da base)"})
    vals = {"ncm_id": n.id, "uf": "RO", "icms_cst_csosn": "20", "icms_aliquota": "12", "cfop_saida": "5102",
            "icms_reducao_base_percentual": D("58.3333"), "icms_reducao_base_fundamento": FUND,
            "icms_reducao_base_condicao": COND, **extra}
    return n, env["fiscal.tributacao"].create(vals)


def _empresa(env, regime):
    env["core.company"].browse([env.company_id]).write({"uf": "RO", "regime_tributario": regime})


# ------------------------------------------------------------------ cálculo e normalização do campo
def test_o_campo_vale_no_produto_no_grupo_e_na_regra_do_ncm_cest():
    assert set(REDUCAO_BASE) <= set(GRUPO_COPIA)
    for modelo in ("core.produto", "fiscal.tributacao", "fiscal.grupo_tributacao"):
        from mooduo.orm import registry
        assert set(REDUCAO_BASE) <= set(registry.get(modelo)._fields), modelo


@pytest.mark.parametrize("entrada, esperado", [("41,6667", D("41.6667")), ("58.3333", D("58.3333")), (" 7 % ", D("7")),
                                                (0, None), ("0", None), ("", None), (None, None), (D("99.9999"), D("99.9999"))])
def test_limpar_reducao_normaliza_o_percentual(entrada, esperado):
    vals = {"icms_reducao_base_percentual": entrada}
    M.limpar_reducao_base(vals)
    assert vals["icms_reducao_base_percentual"] == esperado


@pytest.mark.parametrize("ruim", ["100", 100, "-1", "muito", "150"])
def test_limpar_reducao_recusa_percentual_fora_de_0_a_100(ruim):
    with pytest.raises(ValueError, match="Redução da base do ICMS"):
        M.limpar_reducao_base({"icms_reducao_base_percentual": ruim})


def test_cst_00_com_reducao_vira_20_no_normal_e_nao_muda_no_simples():
    assert M.cst_com_reducao("00", D("41.6667"), "normal") == "20"
    assert M.cst_com_reducao("10", D("41.6667"), "normal") == "70"
    assert M.cst_com_reducao("00", None, "normal") == "00"
    assert M.cst_com_reducao("00", D("0"), "normal") == "00"
    assert M.cst_com_reducao("60", D("41.6667"), "normal") == "60"
    assert M.cst_com_reducao("102", D("41.6667"), "simples") == "102"


def test_ajustar_ao_regime_20_no_normal_e_20_para_102_no_simples():
    vals = {"icms_cst_csosn": "20", "icms_aliquota": "12", "icms_reducao_base_percentual": D("58.3333")}
    normal = M.ajustar_ao_regime(vals, "normal")
    assert normal["icms_cst_csosn"] == "20" and normal["icms_reducao_base_percentual"] == D("58.3333")
    simples = M.ajustar_ao_regime(vals, "simples")
    assert simples["icms_cst_csosn"] == "102"                      # tabela de equivalências: 20 → 102
    assert M.ajustar_ao_regime({"icms_cst_csosn": "00", "icms_reducao_base_percentual": D("10")}, "normal")[
        "icms_cst_csosn"] == "20"


def test_ajustar_ao_regime_tira_a_reducao_quando_o_cst_nao_tem_base():
    out = M.ajustar_ao_regime({"icms_cst_csosn": "60", "icms_reducao_base_percentual": D("10"),
                               "icms_reducao_base_fundamento": "x"}, "normal")
    assert out["icms_reducao_base_percentual"] is None and out["icms_reducao_base_fundamento"] is None


# ------------------------------------------------------------------ regra → produto (dados_fiscais / reaplicar)
def test_regra_do_ncm_leva_a_reducao_ao_produto_do_regime_normal(make_env):
    with make_env("A") as env:
        _empresa(env, "normal")
        n, regra = _regra(env)
        assert regra.icms_reducao_base_percentual == D("58.3333") and regra.icms_reducao_base_fundamento == FUND
        p = env["core.produto"].create({"sku": "RB-1", "nome": "Filé de peixe", "ncm_id": n.id, "company_id": env.company_id})
        assert (p.icms_cst_csosn, p.icms_aliquota, p.icms_reducao_base_percentual) == ("20", "12", D("58.3333"))
        assert p.icms_reducao_base_fundamento == FUND and p.icms_reducao_base_condicao == COND


def test_simples_recebe_csosn_102_e_a_reducao_fica_sem_efeito(make_env):
    with make_env("A") as env:
        _empresa(env, "simples")
        n, _ = _regra(env)
        p = env["core.produto"].create({"sku": "RB-2", "nome": "Filé de peixe", "ncm_id": n.id, "company_id": env.company_id})
        assert p.icms_cst_csosn == "102"
        assert env["fiscal.tributacao"].search(Filter.eq("ncm_id", n.id), limit=1).icms_cst_csosn == "20"   # a regra fica em CST


def test_mudar_o_percentual_da_regra_reaplica_nos_produtos_e_apagar_a_reducao_limpa(make_env):
    with make_env("A") as env:
        _empresa(env, "normal")
        n, regra = _regra(env)
        p = env["core.produto"].create({"sku": "RB-3", "nome": "Filé", "ncm_id": n.id, "company_id": env.company_id})
        regra.write({"icms_reducao_base_percentual": D("41.6667")})
        assert env["core.produto"].browse([p.id]).icms_reducao_base_percentual == D("41.6667")
        regra.write({"icms_cst_csosn": "00", "icms_reducao_base_percentual": None, "icms_reducao_base_fundamento": None,
                     "icms_reducao_base_condicao": None})
        depois = env["core.produto"].browse([p.id])
        assert depois.icms_cst_csosn == "00" and depois.icms_reducao_base_percentual is None
        assert depois.icms_reducao_base_fundamento is None


def test_reaplicar_nao_mexe_em_produto_de_grupo_de_tributacao(make_env):
    with make_env("A") as env:
        _empresa(env, "normal")
        n, regra = _regra(env)
        g = env["fiscal.grupo_tributacao"].create({"nome": "Grupo sem redução", "icms_cst_csosn": "00", "icms_aliquota": "19,5"})
        p = env["core.produto"].create({"sku": "RB-4", "nome": "Com grupo", "ncm_id": n.id, "company_id": env.company_id,
                                        "grupo_tributacao_id": g.id})
        regra.write({"icms_reducao_base_percentual": D("50")})
        depois = env["core.produto"].browse([p.id])
        assert depois.icms_reducao_base_percentual is None and depois.icms_cst_csosn == "00"


def test_grupo_com_reducao_passa_ao_produto_e_grupo_sem_reducao_tira(make_env):
    with make_env("A") as env:
        _empresa(env, "normal")
        g1 = env["fiscal.grupo_tributacao"].create({"nome": "Carnes 7%", "icms_cst_csosn": "00", "icms_aliquota": "12",
                                                    "icms_reducao_base_percentual": D("41.6667")})
        g2 = env["fiscal.grupo_tributacao"].create({"nome": "Cheio", "icms_cst_csosn": "00", "icms_aliquota": "19,5"})
        p = env["core.produto"].create({"sku": "RB-5", "nome": "Carne", "company_id": env.company_id,
                                        "grupo_tributacao_id": g1.id})
        assert (p.icms_cst_csosn, p.icms_reducao_base_percentual) == ("20", D("41.6667"))   # 00 com redução é 20
        p.write({"grupo_tributacao_id": g2.id})
        depois = env["core.produto"].browse([p.id])
        assert depois.icms_reducao_base_percentual is None and depois.icms_cst_csosn == "00"


def test_produto_com_cst_00_e_reducao_vira_20_e_o_regime_muda_o_codigo(make_env):
    with make_env("A") as env:
        emp = env["core.company"].browse([env.company_id])
        emp.write({"uf": "RO", "regime_tributario": "normal"})
        p = env["core.produto"].create({"sku": "RB-6", "nome": "Moto", "icms_cst_csosn": "00", "icms_aliquota": "19,5",
                                        "icms_reducao_base_percentual": "38,4615", "company_id": env.company_id})
        assert (p.icms_cst_csosn, p.icms_reducao_base_percentual) == ("20", D("38.4615"))
        emp.write({"regime_tributario": "simples"})
        assert env["core.produto"].browse([p.id]).icms_cst_csosn == "102"
        emp.write({"regime_tributario": "normal"})
        volta = env["core.produto"].browse([p.id])
        assert volta.icms_cst_csosn == "20" and volta.icms_reducao_base_percentual == D("38.4615")   # a redução ficou guardada


def test_percentual_invalido_e_recusado_no_produto_na_regra_e_no_grupo(make_env):
    with make_env("A") as env:
        with pytest.raises(ValueError, match="Redução da base do ICMS"):
            env["core.produto"].create({"sku": "RB-7", "nome": "x", "icms_reducao_base_percentual": "100"})
        n = env["fiscal.ncm"].create({"codigo": "99999976", "descricao": "x"})
        with pytest.raises(ValueError, match="Redução da base do ICMS"):
            env["fiscal.tributacao"].create({"ncm_id": n.id, "uf": "RO", "icms_reducao_base_percentual": "-5"})
        with pytest.raises(ValueError, match="Redução da base do ICMS"):
            env["fiscal.grupo_tributacao"].create({"nome": "g", "icms_reducao_base_percentual": "100"})


# ------------------------------------------------------------------ emissor: base reduzida
def _prod(**kw):
    base = {"nome": "Filé", "icms_cst_csosn": "20", "icms_aliquota": "12", "origem_mercadoria": "0",
            "icms_reducao_base_percentual": D("58.3333")}
    base.update(kw)
    return base


def test_base_reduzida_e_icms_sobre_ela_em_operacao_interna():
    g = FT._icms(_prod(), D("100.00"), 3, False, None)
    assert g["cst"] == "20" and g["reducao_base"] == D("58.3333") and g["base_cheia"] == D("100.00")
    assert g["base"] == D("41.67") and g["aliquota"] == D("12") and g["valor"] == D("5.00")     # carga de 5%


@pytest.mark.parametrize("pct, aliq, base, vbc, vicms", [
    ("41.6667", "12", "100.00", "58.33", "7.00"),            # carnes: carga de 7%
    ("38.4615", "19.5", "10000.00", "6153.85", "1200.00"),   # motos: carga de 12%
    ("58.9744", "19.5", "50000.00", "20512.80", "4000.00"),  # reboques: carga de 8%
])
def test_cargas_efetivas_do_anexo_ii(pct, aliq, base, vbc, vicms):
    g = FT._icms(_prod(icms_reducao_base_percentual=D(pct), icms_aliquota=aliq), D(base), 3, False, None)
    assert (g["base"], g["valor"]) == (D(vbc), D(vicms))


def test_cst_00_com_percentual_sai_como_20():
    g = FT._icms(_prod(icms_cst_csosn="00"), D("100.00"), 3, False, None)
    assert g["cst"] == "20" and g["valor"] == D("5.00")


def test_cst_20_sem_percentual_trava_a_emissao():
    with pytest.raises(FT.DadoFiscalAusente, match="CST 20.*percentual de redução"):
        FT._icms(_prod(icms_reducao_base_percentual=None), D("100.00"), 3, False, None)
    with pytest.raises(FT.DadoFiscalAusente, match="menos de 100"):
        FT._icms(_prod(icms_reducao_base_percentual=D("100")), D("100.00"), 3, False, None)


def test_operacao_interestadual_nao_reduz_e_sai_em_cst_00_pela_aliquota_interestadual():
    g = FT._icms(_prod(), D("100.00"), 3, True, D("12"))
    assert g == {"cst": "00", "orig": "0", "base": D("100.00"), "aliquota": D("12"), "valor": D("12.00")}


def test_simples_nao_aplica_reducao_no_csosn():
    g = FT._icms(_prod(icms_cst_csosn="102"), D("100.00"), 1, False, None)
    assert g == {"cst": "102", "orig": "0"}


def test_motivo_de_desoneracao_opcional_calcula_o_icms_desonerado():
    g = FT._icms(_prod(desoneracao_motivo="9"), D("100.00"), 3, False, None)
    assert g["valor_desonerado"] == D("7.00") and g["motivo_desoneracao"] == "9"      # 12% de 100 − 5,00
    with pytest.raises(FT.DadoFiscalAusente, match="motivo da desoneração"):
        FT._icms(_prod(desoneracao_motivo="7"), D("100.00"), 3, False, None)


# ------------------------------------------------------------------ nota montada do cadastro e XML
def _xml(nf, assinador):
    nfe, _ = B.montar(nf)
    T.assinar_nfe(nfe, assinador, em=HOJE)
    XV.validar_nfe(nfe, em=HOJE)                                    # XSD oficial
    return nfe


def test_xml_da_nfe_leva_cst_20_pRedBC_e_base_reduzida(_xsd_oficial, assinador):
    nf = nota()
    nf.itens[0].icms = {"cst": "20", "orig": "0", "base": D("41.67"), "base_cheia": D("100.00"), "reducao_base": D("58.3333"),
                        "aliquota": D("12"), "valor": D("5.00")}
    nfe = _xml(nf, assinador)
    q = lambda x: nfe.xpath(f"string(//*[local-name()='ICMS20']/*[local-name()='{x}'])")  # noqa: E731
    assert (q("CST"), q("pRedBC"), q("vBC"), q("pICMS"), q("vICMS")) == ("20", "58.3333", "41.67", "12.00", "5.00")
    assert nfe.xpath("string(//*[local-name()='ICMSTot']/*[local-name()='vBC'])") == "41.67"
    assert nfe.xpath("string(//*[local-name()='ICMSTot']/*[local-name()='vICMS'])") == "5.00"
    assert nfe.xpath("string(//*[local-name()='ICMSTot']/*[local-name()='vICMSDeson'])") == "0.00"
    assert not nfe.xpath("//*[local-name()='ICMS00']")
    assert nfe.xpath("string(//*[local-name()='vNF'])") == "100.00"      # a redução não muda o valor da nota


def test_xml_com_icms_desonerado_valida_no_xsd(_xsd_oficial, assinador):
    nf = nota()
    nf.itens[0].icms = {"cst": "20", "orig": "0", "base": D("41.67"), "base_cheia": D("100.00"), "reducao_base": D("58.3333"),
                        "aliquota": D("12"), "valor": D("5.00"), "valor_desonerado": D("7.00"), "motivo_desoneracao": "9"}
    nfe = _xml(nf, assinador)
    assert nfe.xpath("string(//*[local-name()='ICMS20']/*[local-name()='vICMSDeson'])") == "7.00"
    assert nfe.xpath("string(//*[local-name()='ICMS20']/*[local-name()='motDesICMS'])") == "9"
    assert nfe.xpath("string(//*[local-name()='ICMSTot']/*[local-name()='vICMSDeson'])") == "7.00"


def test_nota_do_pedido_sai_em_cst_20_com_a_base_reduzida(make_env, _xsd_oficial):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env["core.produto"].browse([prod.id]).write({"icms_cst_csosn": "20", "icms_aliquota": "12",
                                                     "icms_reducao_base_percentual": D("58.3333")})
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO)                  # 2 × 50 = 100,00
        it = nf.itens[0]
        assert it.icms["cst"] == "20" and it.icms["base"] == D("41.67") and it.icms["valor"] == D("5.00")
        nfe, _ = B.montar(nf)
        assert nfe.xpath("string(//*[local-name()='ICMS20']/*[local-name()='pRedBC'])") == "58.3333"
        assert nfe.xpath("string(//*[local-name()='ICMSTot']/*[local-name()='vICMS'])") == "5.00"


def test_nota_do_pedido_no_simples_sai_com_csosn_102_sem_pRedBC(make_env, _xsd_oficial):
    with make_env("A") as env:
        ped, prod = preparar(env, crt_normal=False)
        env.conn.execute("UPDATE core_produto SET icms_cst_csosn='20', icms_reducao_base_percentual=58.3333 WHERE id=%s",
                         (prod.id,))
        nf = FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO)
        assert nf.itens[0].icms == {"cst": "102", "orig": "0"}                      # 20 → 102, sem redução
        assert env["core.produto"].browse([prod.id]).icms_cst_csosn == "102"
        nfe, _ = B.montar(nf)
        assert nfe.xpath("//*[local-name()='ICMSSN102']") and not nfe.xpath("//*[local-name()='pRedBC']")
        assert nfe.xpath("string(//*[local-name()='ICMSTot']/*[local-name()='vBC'])") == "0.00"


def test_pendencias_listam_cst_20_sem_percentual(make_env):
    with make_env("A") as env:
        ped, prod = preparar(env)
        env.conn.execute("UPDATE core_produto SET icms_cst_csosn='20', icms_reducao_base_percentual=NULL WHERE id=%s", (prod.id,))
        with pytest.raises(FT.DadoFiscalAusente, match="percentual de redução da base do ICMS"):
            FT.montar_nota_da_venda(env, ped.id, emissao=EMISSAO)


# ------------------------------------------------------------------ migração e telas
MIGRACAO = Path(M.__file__).parent / "migrations" / "0023_reducao_base_icms.sql"


def test_migracao_e_idempotente_e_a_constraint_recusa_100(make_env):
    sql = MIGRACAO.read_text(encoding="utf-8")
    with make_env("A") as env:
        env.conn.execute(sql)
        env.conn.execute(sql)                                          # rodar de novo não quebra
        cols = {r[0] for r in env.conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name IN ('core_produto', 'fiscal_tributacao', "
            "'fiscal_grupo_tributacao') AND column_name LIKE 'icms_reducao_base_%'")}
        assert cols == set(REDUCAO_BASE)
        n = env.conn.execute(
            "SELECT count(*) FROM pg_constraint WHERE conname LIKE '%_icms_reducao_base_ck'").fetchone()[0]
        assert n == 3
        import psycopg
        with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
            env.conn.execute("INSERT INTO fiscal_tributacao (id, ncm_id, uf, icms_reducao_base_percentual) "
                             "SELECT gen_random_uuid(), id, 'ZZ', 100 FROM fiscal_ncm LIMIT 1")


def test_telas_de_produto_ncm_cest_e_grupo_mostram_o_campo(conn):
    for modelo in ("core.produto", "fiscal.grupo_tributacao"):
        root, _p, _e = V.resolve(conn, modelo, "form")
        nomes = {f.get("name") for f in root.iter("field")}
        assert "icms_reducao_base_percentual" in nomes, modelo
        assert V.validate_tree(modelo, "form", root) == []
    for modelo in ("fiscal.ncm", "fiscal.cest"):
        root, _p, _e = V.resolve(conn, modelo, "form")
        grade = next(f for f in root.iter("field") if f.get("name") == "tributacao_ids")
        cols = {c.get("name") for c in grade.find("list")}
        assert set(REDUCAO_BASE) <= cols, modelo
        assert V.validate_tree(modelo, "form", root) == []
