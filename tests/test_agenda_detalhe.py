"""Agenda: o agendamento mostra cliente e serviço, e o cartão de detalhes aparece ao passar o mouse."""

from __future__ import annotations

import datetime as dt

from mooduo.orm import Filter


def test_bloco_leva_cliente_servico_e_observacao(make_env):
    from mooduo.web.app import app  # noqa: F401  (o app carrega antes: evita o ciclo records <-> agenda)
    from mooduo.web import agenda_web as W

    with make_env("A") as env:
        tipo = env["svc.tipo"].create({"codigo": "ag_det", "nome": "Barba na navalha", "exige_ativo": False})
        cli = env["core.parceiro"].create({"nome": "Ana Detalhe", "tipo_pessoa": "fisica", "eh_cliente": True})
        prof = env["core.parceiro"].create({"nome": "Rafael Detalhe", "tipo_pessoa": "fisica", "eh_funcionario": True})
        ini = dt.datetime(2030, 3, 4, 10, 0)
        ag = env["svc.agendamento"].create({"tipo_id": tipo.id, "cliente_id": cli.id, "tecnico_id": prof.id,
                                            "inicio": ini, "fim": ini + dt.timedelta(minutes=45),
                                            "observacao": "Sem máquina"})
        ag = env["svc.agendamento"].browse([ag.id])
        b = W._bloco(ag, {}, {prof.id: "Rafael Detalhe"}, {cli.id: "Ana Detalhe"}, {tipo.id: "Barba na navalha"})
        assert b["cliente"] == "Ana Detalhe" and b["servico"] == "Barba na navalha"
        assert b["tecnico"] == "Rafael Detalhe" and b["observacao"] == "Sem máquina"
        assert b["hora"] == "10:00–10:45"


def test_bloco_sem_cliente_ou_serviço_nao_quebra(make_env):
    from mooduo.web.app import app  # noqa: F401  (o app carrega antes: evita o ciclo records <-> agenda)
    from mooduo.web import agenda_web as W

    with make_env("A") as env:
        ini = dt.datetime(2030, 3, 4, 11, 0)
        ag = env["svc.agendamento"].create({"titulo": "Horário livre", "inicio": ini, "fim": ini + dt.timedelta(minutes=30)})
        ag = env["svc.agendamento"].browse([ag.id])
        b = W._bloco(ag, {}, {})
        assert b["cliente"] == "" and b["servico"] == "" and b["observacao"] == ""


def test_pagina_da_agenda_traz_o_cartao_de_detalhes(make_env):
    from mooduo.web.app import app  # noqa: F401  (o app carrega antes: evita o ciclo records <-> agenda)
    from mooduo.web import agenda_web as W
    """O HTML da agenda tem o cartão (ag-pop) com o cliente, e o balão nativo (title) saiu do bloco."""
    import pathlib

    raiz = pathlib.Path(W.__file__).parent / "templates" / "servicos_agenda.html"
    texto = raiz.read_text(encoding="utf-8")
    assert 'class="ag-pop"' in texto and "e.cliente or e.titulo" in texto
    assert 'title="{{ e.titulo }} · {{ e.hora }}' not in texto            # o balão nativo saiu
    css = (pathlib.Path(W.__file__).parent / "static" / "agenda.css").read_text(encoding="utf-8")
    assert ".ag-evento:hover .ag-pop" in css and "overflow: visible" in css
