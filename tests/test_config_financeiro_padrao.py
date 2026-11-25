"""Contas da diferença na baixa (juros, multa, desconto) vêm preenchidas por padrão em Configurações › Financeiro."""

from __future__ import annotations

from decimal import Decimal as D

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_financeiro import plano_padrao
from mooduo.addons.mooduo_financeiro import regras_contabeis as R
from mooduo.addons.mooduo_settings.models import get_value, set_values
from mooduo.orm import Environment, Filter
from mooduo.seed import cnpj_com_dv
from tests.test_fatura import _fatura_a_receber, _partidas, _sem_contas_padrao_da_baixa


def _codigo(env, receber, a_mais):
    c = F.conta_padrao_da_diferenca(env, receber, a_mais)
    return c.codigo if c else None


def test_semeadura_preenche_as_quatro_contas_e_nao_troca_a_escolhida(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        _sem_contas_padrao_da_baixa(env)
        assert _codigo(env, False, True) is None
        assert R.semear_configuracoes(env) == 4
        assert _codigo(env, False, True) == "5.1.04.001.002"          # juros e multas pagos
        assert _codigo(env, True, True) == "3.4.01.001.001"           # juros e multas recebidos
        assert _codigo(env, True, False) == "5.1.04.001.003"          # desconto concedido
        assert _codigo(env, False, False) == "3.4.01.001.002"         # desconto obtido
        assert R.semear_configuracoes(env) == 0                       # idempotente
        outra = R.conta_por_codigo(env, "5.1.04.001.008")             # o contador escolhe a conta de multa
        set_values(env, {"financeiro.conta_juros_pagos": str(outra.id)})
        assert R.semear_configuracoes(env) == 0 and _codigo(env, False, True) == "5.1.04.001.008"


def test_baixa_a_mais_sem_escolher_conta_usa_a_padrao(make_env):
    with make_env("A") as env:
        plano_padrao.aplicar(env)
        _sem_contas_padrao_da_baixa(env)
        R.semear_configuracoes(env)
        dia = F.diarios_de_pagamento(env)[0]
        _fat, contra = _fatura_a_receber(env, "CFG-1")
        pag = F.pagar_ou_receber(env, contra.id, dia.id, valor=D("158"))            # R$ 8 de juros recebidos
        assert [k for c, _d, k, _t in _partidas(env, pag) if c == "3.4.01.001.001"] == [D("8.00")]


def test_empresa_nova_ja_nasce_com_as_contas_da_baixa(make_env):
    with make_env("A", allowed="ABC") as env:
        plano_padrao.aplicar(env)
        c = env["core.company"].create({
            "razao_social": "Config Padrão Ltda", "cnpj": cnpj_com_dv("223334440001"), "uf": "AM",
            "municipio_ibge": "1302603", "segmento": "varejo", "regime_tributario": "simples"})
        e2 = Environment(env.conn, user_id=None, company_id=c.id, company_ids=[*env.company_ids, c.id],
                         node_id=env.node_id, node_tag=env.node_tag)
        e2.apply_db_context()
        juros = R.conta_por_codigo(e2, "5.1.04.001.002")
        assert str(get_value(e2, "financeiro.conta_juros_pagos")) == str(juros.id)
        assert e2["settings.value"].search_count(Filter.eq("company_id", c.id)) >= 4
