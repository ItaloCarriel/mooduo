"""Home por ramo: ordem dos apps (ramo → PDV → Vendas → Compras → Catálogo → Clientes → Financeiro → A Pagar → A Receber
→ Fiscal → Frete → Site → Apps → Configurações), sem as telas de apoio (Notas recebidas, Entrada de mercadoria, Estoque e
Sincronização ficam dentro do app dono) e com Apps só para o administrador."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD, DEMO_PASSWORD  # senhas descartáveis dos testes (tests/conftest.py)

COMUNS = ["vendas", "compras", "catalogo", "contatos", "financeiro", "a_pagar", "a_receber", "fiscal",
          "whatsapp_evolution", "apps", "configuracoes"]
# ramo (core_company.atividade) → ícones esperados na home do administrador, em ordem (sem Site: não é de nenhum ramo)
RAMOS = {
    "servicos.barbearia": ["barbearia", *COMUNS],
    "servicos.salao": ["salao", *COMUNS],
    "varejo.petshop": ["petshop", "pdv", *COMUNS],
    "restaurante": ["restaurante", *COMUNS],
    "varejo.oficina": ["oficina", "pdv", *COMUNS],
    "varejo.refrigeracao": ["refrigeracao", "pdv", *COMUNS],
    "varejo.vestuario": ["loja_roupas", "pdv", *COMUNS],
    "varejo.mercado": ["pdv", *COMUNS],
}
APOIO = ("dfe", "entrada", "estoque", "sincronizacao")


def _web():
    import mooduo.web.app as A  # noqa: F401  (carrega o app antes, por causa da importação circular)

    return A


def _chaves_da_home(html: str) -> list[str]:
    conhecidas = {a["key"] for a in _web().APPS}           # apps do Studio criados por outros testes ficam de fora
    grade = html.split('class="o-apps"', 1)[1]
    return [k for k in re.findall(r'data-app="([a-z_]+)"', grade) if k in conhecidas]


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as cli:
        yield cli


@pytest.mark.parametrize("ramo", list(RAMOS))
def test_home_do_ramo_na_ordem_certa(web, conn, companies, ramo):
    from mooduo import db
    from mooduo.addons.mooduo_core import segmentos as S
    from mooduo.addons.mooduo_settings.models import get_value, set_values

    c = companies["C"]
    with db.pooled_env(user_id=None, company_id=c, company_ids=[c]) as env:
        antes = get_value(env, "servicos.tipo_padrao") or ""
    try:
        with conn.transaction():
            conn.execute("UPDATE core_company SET atividade = %s WHERE id = %s", (ramo, c))
            S.ajustar(conn, c, set(S.modulos_da_atividade(ramo)))
        S.limpar_cache()
        with db.pooled_env(user_id=None, company_id=c, company_ids=[c]) as env:
            set_values(env, {"servicos.tipo_padrao": S.ATIVIDADE[ramo]["ramo_servicos"] or ""})
        assert web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        web.post("/empresa", data={"company_id": str(c), "modo": ""})
        r = web.get("/")
        assert r.status_code == 200
        assert _chaves_da_home(r.text) == RAMOS[ramo]
        for k in APOIO:
            assert f'data-app="{k}"' not in r.text, k
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE company_id = %s", (c,))
            conn.execute("UPDATE core_company SET atividade = NULL WHERE id = %s", (c,))
        S.limpar_cache()
        with db.pooled_env(user_id=None, company_id=c, company_ids=[c]) as env:
            set_values(env, {"servicos.tipo_padrao": antes})
        web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        web.post("/empresa", data={"company_id": str(companies["A"]), "modo": ""})


def test_apps_so_para_o_administrador(web):
    web.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
    assert "apps" in _chaves_da_home(web.get("/").text)
    with TestClient(_web().app) as ana:
        assert ana.post("/login", data={"login": "ana", "senha": DEMO_PASSWORD}).status_code == 200
        home = ana.get("/")
        assert home.status_code == 200
        chaves = _chaves_da_home(home.text)
        assert "apps" not in chaves and "configuracoes" in chaves
        assert ana.get("/modulos?f=em_breve").status_code == 200   # o link "Em breve" continua abrindo


def test_ordem_da_lista_e_studio_antes_de_apps(monkeypatch):
    A = _web()
    chaves = [a["key"] for a in A.APPS]
    assert chaves.index("oficina") < chaves.index("servicos")             # /servicos/veiculos é da oficina
    for ramo in ("restaurante", "petshop", "salao", "barbearia", "oficina", "refrigeracao", "loja_roupas"):
        assert chaves.index(ramo) < chaves.index("servicos") < chaves.index("pdv")
    # A Pagar e A Receber ficam logo depois do Financeiro (tiles nativos: não dependem de módulo opcional)
    assert chaves[chaves.index("pdv"):chaves.index("pdv") + 16] == [
        "pdv", "vendas", "compras", "entregas", "catalogo", "contatos", "financeiro", "a_pagar", "a_receber", "fiscal",
        "frete", "site", "chat", "whatsapp_evolution", "apps", "configuracoes"]
    monkeypatch.setattr(A, "custom_apps", lambda conn: [{"key": "x_meu", "name": "Meu app", "href": "/x/meu",
                                                         "module": "x_meu", "ready": True, "menus": []}])
    lista = [a["key"] for a in A.apps_for(set(), conn=object())]
    assert lista.index("x_meu") == lista.index("apps") - 1


def test_evolution_aparece_apenas_depois_de_instalar():
    A = _web()
    key = "whatsapp_evolution"
    assert all(a["key"] != key for a in A.apps_for(set()))
    tile = next(a for a in A.apps_for({"mooduo_whatsapp_evolution"}) if a["key"] == key)
    assert tile["ready"] and tile["href"] == "/whatsapp-evolution"


def test_app_apps_sem_o_tecnico_repetido():
    A = _web()
    apps = next(a for a in A.APPS if a["key"] == "apps")
    assert apps["menus"] == [("Módulos", "/modulos")]
    conf = next(a for a in A.APPS if a["key"] == "configuracoes")
    tecnico = dict(conf["menus"])["Técnico"]
    assert ("Modelos", "/configuracoes/tecnico/modelos") in tecnico
