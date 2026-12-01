"""Navegação: as telas do Serviços não caem no aplicativo Site, e o aplicativo do ramo continua aberto nelas."""

from __future__ import annotations

import pytest


def test_prefixo_do_site_nao_casa_com_servicos():
    import mooduo.web.app  # noqa: F401
    from mooduo.web.app import APPS, current_app

    site = next(a for a in APPS if a["key"] == "site")
    assert "/s" not in site["prefixes"]                       # "/s" casava com "/servicos" (o bug)
    assert current_app("/servicos", [site]) is None
    assert current_app("/servicos/123", [site]) is None
    assert current_app("/s/minha-loja", [site])["key"] == "site"   # o site público continua certo
    assert current_app("/site", [site])["key"] == "site"


@pytest.fixture(scope="module")
def web():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as cli:
        yield cli


def test_lista_do_servicos_numa_barbearia_fica_no_aplicativo_barbearia(web, conn, companies):
    """A lista do Serviços (sem ?app=) numa empresa de barbearia mostra o aplicativo Barbearia, não o Site."""
    from mooduo.addons.mooduo_core import segmentos as S
    from mooduo.addons.mooduo_settings.models import set_values
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo import db

    c = companies["C"]
    try:
        with conn.transaction():
            S.ajustar(conn, c, {"mooduo_service", "mooduo_barbearia"})
            conn.execute("UPDATE core_company SET atividade = 'servicos.barbearia' WHERE id = %s", (c,))
        S.limpar_cache()
        with db.pooled_env(user_id=None, company_id=c, company_ids=[c]) as env:
            set_values(env, {"servicos.tipo_padrao": "barbearia"})
        assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        web.post("/empresa", data={"company_id": str(c), "modo": ""})
        r = web.get("/servicos")
        assert r.status_code == 200
        assert "/s/" not in r.text.split("<nav")[0] and "Barbearia" in r.text
        assert "Site" not in r.text.split("o-control-panel")[0]       # o aplicativo da navegação não é o Site
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (c,))
            conn.execute("UPDATE core_company SET atividade = NULL WHERE id = %s", (c,))
        S.limpar_cache()
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        web.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})
