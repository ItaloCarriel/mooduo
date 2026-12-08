"""SM-44 PR 4: os números de Serviços › Relatórios agora saem do Imprimir das listas (OS/atendimentos e agenda)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

from mooduo.addons.mooduo_service import balcao as BL
from tests.test_salao_comissao import _func, _usuario, salao  # noqa: F401
from tests.test_salao_pagamento import _forma
from tests.test_salao_servico import _cli, _tipo


def _rl():
    import mooduo.web.app  # noqa: F401  (carrega o app antes dos módulos web)
    from mooduo.web import relatorios_listas as RL
    from mooduo.web import relatorios_servicos as RS

    return RL, RS


def _cenario(env):
    u = _usuario(env, "rec.sm44", "Recepção").id
    BL.abrir_caixa(env, u, 0)
    pix = _forma(env, "pix", "PIX")
    tipo = _tipo(env, preco=D("100"), comissao_percentual=D("40"))
    ana, bia = _func(env, nome="Ana SM44"), _func(env, nome="Bia SM44")
    mk = lambda pro: env["svc.ordem"].create({"parceiro_id": _cli(env).id, "tipo_id": tipo.id,  # noqa: E731
                                              "funcionario_id": pro.id})
    a1, a2, b1 = mk(ana), mk(ana), mk(bia)
    BL.receber_no_balcao(env, a1.id, [(pix.id, str(env["svc.ordem"].browse([a1.id]).total))], u)
    return tipo, ana, bia, [a1.id, a2.id, b1.id]


def test_relatorios_de_servicos_estao_registrados_nas_listas():
    RL, _RS = _rl()
    chaves = [c for c, _r, _f in RL.RELATORIOS["svc.ordem"]]
    for c in ("ordens", "por_cliente", "comissao_profissional", "resumo", "abertas_situacao", "por_tipo",
              "por_profissional", "aprovacoes"):
        assert c in chaves, c
    assert [c for c, _r, _f in RL.RELATORIOS["svc.agendamento"]] == ["resumo_agenda"]
    assert chaves.index("comissao_profissional") < chaves.index("resumo")          # o do salão continua no lugar


def test_resumo_por_tipo_e_por_profissional_da_selecao(salao):  # noqa: F811
    RL, RS = _rl()
    env = salao
    tipo, _ana, _bia, ids = _cenario(env)
    sel = RL.Selecao(ids, "selecao")
    html, n = RS.resumo_periodo(env, sel)
    assert n == 3 and "Atendimentos no recorte" in html and "R$ 100,00" in html and "Ticket médio" in html
    html, _n = RS.por_tipo(env, sel)
    assert tipo.nome in html and "Dias até receber" in html and "R$ 100,00" in html
    html, _n = RS.por_profissional(env, sel)
    assert "Ana SM44" in html and "Bia SM44" in html and "Profissional" in html and "Horas" in html
    html, _n = RS.abertos_por_situacao(env, sel)
    assert "Total" in html and ">2<" in html                                        # duas comandas abertas
    html, _n = RS.aprovacoes(env, sel)
    assert "Taxa de aprovação" in html
    so_bia = RL.Selecao([ids[2]], "selecao")
    assert "Ana SM44" not in RS.por_profissional(env, so_bia)[0]


def test_resumo_da_agenda_conta_faltas_por_profissional(salao):  # noqa: F811
    _RL, RS = _rl()
    env = salao
    tipo, ana, _bia, _ids = _cenario(env)
    ini = dt.datetime(2026, 12, 2, 9, tzinfo=dt.timezone.utc)
    ags = [env["svc.agendamento"].create({"tipo_id": tipo.id, "tecnico_id": ana.id, "inicio": ini + dt.timedelta(hours=h),
                                          "estado": e}).id for h, e in ((0, "concluido"), (1, "faltou"))]
    from mooduo.web.relatorios_listas import Selecao

    html, n = RS.resumo_agenda(env, Selecao(ags, "selecao"))
    assert n == 2 and "Ana SM44" in html and "Taxa de falta" in html and "50,0%" in html


def test_imprimir_da_lista_de_atendimentos_abre_a_pagina(salao):  # noqa: F811
    RL, _RS = _rl()
    env = salao
    _tipo_, _a, _b, ids = _cenario(env)
    item = dict((c, f) for c, _r, f in RL.RELATORIOS["svc.ordem"])
    corpo = RL.montar_corpo(env, "Por tipo", item["por_tipo"], RL.Selecao(ids, "filtro"))
    assert "<h2>Por tipo</h2>" in corpo and "conforme o filtro da lista" in corpo
