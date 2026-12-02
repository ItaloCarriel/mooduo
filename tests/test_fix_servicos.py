"""Correções da auditoria (SM-47) no Serviços: margens da agenda e dos relatórios, textos e nomes sem CPF na agenda."""

from __future__ import annotations

import inspect
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1] / "mooduo"


def test_agenda_e_relatorios_com_margem_e_texto_do_ramo():
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        h = c.get("/servicos/agenda?dia=2030-03-04").text
        assert "o-content ag-pagina" in h
        assert "banhista" not in h                         # dica de pet shop aparecia em qualquer ramo
        r = c.get("/servicos/relatorios")
        assert r.status_code == 200 and "o-content rel-grade" in r.text
    css = (ROOT / "web" / "static" / "agenda.css").read_text("utf-8")
    assert ".ag-pagina" in css and "padding" in css.split(".ag-pagina", 1)[1].split("}", 1)[0]
    rel = (ROOT / "web" / "static" / "mensagens.css").read_text("utf-8").split(".rel-grade", 1)[1].split("}", 1)[0]
    assert "align-content: start" in rel and "padding" in rel  # cartões sem buracos e longe da borda


def test_agenda_usa_o_nome_sem_cpf(make_env):
    from mooduo.addons.mooduo_service import lembrete as LB
    from mooduo.web import agenda_web as W

    fonte = inspect.getsource(W.agenda)
    assert "p.display_name for p" not in fonte and fonte.count("LB._nome_curto(p)") == 2
    with make_env("A") as env:
        p = env["core.parceiro"].create({"nome": "Rafael Agenda", "tipo_pessoa": "fisica", "eh_funcionario": True,
                                         "cpf_cnpj": "390.533.447-05"})
        assert "390.533" in (p.display_name or "")
        assert LB._nome_curto(p) == "Rafael Agenda"


def test_placeholder_do_titulo_do_agendamento():
    views = [ROOT / "addons" / "mooduo_service" / "views" / "servico_views.xml",
             ROOT / "addons" / "mooduo_service" / "views" / "atendimento_ramo_views.xml",
             ROOT / "addons" / "mooduo_petshop" / "views" / "petshop_ramo_views.xml"]
    for v in views:
        txt = v.read_text("utf-8")
        assert "Nasce d" not in txt and "Gerado a partir d" in txt, v.name
