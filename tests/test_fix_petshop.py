"""Correções da auditoria (SM-47) no Pet shop: menu marcado certo, textos e prova da assinatura no celular."""

from __future__ import annotations

from pathlib import Path

from starlette.requests import Request

TPL = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "templates"


def _req(path: str, qs: str = "") -> Request:
    return Request({"type": "http", "query_string": qs.encode(), "headers": [], "method": "GET", "path": path})


def _menus(key: str):
    from mooduo.web.app import APPS

    return next(a for a in APPS if a["key"] == key)["menus"]


def test_ficha_do_pet_e_atendimento_marcam_o_menu_certo():
    """Antes: na ficha do pet e no atendimento o menu marcado era sempre "Pets" (o primeiro)."""
    from mooduo.web.app import active_menu

    m = _menus("petshop")
    assert active_menu(_req("/servicos/ativos"), m) == "/petshop/pets"
    assert active_menu(_req("/servicos/ativos/01a22ee2-cef0-703b-b65a-7a30dafbc460"), m) == "/petshop/pets"
    assert active_menu(_req("/servicos", "app=petshop"), m) == "/petshop/atendimentos"
    assert active_menu(_req("/servicos/01a2346d-64ea-7014-9ba2-938ab4f9f1c2"), m) == "/petshop/atendimentos"
    assert active_menu(_req("/petshop/avisos"), m) == "/petshop/avisos"
    assert active_menu(_req("/petshop/pacotes/novo"), m) == "/petshop/pacotes"


def test_outros_apps_nao_mudam():
    from mooduo.web.app import active_menu

    serv = _menus("salao")
    assert active_menu(_req("/servicos"), serv) == "/servicos"
    assert active_menu(_req("/servicos/agenda"), serv) == "/servicos/agenda"


def test_avisos_sem_plural_com_parenteses_e_prova_quebra_no_celular():
    assert "aviso(s)" not in (TPL / "petshop_avisos.html").read_text("utf-8")
    assert "pt-prova" in (TPL / "petshop_documento.html").read_text("utf-8")
    assert ".pt-prova code" in (TPL.parent / "static" / "petshop_termos.css").read_text("utf-8")
