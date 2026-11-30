"""Site: a mensagem do formulário vira cliente (core.parceiro) sem duplicar, e a tela de mensagens mostra o cliente.

Trazido do trabalho do módulo ``mooduo_site`` (branch claude/stoic-hypatia-97814b) para o ``mooduo_website``.
"""
import uuid

import pytest

from mooduo.addons.mooduo_website.cliente import cliente_do_envio
from mooduo.addons.mooduo_website.servico import (
    criar_site, publicar_pagina, registrar_envio, remover_site, site_da_empresa,
)
from mooduo.orm import Filter


def _ids(nos, tipo):
    for no in nos or []:
        if no.get("tipo") == tipo:
            yield no["id"]
        yield from _ids(no.get("filhos"), tipo)


@pytest.fixture
def site_c(make_env):
    with make_env("C", rollback=False) as env:
        remover_site(env)
        criar_site(env, "servicos")
        home = env["site.pagina"].search(Filter.eq("caminho", "/"), limit=1)
        bloco = next(_ids(home.rascunho, "formulario"))
        publicar_pagina(env, home)
        sub = site_da_empresa(env).subdominio
    yield {"bloco": bloco, "sub": sub}
    with make_env("C", rollback=False) as env:
        env.conn.execute("DELETE FROM sync_outbox WHERE event_type = 'site.pagina.publicada'")
        remover_site(env)


def _limpar_clientes(env, marca):
    # só os cadastros criados por este teste (nome com a marca única)
    env.conn.execute("DELETE FROM core_parceiro WHERE nome LIKE %s", (f"%{marca}%",))


def test_mensagem_com_email_cria_cliente_e_a_segunda_reaproveita(make_env, site_c):
    marca = uuid.uuid4().hex[:8]
    email = f"visita-{marca}@exemplo.com.br"
    with make_env("C") as env:
        site = site_da_empresa(env)
        e1 = registrar_envio(env, site, site_c["bloco"], f"Visitante {marca}", email.upper(), "Oi", "1.1.1.1")
        assert e1.parceiro_id, "a mensagem com e-mail vira cliente"
        cli = env["core.parceiro"].browse([e1.parceiro_id.id])
        assert cli.email == email and cli.nome == f"Visitante {marca}"
        e2 = registrar_envio(env, site, site_c["bloco"], f"Outro nome {marca}", email, "De novo", "1.1.1.2",
                             telefone="(92) 98888-7777")
        assert e2.parceiro_id.id == cli.id, "mesmo e-mail: não duplica o cliente"
        cli = env["core.parceiro"].browse([cli.id])
        assert cli.nome == f"Visitante {marca}", "nunca troca dado que já existe"
        assert cli.telefone == "92988887777", "completa o que estava vazio"


def test_telefone_acha_cliente_existente_com_ou_sem_ddi(make_env, site_c):
    marca = uuid.uuid4().hex[:8]
    with make_env("C") as env:
        antigo = env["core.parceiro"].create({"nome": f"Cliente antigo {marca}", "telefone": "+55 (92) 3333-4444"})
        site = site_da_empresa(env)
        envio = registrar_envio(env, site, site_c["bloco"], f"Novo {marca}", "", "Quero agendar", "1.1.1.3",
                                telefone="9233334444")
        assert envio.parceiro_id.id == antigo.id
        assert env["core.parceiro"].search_count(Filter.ilike("nome", f"%{marca}%")) == 1


def test_sem_email_e_sem_telefone_nao_cria_cliente(make_env, site_c):
    marca = uuid.uuid4().hex[:8]
    with make_env("C") as env:
        site = site_da_empresa(env)
        envio = registrar_envio(env, site, site_c["bloco"], f"Anônimo {marca}", "", "Oi", "1.1.1.4", telefone="123")
        assert not envio.parceiro_id
        assert env["core.parceiro"].search_count(Filter.ilike("nome", f"%{marca}%")) == 0
        assert cliente_do_envio(env, "X", "sem-arroba", "") is None


def test_falha_ao_ligar_cliente_nao_derruba_a_mensagem(make_env, site_c, monkeypatch):
    from mooduo.addons.mooduo_website import cliente as C

    def explode(*a, **k):
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(C, "cliente_do_envio", explode)
    with make_env("C") as env:
        site = site_da_empresa(env)
        envio = registrar_envio(env, site, site_c["bloco"], "TESTE falha", "a@b.com", "Oi", "1.1.1.5")
        assert envio.id and not envio.parceiro_id


def test_envio_publico_liga_cliente_e_tela_de_mensagens_mostra(make_env):
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    marca = uuid.uuid4().hex[:8]
    with make_env("A", rollback=False) as env:
        remover_site(env)
        criar_site(env, "servicos")
        home = env["site.pagina"].search(Filter.eq("caminho", "/"), limit=1)
        bloco = next(_ids(home.rascunho, "formulario"))
        publicar_pagina(env, home)
        sub = site_da_empresa(env).subdominio
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            r = c.post(f"/s/{sub}/envio/{bloco}",
                       data={"nome": f"Pelo site {marca}", "email": f"site-{marca}@exemplo.com", "mensagem": "Olá",
                             "telefone": "(92) 97777-1234"})
            assert r.status_code == 200, r.text
            with make_env("A") as env:
                envio = env["site.envio"].search(Filter.eq("nome", f"Pelo site {marca}"), limit=1)
                assert envio and envio.parceiro_id
                cli_id = envio.parceiro_id.id
                assert env["core.parceiro"].browse([cli_id]).telefone == "92977771234"
            c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            r = c.get("/site/envios")
            assert r.status_code == 200
            assert f"Pelo site {marca}" in r.text and f"/clientes/{cli_id}" in r.text
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM sync_outbox WHERE event_type = 'site.pagina.publicada'")
            remover_site(env)
            _limpar_clientes(env, marca)
