"""Barra de sessão: ordem, disponibilidade de chat e imagem de perfil."""
from contextlib import nullcontext

import pytest
from fastapi.testclient import TestClient

from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W

PNG = bytes.fromhex("89504e470d0a1a0a")


@pytest.mark.parametrize(("celular", "chat", "foto"), [(False, True, True), (True, False, False)])
def test_ordem_da_barra_com_e_sem_chat_e_foto(monkeypatch, celular, chat, foto):
    fn = W.apps_visiveis

    def apps(ctx):
        demais = [x for x in fn(ctx) if x["key"] != "chat"]
        return demais + ([{"key": "chat", "href": "/chat", "menus": []}] if chat else [])

    def foto_fake(_ctx, *, apenas_existe=False):
        return foto if apenas_existe else PNG if foto else None

    monkeypatch.setattr(W, "apps_visiveis", apps)
    monkeypatch.setattr(W, "_foto_da_conta", foto_fake)
    with TestClient(W.app) as c:
        assert c.get("/conta/foto", follow_redirects=False).status_code == 303
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}, follow_redirects=False).status_code == 303
        c.cookies.set("o_cel", "1" if celular else "0")
        r = c.get("/produtos?debug=1")
        assert r.status_code == 200
        topo = r.text.split('<div class="o-systray">', 1)[1].split("</header>", 1)[0]
        esperado = ["o-debug-btn"] + (["o-topbar-chat"] if chat else []) + [
            "o-topbar-notify", 'id="sync-pill"', "o-dropdown o-company", 'aria-label="Conta de', "o-topbar-user-name",
        ]
        idx = [topo.index(x) for x in esperado]
        assert idx == sorted(idx)
        # produção: o Chat no topo é o menu de mensagens recentes (o-topbar-chat), não um link direto
        assert ('class="o-topbar-icon o-topbar-chat"' in topo) is chat
        assert ('src="/conta/foto"' in topo) is foto
        if not foto:
            assert 'class="o-avatar" aria-hidden="true"' in topo
        else:
            f = c.get("/conta/foto?usuario=qualquer")
            assert f.content == PNG and f.headers["content-type"] == "image/png"
            assert f.headers["cache-control"] == "private, no-store"


def test_foto_somente_do_proprio_parceiro_e_empresa(make_env, monkeypatch):
    from tests.msg_helpers import usuario

    with make_env("A", allowed="AB") as env:
        uid = usuario(env, "perfil.foto", env.company_id)
        outro = usuario(env, "perfil.sem-foto", env.company_id)
        p = env["core.parceiro"].create({"nome": "Pessoa com foto", "foto": PNG})
        env.conn.execute("UPDATE core_user SET parceiro_id=%s WHERE id=%s", (p.id, uid))
        monkeypatch.setattr(W, "env_of", lambda _ctx: nullcontext(env))
        ctx = {"user": {"id": uid}, "company_ids": [env.company_id]}
        assert W._foto_da_conta(ctx, apenas_existe=True) is True
        assert bytes(W._foto_da_conta(ctx)) == PNG
        assert W._foto_da_conta({**ctx, "user": {"id": outro}}) is None
        assert W._foto_da_conta({**ctx, "company_ids": []}) is None
