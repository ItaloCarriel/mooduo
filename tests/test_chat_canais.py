"""Chat interno, fase 1 (canais da equipe no módulo Mensagens): criação, privado só para membros (no serviço e na rota),
mensagem com menção, editar e apagar só pelo autor, isolamento entre empresas e o app que some com o chat desligado."""

from __future__ import annotations

import uuid

import pytest

from mooduo.addons.mooduo_mensagens import canais as CH
from mooduo.addons.mooduo_mensagens.acesso import MensagensErro
from mooduo.orm import AccessError
from tests.msg_helpers import como, usuario, voltar
from tests.qa_helpers import _admin, empresa_isolada, env_commit  # noqa: F401 — fixtures
from tests.qa_helpers import web_qa as _web_qa  # noqa: F401


def _ligar(env, valor=True):
    from mooduo.addons.mooduo_settings.models import set_company_values

    set_company_values(env, env.company_id, {CH.CHAVE: valor})


# ------------------------------------------------------------------ serviço
def test_criar_canal_e_mensagem_com_mencao(make_env):
    with make_env("A") as env:
        _ligar(env)
        ana = usuario(env, "chat.ana", env.company_id)
        bia = usuario(env, "chat.bia", env.company_id)
        env.conn.execute("UPDATE core_user SET nome = 'Ana Souza' WHERE id = %s", (ana,))
        env.conn.execute("UPDATE core_user SET nome = 'Beatriz Lima' WHERE id = %s", (bia,))
        a = como(env, ana)
        canal = CH.criar_canal(a, "  Vendas   balcão ", descricao="Avisos do balcão", membros=[bia])
        assert canal.nome == "Vendas balcão" and not canal.privado
        assert {m["usuario_id"] for m in CH.membros(a, canal.id)} == {ana, bia}           # quem cria entra
        with pytest.raises(MensagensErro, match="Já existe"):
            CH.criar_canal(a, "vendas BALCÃO")
        with pytest.raises(MensagensErro, match="nome"):
            CH.criar_canal(a, "   ")

        m = CH.postar(a, canal.id, "Oi @beatriz lima, o pedido chegou. @Ninguém")
        conv = CH.mensagens(a, canal.id)
        assert [x["corpo"] for x in conv["mensagens"]] == ["Oi @beatriz lima, o pedido chegou. @Ninguém"]
        assert conv["mensagens"][0]["mencionados"] == ["Beatriz Lima"] and conv["mensagens"][0]["autor"] == "Ana Souza"
        tipo, menc = env.conn.execute("SELECT tipo, mencionados FROM msg_mensagem WHERE id = %s", (m.id,)).fetchone()
        assert tipo == "chat" and menc == [bia]                                           # tabela de mensagens de sempre
        avisos = env.conn.execute("SELECT usuario_id FROM msg_notificacao WHERE mensagem_id = %s", (m.id,)).fetchall()
        assert [r[0] for r in avisos] == [bia]                                            # só quem foi mencionado
        assert CH.mensagens(como(env, bia), canal.id)["mensagens"][0]["eu_mencionado"]

        # ordem cronológica e paginação simples (as mais recentes primeiro)
        for i in range(3):
            CH.postar(a, canal.id, f"msg {i}")
        p0 = CH.mensagens(a, canal.id, por_pagina=2)
        assert [x["corpo"] for x in p0["mensagens"]] == ["msg 1", "msg 2"] and p0["tem_anteriores"]
        p1 = CH.mensagens(a, canal.id, pagina=1, por_pagina=2)
        assert [x["corpo"] for x in p1["mensagens"]][-1] == "msg 0" and p1["tem_anteriores"] is False

        assert [c["nome"] for c in CH.listar(a, "balc")] == ["Vendas balcão"]             # busca pelo nome
        assert CH.listar(a, "financeiro") == []
        voltar(env)


def test_privado_so_membro_ve(make_env):
    with make_env("A") as env:
        _ligar(env)
        dono = usuario(env, "chat.dono", env.company_id)
        membro = usuario(env, "chat.membro", env.company_id)
        fora = usuario(env, "chat.fora", env.company_id)
        d = como(env, dono)
        canal = CH.criar_canal(d, "Diretoria", privado=True, membros=[membro])
        CH.postar(d, canal.id, "Segredo da diretoria")
        publico = CH.criar_canal(d, "Geral")

        assert CH.mensagens(como(env, membro), canal.id)["mensagens"][0]["corpo"] == "Segredo da diretoria"
        f = como(env, fora)
        assert [c["nome"] for c in CH.listar(f)] == ["Geral"]                             # o privado nem aparece
        assert not f["msg.canal"].browse([canal.id])                                      # regra de registro
        for fn in (lambda: CH.mensagens(f, canal.id), lambda: CH.postar(f, canal.id, "oi"),
                   lambda: CH.entrar(f, canal.id), lambda: CH.membros(f, canal.id)):
            with pytest.raises(AccessError):
                fn()
        # menção a quem não é membro do privado não vale (nem avisa)
        env.conn.execute("UPDATE core_user SET nome = 'Fulano Fora' WHERE id = %s", (fora,))
        m = CH.postar(d, canal.id, "@Fulano Fora veja isto")
        assert env.conn.execute("SELECT mencionados FROM msg_mensagem WHERE id = %s", (m.id,)).fetchone()[0] == []

        # canal público: vê sem ser membro, mas precisa entrar para escrever
        assert CH.mensagens(f, publico.id)["mensagens"] == []
        with pytest.raises(MensagensErro, match="Entre no canal"):
            CH.postar(f, publico.id, "oi")
        CH.entrar(f, publico.id)
        CH.postar(f, publico.id, "cheguei")
        # só quem criou (ou o administrador) altera o canal e os membros
        with pytest.raises(AccessError, match="Só quem criou"):
            CH.salvar_canal(f, publico.id, nome="Geral 2")
        with pytest.raises(MensagensErro, match="não pode sair"):                         # o privado não fica sem dono
            CH.sair(d, canal.id)
        CH.salvar_canal(d, canal.id, nome="Diretoria", privado=True, membros=[])            # tira o membro
        with pytest.raises(AccessError):
            CH.mensagens(como(env, membro), canal.id)
        assert {m["usuario_id"] for m in CH.membros(d, canal.id)} == {dono}               # quem criou fica
        voltar(env)


def test_editar_e_apagar_so_pelo_autor(make_env):
    with make_env("A") as env:
        _ligar(env)
        autor = usuario(env, "chat.autor", env.company_id)
        outro = usuario(env, "chat.outro", env.company_id)
        env.conn.execute("UPDATE core_user SET nome = 'Outro Colega' WHERE id = %s", (outro,))
        a, o = como(env, autor), como(env, outro)
        canal = CH.criar_canal(a, "Oficina", membros=[outro])
        m = CH.postar(a, canal.id, "Peça chegou")
        with pytest.raises(AccessError, match="Só quem escreveu"):
            CH.editar_mensagem(o, m.id, "alterado por outro")
        with pytest.raises(AccessError, match="Só quem escreveu"):
            CH.apagar_mensagem(o, m.id)
        with pytest.raises(MensagensErro, match="vazia"):
            CH.editar_mensagem(a, m.id, "   ")
        outro_canal = CH.criar_canal(a, "Outro canal")
        with pytest.raises(AccessError, match="não encontrada"):                          # a rota confere o canal
            CH.apagar_mensagem(a, m.id, canal_id=outro_canal.id)

        CH.editar_mensagem(a, m.id, "Peça chegou, @Outro Colega")
        x = CH.mensagens(a, canal.id)["mensagens"][0]
        assert x["corpo"] == "Peça chegou, @Outro Colega" and x["editada_em"] and x["mencionados"] == ["Outro Colega"]
        assert env.conn.execute("SELECT count(*) FROM msg_notificacao WHERE mensagem_id = %s", (m.id,)).fetchone()[0] == 1
        CH.editar_mensagem(a, m.id, "Peça chegou, @Outro Colega!")                       # a mesma menção não avisa de novo
        assert env.conn.execute("SELECT count(*) FROM msg_notificacao WHERE mensagem_id = %s", (m.id,)).fetchone()[0] == 1

        CH.editar_mensagem(a, m.id, "Peça chegou.")                                       # tirou a menção: aviso cancelado
        assert env.conn.execute("SELECT estado FROM msg_notificacao WHERE mensagem_id = %s", (m.id,)).fetchone()[0] == "cancelada"
        CH.editar_mensagem(a, m.id, "Peça chegou, @Outro Colega!")

        CH.apagar_mensagem(a, m.id)
        assert CH.mensagens(a, canal.id)["mensagens"] == []
        apagada, corpo = env.conn.execute("SELECT apagada_em, corpo FROM msg_mensagem WHERE id = %s", (m.id,)).fetchone()
        assert apagada is not None and corpo == "Peça chegou, @Outro Colega!"             # marcada, não apagada do banco
        with pytest.raises(MensagensErro, match="já foi apagada"):
            CH.editar_mensagem(a, m.id, "de novo")
        geral = CH.criar_canal(a, "Geral oficina")                                       # quem criou e saiu não volta
        CH.sair(a, geral.id)
        CH.salvar_canal(a, geral.id, nome="Geral oficina", descricao="nova")
        assert autor not in {x["usuario_id"] for x in CH.membros(a, geral.id)}
        m2 = CH.postar(o, canal.id, "minha")
        CH.sair(o, canal.id)
        with pytest.raises(MensagensErro, match="Entre no canal"):                         # saiu: não mexe mais
            CH.editar_mensagem(o, m2.id, "mudei")
        voltar(env)


def test_mencao_com_pontuacao_e_nomes_iguais():
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    gente = [{"id": a, "nome": "Ana", "login": "ana"}, {"id": b, "nome": "Ana Souza", "login": "asouza"},
             {"id": c, "nome": "Ana", "login": "ana2"}]
    assert CH.resolver_mencoes("Fala com a @Ana.", gente) == [a, c]                       # mesmo nome: as duas
    assert CH.resolver_mencoes("@ana2, veja", gente) == [c]
    assert CH.resolver_mencoes("@Ana Souza veja", gente) == [b]                           # o nome maior ganha
    assert CH.resolver_mencoes("escreva para ana@empresa.com", gente) == []
    assert CH.resolver_mencoes("o e-mail é contato@ana, confere", gente) == []


def test_isolamento_entre_empresas(make_env, companies):
    with make_env("A", allowed="AB") as env:
        _ligar(env)
        uid_a = usuario(env, "chat.emp.a", env.company_id)
        canal = CH.criar_canal(como(env, uid_a), "Só da A")
        CH.postar(como(env, uid_a), canal.id, "Assunto da A")
        b = como(env, None, [companies["B"]])                                             # só a empresa B
        _ligar(b)
        assert all(c["nome"] != "Só da A" for c in CH.listar(b))
        with pytest.raises(AccessError):
            CH.mensagens(b, canal.id)
        assert b.conn.execute("SELECT count(*) FROM msg_canal WHERE id = %s", (canal.id,)).fetchone()[0] == 0     # RLS
        assert b.conn.execute("SELECT count(*) FROM msg_mensagem WHERE corpo = 'Assunto da A'").fetchone()[0] == 0
        da_b = CH.criar_canal(b, "Só da A")                                               # nome livre na outra empresa
        # quem vê as duas empresas só usa o chat da empresa ativa
        voltar(env)
        assert [c["id"] for c in CH.listar(env)] == [canal.id]
        with pytest.raises(AccessError, match="outra empresa"):
            CH.mensagens(env, da_b.id)
        voltar(env)


def test_desligado_recusa(make_env):
    with make_env("A") as env:
        assert CH.chat_ligado(env) is False                                               # desligado por padrão
        with pytest.raises(AccessError, match="não está ligado"):
            CH.criar_canal(env, "Qualquer")
        with pytest.raises(AccessError, match="não está ligado"):
            CH.listar(env)


# ------------------------------------------------------------------ telas (HTTP)
@pytest.fixture()
def web_qa(_web_qa):
    from mooduo.addons.mooduo_settings import acesso_padrao as AP

    adm = _admin()
    try:
        AP.grupos_padrao_para_novo_usuario(adm, _web_qa.empresa.user_id)
    finally:
        adm.close()
    return _web_qa


def _ligar_http(cid, valor=True):
    with env_commit(cid) as env:
        _ligar(env, valor)


def _logar(login):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    c = TestClient(app)
    c.__enter__()
    r = c.post("/login", data={"login": login, "senha": "seg123456"}, follow_redirects=False)
    assert r.status_code == 303, "login falhou"
    return c


def _limpar_usuarios(ids):
    adm = _admin()
    try:
        adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id = ANY(%s)", (list(ids),))
    finally:
        adm.close()


def test_app_some_com_chat_desligado(web_qa):
    cid = web_qa.empresa.id
    assert 'href="/chat"' not in web_qa.get("/").text
    assert web_qa.get("/chat").status_code == 404
    assert web_qa.get("/chat/novo").status_code == 404
    _ligar_http(cid)
    assert 'href="/chat"' in web_qa.get("/").text
    r = web_qa.get("/chat")
    assert r.status_code == 200 and "Novo canal" in r.text
    _ligar_http(cid, False)
    assert web_qa.get("/chat").status_code == 404 and 'href="/chat"' not in web_qa.get("/").text


def test_rota_do_canal_privado_so_para_membros(web_qa):
    cid = web_qa.empresa.id
    _ligar_http(cid)
    with env_commit(cid) as env:
        fora = usuario(env, f"fora{uuid.uuid4().hex[:6]}", cid)
        login_fora = env.conn.execute("SELECT login FROM core_user WHERE id = %s", (fora,)).fetchone()[0]
    try:
        r = web_qa.post("/chat/novo", data={"nome": "Gerência", "descricao": "Só a gerência", "privado": "1"},
                        follow_redirects=False)
        url = r.headers.get("location", "")
        assert r.status_code == 303 and uuid.UUID(url.removeprefix("/chat/"))             # foi para o canal criado
        r = web_qa.post(f"{url}/mensagens", data={"corpo": "Meta do mês: segredo"}, follow_redirects=False)
        assert r.status_code == 303
        pagina = web_qa.get(url)
        assert pagina.status_code == 200 and "Meta do mês: segredo" in pagina.text and "Privado" in pagina.text

        c = _logar(login_fora)
        try:
            r = c.get(url)
            assert r.status_code == 404 and "segredo" not in r.text                      # não-membro: rota não existe
            assert "Gerência" not in c.get("/chat").text
            r = c.post(f"{url}/mensagens", data={"corpo": "invasão"}, follow_redirects=False)
            assert r.status_code == 303
            assert c.post(f"{url}/entrar", follow_redirects=False).status_code == 303
            assert c.get(f"{url}/editar").status_code == 404
            with env_commit(cid) as env:
                assert env.conn.execute("SELECT count(*) FROM msg_mensagem WHERE corpo = 'invasão'").fetchone()[0] == 0
            assert c.get(url).status_code == 404                                          # "entrar" não abriu o privado
        finally:
            c.__exit__(None, None, None)
        assert "Gerência" in web_qa.get("/chat?q=ger").text and "Gerência" not in web_qa.get("/chat?q=xyz").text
    finally:
        _limpar_usuarios([fora])
