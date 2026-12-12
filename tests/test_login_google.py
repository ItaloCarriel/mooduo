"""Entrar com o Google: botão só com configuração, state anti-CSRF, ID token validado,
usuário existente entra, conta nova é criada, e-mail não verificado e domínio fora da
lista são recusados. As respostas do Google são simuladas (chave RSA do próprio teste)."""

from __future__ import annotations

import base64
import json
import time
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.web import limite_login as L
from mooduo.web import login_google as LG
from tests.qa_helpers import empresa_isolada  # noqa: F401  (fixture)

CLIENT_ID = "teste.apps.googleusercontent.com"
_CHAVE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OUTRA_CHAVE = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _b64(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).rstrip(b"=").decode()


def _jwks(chave=_CHAVE) -> dict:
    numeros = chave.public_key().public_numbers()
    return {"teste-1": {"kty": "RSA", "kid": "teste-1",
                        "n": _b64(numeros.n.to_bytes((numeros.n.bit_length() + 7) // 8, "big")),
                        "e": _b64(numeros.e.to_bytes(3, "big"))}}


def _id_token(email="pessoa@gmail.com", nome="Pessoa Teste", verificado=True, chave=_CHAVE, **extra) -> str:
    cabecalho = _b64(json.dumps({"alg": "RS256", "kid": "teste-1", "typ": "JWT"}).encode())
    claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": "1234567890",
              "exp": int(time.time()) + 600, "iat": int(time.time()),
              "email": email, "email_verified": verificado, "name": nome, **extra}
    corpo = _b64(json.dumps(claims).encode())
    assinatura = chave.sign(f"{cabecalho}.{corpo}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{cabecalho}.{corpo}.{_b64(assinatura)}"


@pytest.fixture()
def google(monkeypatch):
    """Configura o login Google e simula a troca do código; o teste escolhe o ID token."""
    monkeypatch.setenv("MOODUO_GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("MOODUO_GOOGLE_CLIENT_SECRET", "segredo-de-teste")
    monkeypatch.delenv("MOODUO_GOOGLE_DOMINIOS", raising=False)
    monkeypatch.delenv("MOODUO_GOOGLE_EMPRESA_ID", raising=False)
    monkeypatch.delenv("MOODUO_GOOGLE_REDIRECT_URI", raising=False)
    monkeypatch.setattr(LG, "_buscar_jwks", lambda: _jwks())
    caixa = {"token": _id_token()}
    monkeypatch.setattr(LG, "_trocar_codigo", lambda code, uri, cfg=None: caixa["token"])
    return caixa


@pytest.fixture()
def app_cliente():
    from mooduo.web.app import app

    L.zerar()
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _voltar_do_google(c, state=None):
    """Inicia o fluxo e simula o retorno do Google com o state certo (ou o passado)."""
    inicio = c.get("/login/google", follow_redirects=False)
    assert inicio.status_code == 303
    state_certo = parse_qs(urlparse(inicio.headers["location"]).query)["state"][0]
    return c.get("/login/google/callback",
                 params={"code": "codigo-de-teste", "state": state if state is not None else state_certo},
                 follow_redirects=False)


def _usuario(email):
    with db.init_pool().connection() as conn:
        return conn.execute(
            "SELECT id, nome, company_id, is_admin, ativo FROM core_user WHERE login=%s", (email,)).fetchone()


def test_sem_configuracao_botao_nao_aparece_e_rota_volta(app_cliente, monkeypatch):
    monkeypatch.delenv("MOODUO_GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("MOODUO_GOOGLE_CLIENT_SECRET", raising=False)
    pagina = app_cliente.get("/login")
    assert pagina.status_code == 200 and "Entrar com o Google" not in pagina.text
    r = app_cliente.get("/login/google", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_botao_aparece_e_inicio_manda_para_o_google(app_cliente, google):
    pagina = app_cliente.get("/login")
    assert "Entrar com o Google" in pagina.text and 'href="/login/google"' in pagina.text
    r = app_cliente.get("/login/google", follow_redirects=False)
    assert r.status_code == 303
    destino = urlparse(r.headers["location"])
    params = parse_qs(destino.query)
    assert destino.netloc == "accounts.google.com"
    assert params["client_id"] == [CLIENT_ID]
    assert params["response_type"] == ["code"]
    assert params["scope"] == ["openid email profile"]
    assert params["redirect_uri"][0].endswith("/login/google/callback")
    assert params["state"][0]


def test_usuario_existente_entra(app_cliente, google, empresa_isolada):
    from mooduo.security import hash_password

    email = f"existente-{uuid.uuid4().hex[:8]}@gmail.com"
    with db.init_pool().connection() as conn:
        with conn.transaction():
            uid = uuid.uuid4()
            conn.execute("INSERT INTO core_user (id, login, nome, password_hash, company_id) "
                         "VALUES (%s,%s,'Já Existia',%s,%s)",
                         (uid, email, hash_password("senha-qualquer-1"), empresa_isolada.id))
            conn.execute("INSERT INTO core_user_company (user_id, company_id) VALUES (%s,%s)",
                         (uid, empresa_isolada.id))
    google["token"] = _id_token(email=email, nome="Nome do Google")
    r = _voltar_do_google(app_cliente)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert app_cliente.get("/", follow_redirects=False).status_code == 200
    assert _usuario(email)[1] == "Já Existia"          # não sobrescreve o cadastro


def test_conta_nova_e_criada_e_entra(app_cliente, google, empresa_isolada, monkeypatch):
    monkeypatch.setenv("MOODUO_GOOGLE_EMPRESA_ID", str(empresa_isolada.id))
    email = f"nova-{uuid.uuid4().hex[:8]}@gmail.com"
    google["token"] = _id_token(email=email, nome="Conta Nova")
    assert _usuario(email) is None
    r = _voltar_do_google(app_cliente)
    assert r.status_code == 303 and r.headers["location"] == "/"
    criado = _usuario(email)
    assert criado is not None
    assert criado[1] == "Conta Nova" and criado[2] == empresa_isolada.id
    assert criado[3] is False and criado[4] is True    # não é admin, nasce ativo
    with db.init_pool().connection() as conn:
        vinculo = conn.execute("SELECT 1 FROM core_user_company WHERE user_id=%s AND company_id=%s",
                               (criado[0], empresa_isolada.id)).fetchone()
        parceiro = conn.execute("SELECT parceiro_id FROM core_user WHERE id=%s", (criado[0],)).fetchone()
    assert vinculo
    assert parceiro and parceiro[0]                    # cadastro automático criou o parceiro
    assert app_cliente.get("/", follow_redirects=False).status_code == 200


def test_email_nao_verificado_e_recusado(app_cliente, google, empresa_isolada, monkeypatch):
    monkeypatch.setenv("MOODUO_GOOGLE_EMPRESA_ID", str(empresa_isolada.id))
    email = f"semverificar-{uuid.uuid4().hex[:8]}@gmail.com"
    google["token"] = _id_token(email=email, verificado=False)
    r = _voltar_do_google(app_cliente)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert _usuario(email) is None
    assert app_cliente.get("/", follow_redirects=False).headers["location"] == "/login"


def test_state_invalido_e_recusado(app_cliente, google):
    r = _voltar_do_google(app_cliente, state="state-forjado")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert app_cliente.get("/", follow_redirects=False).headers["location"] == "/login"


def test_assinatura_invalida_e_recusada(app_cliente, google):
    google["token"] = _id_token(chave=_OUTRA_CHAVE)
    r = _voltar_do_google(app_cliente)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert app_cliente.get("/", follow_redirects=False).headers["location"] == "/login"


def test_dominio_fora_da_lista_nao_cria_conta(app_cliente, google, empresa_isolada, monkeypatch):
    monkeypatch.setenv("MOODUO_GOOGLE_EMPRESA_ID", str(empresa_isolada.id))
    monkeypatch.setenv("MOODUO_GOOGLE_DOMINIOS", "empresa.com.br")
    email = f"fora-{uuid.uuid4().hex[:8]}@gmail.com"
    google["token"] = _id_token(email=email)
    r = _voltar_do_google(app_cliente)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert _usuario(email) is None


def test_cancelamento_no_google_volta_com_mensagem(app_cliente, google):
    inicio = app_cliente.get("/login/google", follow_redirects=False)
    state = parse_qs(urlparse(inicio.headers["location"]).query)["state"][0]
    r = app_cliente.get("/login/google/callback", params={"error": "access_denied", "state": state},
                        follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert "cancelada" in app_cliente.get("/login").text


# ------------------------------------------------------------------ configuração na tela
import contextlib


@contextlib.contextmanager
def _configuracao_tela(make_env, valores):
    """Grava valores em Configurações › Site como a tela grava (parse + set_values) e apaga no fim."""
    from mooduo.addons.mooduo_settings import models as S

    def _limpar():
        with make_env("A", rollback=False) as env:
            env.conn.execute("DELETE FROM settings_value WHERE key LIKE 'acesso.google%'")

    _limpar()
    try:
        if valores:
            with make_env("A", rollback=False) as env:
                S.set_values(env, {k: S.definition(k).parse(v) for k, v in valores.items()})
        yield
    finally:
        _limpar()


def test_tela_habilita_com_credenciais_sem_ambiente(app_cliente, google, empresa_isolada, make_env, monkeypatch):
    monkeypatch.delenv("MOODUO_GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("MOODUO_GOOGLE_CLIENT_SECRET", raising=False)
    email = f"pela-tela-{uuid.uuid4().hex[:8]}@gmail.com"
    google["token"] = _id_token(email=email, nome="Pela Tela")
    valores = {"acesso.google_habilitado": "1", "acesso.google_client_id": CLIENT_ID,
               "acesso.google_client_secret": "segredo-da-tela",
               "acesso.google_empresa_id": str(empresa_isolada.id)}
    with _configuracao_tela(make_env, valores):
        pagina = app_cliente.get("/login")
        assert "Entrar com o Google" in pagina.text
        assert "segredo-da-tela" not in pagina.text
        r = _voltar_do_google(app_cliente)
        assert r.status_code == 303 and r.headers["location"] == "/"
        criado = _usuario(email)
        assert criado is not None and criado[2] == empresa_isolada.id   # empresa veio da tela


def test_desabilitado_na_tela_fecha_mesmo_com_ambiente(app_cliente, google, make_env):
    with _configuracao_tela(make_env, {"acesso.google_habilitado": ""}):   # interruptor desligado
        assert "Entrar com o Google" not in app_cliente.get("/login").text
        r = app_cliente.get("/login/google", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"


def test_tela_manda_e_ambiente_e_reserva(app_cliente, google, make_env):
    # Par da tela incompleto (só Client ID): vale o par do ambiente, sem misturar.
    with _configuracao_tela(make_env, {"acesso.google_client_id": "outro.apps.googleusercontent.com"}):
        r = app_cliente.get("/login/google", follow_redirects=False)
        assert parse_qs(urlparse(r.headers["location"]).query)["client_id"] == [CLIENT_ID]
    # Par da tela completo: manda ele, mesmo com o ambiente configurado.
    valores = {"acesso.google_client_id": "da-tela.apps.googleusercontent.com",
               "acesso.google_client_secret": "segredo-da-tela"}
    with _configuracao_tela(make_env, valores):
        r = app_cliente.get("/login/google", follow_redirects=False)
        assert parse_qs(urlparse(r.headers["location"]).query)["client_id"] == [
            "da-tela.apps.googleusercontent.com"]


def test_dominios_da_tela_recusam_conta_nova(app_cliente, google, empresa_isolada, make_env, monkeypatch):
    monkeypatch.delenv("MOODUO_GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("MOODUO_GOOGLE_CLIENT_SECRET", raising=False)
    email = f"fora-da-tela-{uuid.uuid4().hex[:8]}@gmail.com"
    google["token"] = _id_token(email=email)
    valores = {"acesso.google_client_id": CLIENT_ID, "acesso.google_client_secret": "segredo-da-tela",
               "acesso.google_empresa_id": str(empresa_isolada.id),
               "acesso.google_dominios": "empresa.com.br"}
    with _configuracao_tela(make_env, valores):
        r = _voltar_do_google(app_cliente)
        assert r.status_code == 303 and r.headers["location"] == "/login"
        assert _usuario(email) is None


def test_admin_salva_pela_tela_e_segredo_nao_volta(app_cliente, google, make_env, monkeypatch):
    from mooduo.seed import ADMIN_PASSWORD

    monkeypatch.delenv("MOODUO_GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("MOODUO_GOOGLE_CLIENT_SECRET", raising=False)
    with _configuracao_tela(make_env, {}):
        app_cliente.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        page = app_cliente.get("/configuracoes").text
        assert 'data-settings-section="site"' in page and "Habilitar login com Google" in page
        assert 'data-settings-section="acesso"' not in page
        chaves = ["acesso.google_habilitado", "acesso.google_client_id", "acesso.google_client_secret"]
        r = app_cliente.post("/configuracoes", data={
            "__keys": chaves, "acesso.google_habilitado": "1",
            "acesso.google_client_id": CLIENT_ID, "acesso.google_client_secret": "segredo-da-tela"})
        assert "Configurações salvas" in r.text
        page = app_cliente.get("/configuracoes").text
        assert CLIENT_ID in page and "definido" in page
        assert "segredo-da-tela" not in page                 # segredo nunca volta para a tela
        # Quem não é administrador não desliga nem altera.
        app_cliente.post("/login", data={"login": "ana", "senha": "mooduo"})
        r = app_cliente.post("/configuracoes", data={"__keys": ["acesso.google_habilitado"]})
        assert "Só administradores" in r.text
    assert "Entrar com o Google" not in app_cliente.get("/login").text   # limpeza do teste fechou de novo
