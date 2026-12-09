"""2FA por TOTP: RFC 6238, ativação com QR, login em duas etapas, recuperação, obrigatoriedade para admin e limite."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.web import doisfatores as DF
from mooduo.web import limite_login as L
from mooduo.web import totp
from tests.qa_helpers import SENHA_QA, empresa_isolada  # noqa: F401  (fixture)

SEGREDO_RFC = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"      # "12345678901234567890" em base32 (RFC 6238, apêndice B)


# ------------------------------------------------------------------ TOTP puro
@pytest.mark.parametrize("t,esperado", [(59, "287082"), (1111111109, "081804"), (1111111111, "050471"),
                                        (1234567890, "005924"), (2000000000, "279037")])
def test_vetores_da_rfc_6238(t, esperado):
    assert totp.codigo(SEGREDO_RFC, t // 30) == esperado


def test_verificar_aceita_tolerancia_e_recusa_reuso_e_lixo():
    agora = 1234567890
    passo = agora // 30
    assert totp.verificar(SEGREDO_RFC, "005924", 0, agora) == passo
    assert totp.verificar(SEGREDO_RFC, "005924", passo, agora) is None                       # já usado
    assert totp.verificar(SEGREDO_RFC, totp.codigo(SEGREDO_RFC, passo - 1), 0, agora) == passo - 1   # relógio atrasado
    assert totp.verificar(SEGREDO_RFC, totp.codigo(SEGREDO_RFC, passo - 3), 0, agora) is None        # fora da tolerância
    assert totp.verificar(SEGREDO_RFC, "000000", 0, agora) is None
    assert totp.verificar(SEGREDO_RFC, "12345", 0, agora) is None
    assert totp.verificar(SEGREDO_RFC, "", 0, agora) is None


def test_uri_e_qr():
    s = totp.novo_segredo()
    u = totp.uri(s, "ana@x")
    assert u.startswith("otpauth://totp/Mooduo:ana%40x?secret=" + s) and "issuer=Mooduo" in u
    assert DF.qr_svg(u).startswith("<svg")


# ------------------------------------------------------------------ fluxo web
@pytest.fixture()
def app_cliente():
    from mooduo.web.app import app

    L.zerar()
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _segredo_do_banco(uid) -> str:
    with db.init_pool().connection() as conn:
        return DF._decifrar(conn.execute("SELECT segredo_cifrado FROM core_user_2fa WHERE user_id=%s", (uid,)).fetchone()[0])


def _entrar(c, ctx):
    return c.post("/login", data={"login": ctx.login, "senha": ctx.senha}, follow_redirects=False)


def _ativar(c, ctx):
    """Entra com a senha, ativa o 2FA pela tela e devolve (segredo, códigos de recuperação)."""
    assert _entrar(c, ctx).headers["location"] == "/"
    pag = c.get("/conta/seguranca/ativar")
    assert pag.status_code == 200 and "<svg" in pag.text and "Escaneie" in pag.text
    seg = _segredo_do_banco(ctx.user_id)
    assert totp.novo_segredo() != seg and seg.replace("=", "")[:4] in pag.text.replace(" ", "")
    r = c.post("/conta/seguranca/ativar", data={"codigo": totp.codigo(seg, totp.passo_atual())})
    assert r.status_code == 200 and "Guarde seus códigos" in r.text
    codigos = re.findall(r"<code>([a-z0-9]{5}-[a-z0-9]{5})</code>", r.text)
    assert len(codigos) == 10
    return seg, codigos


def test_ativar_logout_e_entrar_com_codigo(app_cliente, empresa_isolada):
    c, ctx = app_cliente, empresa_isolada
    seg, codigos = _ativar(c, ctx)
    c.post("/logout")
    r = _entrar(c, ctx)                                                   # senha certa não basta mais
    assert r.status_code == 303 and r.headers["location"] == "/login/2fa"
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"        # ainda sem sessão
    assert c.get("/login/2fa").status_code == 200
    # código errado
    r = c.post("/login/2fa", data={"codigo": "000000"}, follow_redirects=False)
    assert r.status_code == 400 and DF.ERRO_CODIGO_LOGIN in r.text and 'aria-invalid="true"' in r.text
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"
    # código válido (o seguinte, para não colidir com o que ativou)
    bom = totp.codigo(seg, totp.passo_atual() + 1)
    r = c.post("/login/2fa", data={"codigo": bom}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert c.get("/", follow_redirects=False).status_code == 200
    # o mesmo código não vale duas vezes
    c.post("/logout")
    _entrar(c, ctx)
    r = c.post("/login/2fa", data={"codigo": bom}, follow_redirects=False)
    assert r.status_code == 400
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"


def test_recuperacao_vale_uma_vez(app_cliente, empresa_isolada):
    c, ctx = app_cliente, empresa_isolada
    _seg, codigos = _ativar(c, ctx)
    c.post("/logout")
    _entrar(c, ctx)
    r = c.post("/login/2fa", data={"codigo": codigos[0].upper()}, follow_redirects=False)       # sem diferenciar caixa
    assert r.headers["location"] == "/"
    c.post("/logout")
    _entrar(c, ctx)
    r = c.post("/login/2fa", data={"codigo": codigos[0]}, follow_redirects=False)                # já gasto
    assert r.status_code == 400
    r = c.post("/login/2fa", data={"codigo": codigos[1].replace("-", "")}, follow_redirects=False)  # outro vale
    assert r.headers["location"] == "/"
    with db.init_pool().connection() as conn:
        assert DF.codigos_restantes(conn, ctx.user_id) == 8
        # nada em claro no banco
        hashes = [x[0] for x in conn.execute("SELECT codigo_hash FROM core_user_2fa_recuperacao WHERE user_id=%s",
                                             (ctx.user_id,))]
        assert codigos[2] not in hashes and all(len(h) == 64 for h in hashes)


def test_segredo_fica_cifrado_no_banco(app_cliente, empresa_isolada):
    c, ctx = app_cliente, empresa_isolada
    seg, _ = _ativar(c, ctx)
    with db.init_pool().connection() as conn:
        bruto = conn.execute("SELECT segredo_cifrado FROM core_user_2fa WHERE user_id=%s", (ctx.user_id,)).fetchone()[0]
    assert seg not in bruto and bruto.startswith("gAAAA")


def test_sem_pendencia_as_rotas_de_2fa_voltam_ao_login(app_cliente):
    assert app_cliente.get("/login/2fa", follow_redirects=False).headers["location"] == "/login"
    assert app_cliente.post("/login/2fa", data={"codigo": "123456"}, follow_redirects=False).headers["location"] == "/login"
    assert app_cliente.get("/login/2fa/ativar", follow_redirects=False).headers["location"] == "/login"
    assert app_cliente.get("/conta/seguranca", follow_redirects=False).headers["location"] == "/login"


def test_pendencia_expira(app_cliente, empresa_isolada, monkeypatch):
    c, ctx = app_cliente, empresa_isolada
    _ativar(c, ctx)
    c.post("/logout")
    _entrar(c, ctx)
    import time as _t

    real = _t.time
    monkeypatch.setattr(DF.time, "time", lambda: real() + DF.VALIDADE_PENDENTE + 5)
    assert c.get("/login/2fa", follow_redirects=False).headers["location"] == "/login"


def test_codigo_errado_conta_no_limite(app_cliente, empresa_isolada, monkeypatch):
    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_USUARIO", "3")
    c, ctx = app_cliente, empresa_isolada
    seg, _ = _ativar(c, ctx)
    c.post("/logout")
    _entrar(c, ctx)
    for _ in range(3):
        assert c.post("/login/2fa", data={"codigo": "111111"}, follow_redirects=False).status_code == 400
    r = c.post("/login/2fa", data={"codigo": totp.codigo(seg, totp.passo_atual() + 1)}, follow_redirects=False)
    assert r.status_code == 429 and "Muitas tentativas" in r.text and int(r.headers["Retry-After"]) > 0
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"


def test_ativacao_com_codigo_errado_nao_ativa(app_cliente, empresa_isolada):
    c, ctx = app_cliente, empresa_isolada
    assert _entrar(c, ctx).headers["location"] == "/"
    c.get("/conta/seguranca/ativar")
    seg = _segredo_do_banco(ctx.user_id)
    r = c.post("/conta/seguranca/ativar", data={"codigo": "000000"}, follow_redirects=False)
    assert r.status_code == 400 and DF.ERRO_CODIGO_ATIVAR in r.text and 'aria-invalid="true"' in r.text
    assert _segredo_do_banco(ctx.user_id) == seg and seg[:4] in r.text.replace(" ", "")     # a mesma chave continua
    with db.init_pool().connection() as conn:
        assert DF.ativo(conn, ctx.user_id) is False
    c.post("/logout")
    assert _entrar(c, ctx).headers["location"] == "/"                       # continua entrando só com a senha


def test_desativar_pede_senha_e_codigo(app_cliente, empresa_isolada):
    c, ctx = app_cliente, empresa_isolada
    seg, codigos = _ativar(c, ctx)
    r = c.post("/conta/seguranca/desativar", data={"senha": "errada", "codigo": codigos[0]}, follow_redirects=False)
    assert r.status_code == 400 and DF.ERRO_SENHA_CODIGO in r.text and 'id="f-erro2"' in r.text
    with db.init_pool().connection() as conn:
        assert DF.ativo(conn, ctx.user_id) is True and DF.codigos_restantes(conn, ctx.user_id) == 10
    r = c.post("/conta/seguranca/desativar", data={"senha": ctx.senha, "codigo": codigos[0]}, follow_redirects=False)
    assert r.status_code == 303
    with db.init_pool().connection() as conn:
        assert DF.ativo(conn, ctx.user_id) is False
    c.post("/logout")
    assert _entrar(c, ctx).headers["location"] == "/"


def test_novos_codigos_invalidam_os_antigos(app_cliente, empresa_isolada):
    c, ctx = app_cliente, empresa_isolada
    seg, antigos = _ativar(c, ctx)
    r = c.post("/conta/seguranca/codigos", data={"senha": ctx.senha, "codigo": antigos[0]})
    novos = re.findall(r"<code>([a-z0-9]{5}-[a-z0-9]{5})</code>", r.text)
    assert len(novos) == 10 and not set(novos) & set(antigos)
    c.post("/logout")
    _entrar(c, ctx)
    assert c.post("/login/2fa", data={"codigo": antigos[1]}, follow_redirects=False).status_code == 400
    assert c.post("/login/2fa", data={"codigo": novos[0]}, follow_redirects=False).headers["location"] == "/"


def test_pagina_minha_seguranca(app_cliente, empresa_isolada):
    c, ctx = app_cliente, empresa_isolada
    _entrar(c, ctx)
    assert 'o-badge-muted">Desativada' in c.get("/conta/seguranca").text
    _ativar(c, ctx)
    pag = c.get("/conta/seguranca").text
    assert 'o-badge-ok">Ativa' in pag and "Zona de risco" in pag and "o-btn-perigo" in pag and "window.confirm" in pag
    assert "Minha segurança" in c.get("/configuracoes").text                        # link na página Configurações Gerais


# ------------------------------------------------------------------ obrigatório para admin
def _tornar_admin(uid):
    with db.init_pool().connection() as conn:
        conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (uid,))


def test_admin_sem_2fa_e_levado_a_ativar_quando_obrigatorio(app_cliente, empresa_isolada, monkeypatch):
    monkeypatch.setenv("MOODUO_2FA_OBRIGATORIO_ADMIN", "1")
    c, ctx = app_cliente, empresa_isolada
    _tornar_admin(ctx.user_id)
    r = _entrar(c, ctx)
    assert r.status_code == 303 and r.headers["location"] == "/login/2fa/ativar"
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"         # sem 2FA não passa da porta
    assert c.get("/conta/seguranca", follow_redirects=False).headers["location"] == "/login"
    pag = c.get("/login/2fa/ativar")
    assert pag.status_code == 200 and "<svg" in pag.text and "exige" in pag.text
    # código errado: continua fora
    r = c.post("/login/2fa/ativar", data={"codigo": "000000"}, follow_redirects=False)
    assert r.status_code == 400 and DF.ERRO_CODIGO_ATIVAR in r.text and "exige" in r.text
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"
    seg = _segredo_do_banco(ctx.user_id)
    r = c.post("/login/2fa/ativar", data={"codigo": totp.codigo(seg, totp.passo_atual())})
    assert r.status_code == 200 and "Guarde seus códigos" in r.text
    assert c.get("/", follow_redirects=False).status_code == 200                       # agora está dentro
    # não dá para desativar enquanto for obrigatório
    r = c.post("/conta/seguranca/desativar", data={"senha": ctx.senha, "codigo": "x"}, follow_redirects=False)
    with db.init_pool().connection() as conn:
        assert DF.ativo(conn, ctx.user_id) is True
    assert "exige" in c.get("/conta/seguranca").text


def test_usuario_comum_nao_e_obrigado(app_cliente, empresa_isolada, monkeypatch):
    monkeypatch.setenv("MOODUO_2FA_OBRIGATORIO_ADMIN", "1")
    r = _entrar(app_cliente, empresa_isolada)
    assert r.headers["location"] == "/"


def test_admin_sem_a_variavel_continua_como_antes(app_cliente, empresa_isolada, monkeypatch):
    monkeypatch.delenv("MOODUO_2FA_OBRIGATORIO_ADMIN", raising=False)
    _tornar_admin(empresa_isolada.user_id)
    assert _entrar(app_cliente, empresa_isolada).headers["location"] == "/"


def test_reset_2fa_pela_linha_de_comando(app_cliente, empresa_isolada, capsys):
    from mooduo import cli

    c, ctx = app_cliente, empresa_isolada
    _ativar(c, ctx)
    c.post("/logout")
    assert cli.main(["reset-2fa", ctx.login]) == 0
    assert "desativada" in capsys.readouterr().out
    assert _entrar(c, ctx).headers["location"] == "/"
    assert cli.main(["reset-2fa", "nao-existe-xyz"]) == 1


def _input(html: str, ident: str) -> str:
    m = re.search(r'<input id="' + ident + r'"[^>]*>', html)
    assert m, ident
    return m.group(0)


def test_campos_que_aceitam_codigo_de_recuperacao_usam_teclado_de_texto(app_cliente, empresa_isolada):
    """A7: os códigos de recuperação têm letras; no celular o teclado numérico não deixa digitá-los."""
    c, ctx = app_cliente, empresa_isolada
    _seg, _cod = _ativar(c, ctx)
    pag = c.get("/conta/seguranca").text
    for ident in ("f-cod1", "f-cod2"):
        tag = _input(pag, ident)
        assert 'inputmode="text"' in tag and 'autocapitalize="none"' in tag and 'spellcheck="false"' in tag
        assert 'inputmode="numeric"' not in tag
    c.post("/logout")
    _entrar(c, ctx)
    tag = _input(c.get("/login/2fa").text, "f-codigo")
    assert 'inputmode="text"' in tag and 'autocorrect="off"' in tag and 'inputmode="numeric"' not in tag


def test_ativacao_mantem_teclado_numerico_com_pattern(app_cliente, empresa_isolada):
    c, ctx = app_cliente, empresa_isolada
    _entrar(c, ctx)
    pag = c.get("/conta/seguranca/ativar").text
    tag = _input(pag, "f-codigo")
    assert 'inputmode="numeric"' in tag and 'pattern="[0-9 ]{6,7}"' in tag
    assert "Copiar chave" in pag
