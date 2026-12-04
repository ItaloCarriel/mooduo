"""Site › Mensagens com a barra padrão: busca por nome, e-mail e mensagem, período, sem o limite de 100 e só leitura."""
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website.servico import criar_site, remover_site
from mooduo.orm import Filter

BASE = "/site/envios"


@pytest.fixture
def mensagens_a(make_env):
    agora = dt.datetime.now(dt.timezone.utc)
    with make_env("A", rollback=False) as env:
        remover_site(env)
        site = criar_site(env)
        bloco = uuid.uuid4()
        env["site.envio"].create({"site_id": site.id, "bloco_id": bloco, "nome": "Ana Recente TESTE",
                                  "email": "ana@exemplo.invalid", "mensagem": "Quero orçamento de forro",
                                  "criado_em": agora - dt.timedelta(days=2)})
        env["site.envio"].create({"site_id": site.id, "bloco_id": bloco, "nome": "Bruno Antigo TESTE",
                                  "email": "bruno@exemplo.invalid", "mensagem": "Visita técnica",
                                  "criado_em": agora - dt.timedelta(days=20)})
        env["site.envio"].create({"site_id": site.id, "bloco_id": bloco, "nome": "Caio Velho TESTE",
                                  "mensagem": "Mensagem velha", "criado_em": agora - dt.timedelta(days=90)})
        for i in range(105):                                    # mais de 100: a tela antiga cortava aqui
            env["site.envio"].create({"site_id": site.id, "bloco_id": bloco, "nome": f"Lote {i:03d} TESTE",
                                      "mensagem": "lote", "criado_em": agora - dt.timedelta(days=200)})
    yield
    with make_env("A", rollback=False) as env:
        remover_site(env)


@pytest.fixture
def cliente(mensagens_a):
    from mooduo.web.app import app

    with TestClient(app, raise_server_exceptions=False) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c


def _corpo(r) -> str:
    return r.text.split("o-content", 1)[-1]


def test_lista_de_mensagens_sem_limite_de_100(cliente):
    r = cliente.get(BASE + "?view=list")
    assert r.status_code == 200
    assert "/ 108</span>" in r.text                         # 3 + 105, paginado pela lista padrão
    assert "Mensagens do site" in r.text and "Quando" in r.text


def test_busca_por_nome_email_e_mensagem(cliente):
    assert "Ana Recente TESTE" in _corpo(cliente.get(BASE + "?view=list&q=orçamento de forro"))
    r = cliente.get(BASE + "?view=list&q=bruno@exemplo")
    assert "Bruno Antigo TESTE" in _corpo(r) and "Ana Recente TESTE" not in _corpo(r)
    r = cliente.get(BASE + "?view=list&s=nome:Caio")
    assert "Caio Velho TESTE" in _corpo(r) and "Bruno Antigo TESTE" not in _corpo(r)


def test_filtros_de_periodo(cliente):
    r = cliente.get(BASE + "?view=list&f=ultimos_7")
    assert "Ana Recente TESTE" in _corpo(r) and "Bruno Antigo TESTE" not in _corpo(r)
    r = cliente.get(BASE + "?view=list&f=ultimos_30")
    assert "Ana Recente TESTE" in _corpo(r) and "Bruno Antigo TESTE" in _corpo(r)
    assert "Caio Velho TESTE" not in _corpo(r)
    r = cliente.get(BASE + "?view=list&f=ultimos_7&f=ultimos_30")        # mesmo grupo: OU
    assert "Bruno Antigo TESTE" in _corpo(r)
    r = cliente.get(BASE + "?view=list&f=sem_cliente&f=ultimos_7")
    assert "Ana Recente TESTE" in _corpo(r)


def test_mensagem_abre_so_para_ler(cliente, make_env):
    with make_env("A") as env:
        envio = env["site.envio"].search(Filter.eq("nome", "Ana Recente TESTE"), limit=1)
    r = cliente.get(f"{BASE}/{envio.id}")
    assert r.status_code == 200 and "Quero orçamento de forro" in r.text
    assert 'form="record-form" class="o-btn o-btn-primary"' not in r.text          # sem Salvar
    assert cliente.post(f"{BASE}/{envio.id}", data={"nome": "Mudou"}, follow_redirects=False).status_code in (303, 405)
    assert cliente.get(f"{BASE}/novo", follow_redirects=False).status_code in (303, 404, 422)
    with make_env("A") as env:
        assert env["site.envio"].browse([envio.id]).nome == "Ana Recente TESTE"


def test_outra_empresa_nao_ve_as_mensagens(cliente, make_env):
    with make_env("B") as env:
        assert env["site.envio"].search_count(Filter.ilike("nome", "TESTE")) == 0
