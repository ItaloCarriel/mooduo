"""Loja de roupas só para a empresa que a usa: o ramo "Varejo › Loja de roupas" liga o módulo (mooduo_core/segmentos.py);
nas outras empresas o app some da grade e as rotas respondem 404 (web/guarda_modulos.py)."""

from __future__ import annotations

from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)

from .test_loja_roupas_telas import _segmento

MODULO = "mooduo_loja_roupas"


def test_ramo_loja_de_roupas_liga_o_modulo_e_os_outros_nao():
    assert MODULO in SEG.OPCIONAIS
    assert MODULO in SEG.modulos_da_atividade("varejo.vestuario")
    for ramo in ("varejo", "varejo.mercado", "varejo.petshop", "restaurante", "servicos"):
        assert MODULO not in SEG.modulos_da_atividade(ramo)


def test_app_tem_menus_de_cadastro_estoque_e_vendas():
    from mooduo.web import app as W

    app = next(a for a in W.APPS if a["key"] == "loja_roupas")
    assert app["module"] == MODULO
    assert [m[1] for m in app["menus"]] == ["/loja-roupas/modelos", "/loja-roupas/variacoes", "/loja-roupas/estoque",
                                            "/loja-roupas/condicionais", "/loja-roupas/orcamentos",
                                            "/loja-roupas/clientes", "/loja-roupas/relatorios"]
    assert W.ROTAS_SOB_DEMANDA[MODULO] == ["loja_web"]


def _cliente():
    from fastapi.testclient import TestClient

    from mooduo.web import app as W

    c = TestClient(W.app)
    c.__enter__()
    c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    return c


def test_empresa_com_a_loja_ligada_ve_o_app_e_entra(conn, companies):
    with _segmento(conn, companies, "vestuario"):
        c = _cliente()
        try:
            assert 'data-app="loja_roupas"' in c.get("/").text
            assert c.get("/loja-roupas/modelos").status_code == 200
        finally:
            c.__exit__(None, None, None)


def test_empresa_sem_a_loja_nao_ve_nem_entra_pela_url(conn, companies):
    with _segmento(conn, companies, "varejo"):
        c = _cliente()
        try:
            assert 'data-app="loja_roupas"' not in c.get("/").text
            for rota in ("/loja-roupas", "/loja-roupas/modelos", "/loja-roupas/estoque", "/loja-roupas/relatorios"):
                assert c.get(rota, follow_redirects=False).status_code == 404, rota
        finally:
            c.__exit__(None, None, None)
