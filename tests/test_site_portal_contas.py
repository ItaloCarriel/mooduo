from __future__ import annotations

from uuid import uuid4
import re

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website import portal_contas as P
from mooduo.addons.mooduo_website.servico import criar_site, publicar_site, remover_site, site_da_empresa
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web.app import app

SENHA = "senha-teste-portal-longa"


def _contato(env, email):
    return env["core.parceiro"].create({"nome": "Cliente portal " + uuid4().hex, "email": email})


def test_convite_senha_revogacao_e_alteracao_do_contato(make_env):
    email = f"portal-{uuid4().hex}@example.test"
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        parceiro = _contato(env, email)
        assert P.identidade(env, site, conta_loja={"id": uuid4(), "email": email}) is None
        convite = P.convidar(env, site, parceiro.id)
        assert convite["email"] == email
        with pytest.raises(P.PortalErro):
            P.entrar(env, site, email, SENHA)
        token = P.aceitar(env, site, token=convite["token"], finalidade="convite", senha=SENHA)
        assert P.identidade(env, site, token=token)["parceiro_id"] == parceiro.id
        with pytest.raises(P.PortalErro):
            P.aceitar(env, site, token=convite["token"], finalidade="convite", senha=SENHA)
        reset = P.redefinir(env, site, email)
        with pytest.raises(P.PortalErro):
            P.aceitar(env, site, token=reset["token"], finalidade="convite", senha=SENHA)
        novo = P.aceitar(env, site, token=reset["token"], finalidade="redefinir", senha=SENHA + "2")
        assert P.identidade(env, site, token=token) is None
        with pytest.raises(P.PortalErro):
            P.entrar(env, site, email, SENHA)
        assert P.identidade(env, site, token=novo)
        parceiro.write({"email": f"mudou-{uuid4().hex}@example.test"})
        assert P.identidade(env, site, token=novo) is None
        assert P.revogar(env, site, parceiro.id)


def test_vinculo_de_checkout_exige_convite_e_id_exato(make_env):
    email = f"vinculo-{uuid4().hex}@example.test"
    with make_env("A") as env:
        site = site_da_empresa(env) or criar_site(env)
        parceiro = _contato(env, email)
        id_loja = uuid4()
        conta_esperada = {"id": id_loja, "email": email}
        assert P.identidade(env, site, conta_loja=conta_esperada) is None
        convite = P.convidar(env, site, parceiro.id)
        with pytest.raises(P.PortalErro):
            P.aceitar(env, site, token=convite["token"], finalidade="convite",
                     conta_loja={"id": id_loja, "email": "outro@example.test"})
        assert P.aceitar(env, site, token=convite["token"], finalidade="convite", conta_loja=conta_esperada) is None
        assert P.identidade(env, site, conta_loja=conta_esperada)["parceiro_id"] == parceiro.id
        assert P.identidade(env, site, conta_loja={"id": uuid4(), "email": email}) is None
        assert P.revogar(env, site, parceiro.id)
        assert P.identidade(env, site, conta_loja=conta_esperada) is None


def test_portal_publico_por_convite_csrf_logout_e_isolamento(make_env):
    email = f"teste-{uuid4().hex}@example.test"
    criados = []
    def preparar(sigla):
        with make_env(sigla, rollback=False) as env:
            site = site_da_empresa(env)
            if not site:
                site = criar_site(env)
                criados.append(sigla)
            publicar_site(env)
            if sigla == "A":
                convite = P.convidar(env, site, _contato(env, email).id)
            else:
                convite = None
            return f"/s/{site.subdominio}", convite

    try:
        a, convite = preparar("A")
        b, _ = preparar("B")
        c = TestClient(app)
        pagina = c.get(a + "/conta/convite")
        assert pagina.status_code == 200 and "private, no-store" in pagina.headers["Cache-Control"]
        csrf = re.search(r'name="csrf" value="([^"]+)"', pagina.text).group(1)
        dados = {"csrf": csrf, "token": convite["token"], "senha": SENHA}
        assert c.post(a + "/conta/convite", data={**dados,"csrf":"inválido"}).status_code == 403
        assert c.post(a + "/conta/convite", data=dados, headers={"Origin":"https://other.example"}).status_code == 403
        assert c.post(a + "/conta/convite", data=dados, follow_redirects=False).status_code == 303
        conta = c.get(a + "/conta")
        assert "Minha conta" in conta.text and "Sair" in conta.text
        assert "Área do cliente" in c.get(b + "/conta").text
        assert c.get("/", follow_redirects=False).status_code == 303
        csrf = re.search(r'name="csrf" value="([^"]+)"', conta.text).group(1)
        assert c.post(a + "/conta/sair", data={"csrf":csrf}, follow_redirects=False).headers["location"] == a + "/"
        assert "Área do cliente" in c.get(a + "/conta").text
    finally:
        for sigla in criados:
            with make_env(sigla, rollback=False) as env:
                remover_site(env)


def test_admin_convida_e_revoga_sem_envio_externo(make_env, monkeypatch):
    from mooduo.web import portal_web

    msg = []
    monkeypatch.setattr(portal_web, "_email_link",
                        lambda env, site, dados, finalidade: msg.append((dados, finalidade)))
    criado = False
    with make_env("A", rollback=False) as env:
        site = site_da_empresa(env)
        if not site:
            site = criar_site(env)
            criado = True
        publicar_site(env)
        cliente = _contato(env,f"admin-{uuid4().hex}@example.test").id
    dest = f"/site/portal/{cliente}"
    try:
        anonimo = TestClient(app)
        assert anonimo.post(dest + "/convite", follow_redirects=False).status_code == 303
        assert not msg
        with TestClient(app) as admin:
            admin.post("/login",data={"login":"admin","senha":ADMIN_PASSWORD})
            contato = admin.get(f"/clientes/{cliente}")
            assert contato.status_code == 200 and f'href="{dest}"' in contato.text
            ficha = admin.get(dest)
            assert ficha.status_code == 200 and "Conceder acesso ao portal" in ficha.text
            assert admin.post(dest+"/convite",follow_redirects=False).status_code == 303
            assert len(msg) == 1 and msg[0][1] == "convite"
            assert admin.post(dest+"/revogar",follow_redirects=False).status_code == 303
        with make_env("A") as env:
            with pytest.raises(P.PortalErro):
                P.aceitar(env,site_da_empresa(env),token=msg[0][0]["token"],finalidade="convite",senha=SENHA)
    finally:
        with make_env("A", rollback=False) as env:
            env["core.parceiro"].browse([cliente]).archive()
            if criado:
                remover_site(env)


@pytest.mark.parametrize("finalidade", ["convite", "redefinir"])
def test_email_portal_grava_na_fila_real_sem_smtp(make_env, monkeypatch, finalidade):
    from mooduo.addons.mooduo_email import servico
    from mooduo.orm import Filter
    from mooduo.web import portal_web, site_web

    monkeypatch.setattr(site_web, "origem_publica", lambda site: "https://portal.example.test")
    monkeypatch.setattr(servico, "enviar_uma", lambda *a, **kw: pytest.fail("Não usar SMTP"))
    with make_env("A") as env:
        agora = "fila-portal-" + uuid4().hex + "@example.test"
        portal_web._email_link(env, None, {"email": agora, "token": "amostra"}, finalidade)
        rec = env["email.mensagem"].search(Filter.eq("para", agora), limit=1)
        assert rec and rec.estado == "fila" and rec.categoria == "aviso" and not rec.marketing
        assert f"https://portal.example.test/conta/{finalidade}#amostra" in rec.corpo_texto
