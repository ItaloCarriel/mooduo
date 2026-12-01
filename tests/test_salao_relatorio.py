"""SM-43: relatório de comissão e faturamento por profissional (menu Imprimir da lista de comandas)."""

from __future__ import annotations

from decimal import Decimal as D

from mooduo.addons.mooduo_service import balcao as BL
from mooduo.addons.mooduo_service import relatorio_profissional as RP
from mooduo.orm import Filter
from tests.test_salao_comissao import _func, _usuario, salao  # noqa: F401
from tests.test_salao_pagamento import _forma
from tests.test_salao_servico import _cli, _tipo


def _fechar(env, ordem, user_id, pix):
    BL.receber_no_balcao(env, ordem.id, [(pix.id, str(env["svc.ordem"].browse([ordem.id]).total))], user_id)


def test_relatorio_por_profissional_soma_so_comandas_pagas(salao):  # noqa: F811
    env = salao
    u = _usuario(env, "rec.rel", "Recepção").id
    BL.abrir_caixa(env, u, 0)
    pix = _forma(env, "pix", "PIX")
    tipo = _tipo(env, preco=D("100"), comissao_percentual=D("40"))
    ana = _func(env, nome="Ana Rel")
    bia = _func(env, nome="Bia Rel")
    mk = lambda pro: env["svc.ordem"].create({"parceiro_id": _cli(env).id, "tipo_id": tipo.id,  # noqa: E731
                                              "funcionario_id": pro.id})
    a1, a2, b1, aberta, cancelada = mk(ana), mk(ana), mk(bia), mk(bia), mk(bia)
    for o in (a1, a2, b1):
        _fechar(env, o, u, pix)
    from mooduo.addons.mooduo_service.servico import cancelar
    cancelar(env, env["svc.ordem"].browse([cancelada.id]))
    ordens = list(env["svc.ordem"].search(Filter.TRUE, limit=100))
    linhas = {g["profissional"]: g for g in RP.por_profissional(env, ordens)}
    assert linhas["Ana Rel"]["pagas"] == 2 and linhas["Ana Rel"]["faturamento"] == D("200.00")
    assert linhas["Ana Rel"]["comissao"] == D("80.00") and linhas["Ana Rel"]["ticket"] == D("100.00")
    assert linhas["Ana Rel"]["liquido"] == D("120.00")
    b = linhas["Bia Rel"]
    assert b["pagas"] == 1 and b["abertas"] == 1 and b["em_aberto"] == D("100.00") and b["faturamento"] == D("100.00")
    ini, fim = RP.periodo(ordens)
    assert ini and fim and ini <= fim
    assert aberta.id and cancelada.id


def test_relatorio_esta_no_menu_imprimir_das_comandas_e_gera_a_tabela(salao):  # noqa: F811
    import mooduo.web.app  # noqa: F401  (carrega o app antes dos módulos web)
    from mooduo.web import relatorios_listas as RL
    from mooduo.web.relatorios_salao import comissao_por_profissional

    env = salao
    opcoes = dict(RL.opcoes_lista("svc.ordem", "salao"))
    assert opcoes["/relatorios/lista/svc.ordem/comissao_profissional"] == "Comissão e faturamento por profissional"
    tabela, qtd = comissao_por_profissional(env, [])
    assert qtd == 0 and "Sem comandas no período" in tabela and "Profissional" in tabela
