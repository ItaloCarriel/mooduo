"""Lucro Presumido (cumulativo) x Lucro Real (não cumulativo): regras, crédito na compra e alíquotas."""

from __future__ import annotations

from decimal import Decimal as D
from types import SimpleNamespace

from mooduo.addons.mooduo_entrada import importacao as I
from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R


def _regime(env, regime):
    env["core.company"].browse([env.company_id]).write({"regime_tributario": regime})
    R.limpar_cache(env)


def test_regime_detalhado_e_aliquotas(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "presumido")
        assert R.regime_detalhado(env) == "presumido" and R.classe_regime(env) == "normal"
        assert R.aliquotas_pis_cofins(env) == (D("0.65"), D("3.00"))
        assert R.tem_credito_icms(env) and not R.tem_credito_pis_cofins(env)
        _regime(env, "real")
        assert R.regime_detalhado(env) == "real"
        assert R.aliquotas_pis_cofins(env) == (D("1.65"), D("7.60"))
        assert R.tem_credito_icms(env) and R.tem_credito_pis_cofins(env)
        _regime(env, "simples")
        assert R.aliquotas_pis_cofins(env) == (D("0"), D("0")) and not R.tem_credito_icms(env)


def test_regras_de_credito_e_apuracao_seguem_o_regime(make_env):
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        _regime(env, "presumido")
        assert R.contas_da_regra(env, "pis_credito_compra") == (None, None)            # cumulativo: sem crédito
        assert R.contas_da_regra(env, "cofins_credito_compra") == (None, None)
        assert R.contas_da_regra(env, "apuracao_pis") == (None, None)
        d, c = R.contas_da_regra(env, "icms_credito_compra")                          # ICMS vale nos dois
        assert (d.codigo, c.codigo) == ("1.1.02.007.001", "1.1.02.008.001")
        d, c = R.contas_da_regra(env, "pis_venda")                                    # o débito do PIS existe nos dois
        assert (d.codigo, c.codigo) == ("3.2.03.001.002", "2.1.01.005.006")
        _regime(env, "real")
        d, c = R.contas_da_regra(env, "pis_credito_compra")
        assert (d.codigo, c.codigo) == ("1.1.02.007.014", "1.1.02.008.001")
        d, c = R.contas_da_regra(env, "apuracao_cofins")
        assert (d.codigo, c.codigo) == ("2.1.01.005.008", "1.1.02.007.015")


def test_lancamento_da_compra_so_credita_pis_cofins_no_real(make_env):
    item = SimpleNamespace(n=1, descricao="X", icms_credito=D("12.00"), pis_credito=D("1.65"), cofins_credito=D("7.60"),
                           icms_apurado=D("0"), apuracao=None)
    with make_env("C") as env:
        plano_padrao.aplicar(env)
        estoque = F.conta(env, "estoque")
        _regime(env, "presumido")
        nomes = {env["fin.conta"].browse([p["conta_id"]]).codigo for p in F._partidas_fiscais(env, item, estoque) if p["debito"]}
        assert nomes == {"1.1.02.007.001"}                                            # só o ICMS
        _regime(env, "real")
        nomes = {env["fin.conta"].browse([p["conta_id"]]).codigo for p in F._partidas_fiscais(env, item, estoque) if p["debito"]}
        assert nomes == {"1.1.02.007.001", "1.1.02.007.014", "1.1.02.007.015"}


def test_entrada_calcula_credito_pelo_regime(make_env, monkeypatch):
    from mooduo.addons.mooduo_settings import models as S

    monkeypatch.setattr(S, "get_value", lambda env, chave, *a, **k: True)
    grupo = SimpleNamespace(id=None, nome="G", pis_cst_entrada="50", cofins_cst_entrada="50",
                            pis_percentual_entrada=D("1.65"), cofins_percentual_entrada=D("7.60"))
    monkeypatch.setattr(I, "grupo_do_item", lambda env, item, prod: (grupo, None))
    item = SimpleNamespace(impostos={"icms": {"cst": "00", "base": "1000", "aliquota": "12", "valor": "120"}},
                           valor_total=D("1000"), desconto=D("0"), cfop_xml="5102")
    with make_env("C") as env:
        _regime(env, "presumido")
        out = I.fiscal_do_item(env, None, item, None)
        assert out["icms_credito"] == D("120") and out["pis_credito"] == 0 and out["cofins_credito"] == 0
        _regime(env, "real")
        out = I.fiscal_do_item(env, None, item, None)
        assert out["icms_credito"] == D("120")
        assert out["pis_credito"] == D("14.52") and out["cofins_credito"] == D("66.88")   # (1000 − 120) × 1,65% e 7,6%
        _regime(env, "simples")
        out = I.fiscal_do_item(env, None, item, None)
        assert out["icms_credito"] == 0 and out["pis_credito"] == 0
