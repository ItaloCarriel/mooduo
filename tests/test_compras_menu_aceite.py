"""Compras com Notas recebidas e Entrada de mercadoria (plano-menus-home, etapa 1): o que faltava conferir depois do
PR #174 — acesso por grupo dentro de Compras, o CT-e do Frete que continua no Frete e a ordem final do menu."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD  # senhas descartáveis dos testes (tests/conftest.py)


def _web():
    import mooduo.web.app as A  # noqa: F401  (carrega o app antes, por causa da importação circular)

    return A


def _nav(html):
    return re.search(r'<nav class="o-menu-sections".*?</nav>', html, re.S).group(0)


def test_ordem_final_do_menu_de_compras():
    A = _web()
    novos = A._apps_dentro_de_outro(A.apps_for({"mooduo_core", "mooduo_fatura", "mooduo_dfe", "mooduo_entrada"}))
    compras = next(a for a in novos if a["key"] == "compras")
    assert compras["href"] == "/compras"
    assert [m[0] for m in compras["menus"]] == ["Pedidos de compra", "Recebimentos", "Notas recebidas",
                                                "Entrada de mercadoria", "Devoluções de compra", "Configurações"]


@pytest.fixture()
def grupos_da_ana():
    """Inicia o app antes de consultar seus grupos e restaura as associações ao final."""
    from mooduo import db

    # A migração de teste semeia Ana, mas os grupos por aplicativo são
    # criados pelo lifespan. O shard pode chegar aqui sem nenhum TestClient anterior.
    with TestClient(_web().app) as ana:
        with db.init_pool().connection() as conn:
            uid = conn.execute("SELECT id FROM core_user WHERE login='ana'").fetchone()[0]
            antes = [r[0] for r in conn.execute("SELECT grupo_id FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))]

        def trocar(*categorias: str):
            with db.init_pool().connection() as conn:
                with conn.transaction():
                    conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
                    for cat in categorias:
                        g = conn.execute("SELECT id FROM acesso_grupo WHERE categoria=%s AND nome='Usuário'", (cat,)).fetchone()
                        assert g, cat
                        conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (g[0], uid))

        try:
            yield ana, trocar
        finally:
            with db.init_pool().connection() as conn:
                with conn.transaction():
                    conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
                    for g in antes:
                        conn.execute("INSERT INTO acesso_usuario_grupo (grupo_id, user_id) VALUES (%s,%s)", (g, uid))


@pytest.mark.parametrize(("tem", "nao_tem", "href_tem", "href_nao_tem"), [
    ("entrada", "dfe", "/entrada/parcelas/lista", "/dfe?aba=nfe"),
    ("dfe", "entrada", "/dfe?aba=nfe", "/entrada/parcelas/lista"),
])
def test_sem_o_grupo_o_submenu_some_de_compras(grupos_da_ana, tem, nao_tem, href_tem, href_nao_tem):
    ana, trocar = grupos_da_ana
    trocar("compras", tem)
    assert ana.post("/login", data={"login": "ana", "senha": DEMO_PASSWORD}).status_code == 200
    r = ana.get("/compras")
    assert r.status_code == 200
    nav = _nav(r.text)
    assert f'href="{href_tem}"' in nav and f'href="{href_nao_tem}"' not in nav
    rotulo = {"dfe": "Notas recebidas", "entrada": "Entrada de mercadoria"}[nao_tem]
    assert f"<summary>{rotulo}" not in nav


def test_ct_e_do_frete_continua_no_frete():
    with TestClient(_web().app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        assert 'href="/dfe?aba=cte&amp;app=frete"' in _nav(c.get("/frete/viagens").text)
        r = c.get("/dfe?aba=cte&app=frete")
        assert r.status_code == 200
        assert re.search(r'class="o-menu-brand"[^>]*>Frete<', r.text)
        assert re.search(r'class="o-menu-brand"[^>]*>Compras<', c.get("/dfe?aba=cte").text)
