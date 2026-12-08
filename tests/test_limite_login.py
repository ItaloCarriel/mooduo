"""Limite de tentativas de login (mooduo/web/limite_login.py) e IP do cliente atrás de proxy confiável."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from mooduo.web import limite_login as L


def _senha_admin():
    from mooduo import seed

    return getattr(seed, "ADMIN_PASSWORD", None) or seed.DEMO_PASSWORD


@pytest.fixture(autouse=True)
def _limpo(monkeypatch):
    for v in ("MOODUO_LOGIN_MAX_POR_USUARIO", "MOODUO_LOGIN_MAX_POR_IP", "MOODUO_LOGIN_JANELA_SEGUNDOS",
              "MOODUO_LOGIN_BLOQUEIO_SEGUNDOS", "MOODUO_PROXIES_CONFIAVEIS"):
        monkeypatch.delenv(v, raising=False)
    L.zerar()
    yield
    L.zerar()


def _req(socket_ip, cf=None):
    headers = {"cf-connecting-ip": cf} if cf is not None else {}
    return SimpleNamespace(client=SimpleNamespace(host=socket_ip), headers=headers)


# ------------------------------------------------------------------ IP do cliente
def test_sem_proxy_configurado_o_cabecalho_e_ignorado():
    assert L.ip_do_cliente(_req("172.18.0.5", cf="203.0.113.9")) == "172.18.0.5"


def test_proxy_confiavel_entrega_o_ip_do_cloudflare(monkeypatch):
    monkeypatch.setenv("MOODUO_PROXIES_CONFIAVEIS", "172.18.0.0/16, 10.0.0.2")
    assert L.ip_do_cliente(_req("172.18.0.5", cf="203.0.113.9")) == "203.0.113.9"
    assert L.ip_do_cliente(_req("10.0.0.2", cf="2001:db8::1")) == "2001:db8::1"


def test_de_fora_da_lista_o_cabecalho_nao_vale(monkeypatch):
    monkeypatch.setenv("MOODUO_PROXIES_CONFIAVEIS", "172.18.0.0/16")
    assert L.ip_do_cliente(_req("198.51.100.7", cf="203.0.113.9")) == "198.51.100.7"


def test_cabecalho_invalido_ou_ausente_cai_no_socket(monkeypatch):
    monkeypatch.setenv("MOODUO_PROXIES_CONFIAVEIS", "172.18.0.0/16,lixo")
    assert L.ip_do_cliente(_req("172.18.0.5", cf="nao-e-ip")) == "172.18.0.5"
    assert L.ip_do_cliente(_req("172.18.0.5")) == "172.18.0.5"


# ------------------------------------------------------------------ contadores
def test_bloqueia_o_usuario_apos_o_limite_e_libera_depois_do_bloqueio(monkeypatch):
    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_USUARIO", "3")
    for i in range(3):
        assert L.segundos_bloqueado("1.1.1.%d" % i, "Ana", agora=100) == 0
        L.registrar_falha("1.1.1.%d" % i, "Ana", agora=100 + i)
    assert 890 < L.segundos_bloqueado("9.9.9.9", "ana", agora=103) <= 901     # outro IP, mesmo usuário (sem caixa alta)
    assert L.segundos_bloqueado("9.9.9.9", "bruno", agora=103) == 0
    assert L.segundos_bloqueado("9.9.9.9", "ana", agora=100 + 2 + 900 + 1) == 0


def test_falhas_fora_da_janela_nao_contam(monkeypatch):
    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_USUARIO", "3")
    L.registrar_falha("1.1.1.1", "ana", agora=0)
    L.registrar_falha("1.1.1.1", "ana", agora=10)
    L.registrar_falha("1.1.1.1", "ana", agora=2000)       # as duas primeiras já saíram da janela de 900 s
    assert L.segundos_bloqueado("1.1.1.1", "ana", agora=2001) == 0


def test_bloqueia_o_ip_mesmo_trocando_de_usuario(monkeypatch):
    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_IP", "4")
    for i in range(4):
        L.registrar_falha("5.5.5.5", f"usuario{i}", agora=1)
    assert L.segundos_bloqueado("5.5.5.5", "outro", agora=2) > 0
    assert L.segundos_bloqueado("6.6.6.6", "outro", agora=2) == 0


def test_sucesso_zera_o_contador_do_usuario(monkeypatch):
    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_USUARIO", "3")
    L.registrar_falha("1.1.1.1", "ana", agora=1)
    L.registrar_falha("1.1.1.1", "ana", agora=2)
    L.registrar_sucesso("ana")
    L.registrar_falha("1.1.1.1", "ana", agora=3)
    assert L.segundos_bloqueado("1.1.1.1", "ana", agora=4) == 0


def test_zero_desliga_a_regra(monkeypatch):
    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_USUARIO", "0")
    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_IP", "0")
    for _ in range(100):
        L.registrar_falha("1.1.1.1", "ana", agora=1)
    assert L.segundos_bloqueado("1.1.1.1", "ana", agora=2) == 0


def test_mensagem_fala_em_minutos():
    assert "1 minuto " in L.mensagem(30)
    assert "15 minutos" in L.mensagem(900)


# ------------------------------------------------------------------ na tela de login
@pytest.fixture()
def cliente():
    from mooduo.web.app import app

    with TestClient(app, raise_server_exceptions=False, base_url="http://192.168.100.11:8180") as c:
        yield c


def test_login_bloqueado_apos_n_falhas_mesmo_com_a_senha_certa_e_libera(cliente, monkeypatch, caplog):
    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_USUARIO", "3")
    for _ in range(3):
        r = cliente.post("/login", data={"login": "admin", "senha": "errada-123"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login"
    with caplog.at_level(logging.WARNING):
        r = cliente.post("/login", data={"login": "admin", "senha": _senha_admin()}, follow_redirects=False)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0
    assert "Muitas tentativas" in r.text
    assert "errada-123" not in caplog.text and _senha_admin() not in caplog.text      # a senha nunca vai para o log
    assert "limite de tentativas" in caplog.text
    L.zerar()                                                                          # fim do bloqueio
    r = cliente.post("/login", data={"login": "admin", "senha": _senha_admin()}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"


def test_outro_usuario_nao_e_afetado_pelo_bloqueio_de_um(cliente, monkeypatch):
    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_USUARIO", "2")
    for _ in range(2):
        cliente.post("/login", data={"login": "alvo", "senha": "x"}, follow_redirects=False)
    r = cliente.post("/login", data={"login": "alvo", "senha": "x"}, follow_redirects=False)
    assert r.status_code == 429
    r = cliente.post("/login", data={"login": "admin", "senha": _senha_admin()}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"


def test_login_local_normal_continua_funcionando(cliente):
    for _ in range(3):                                   # alguns erros de digitação no limite padrão
        cliente.post("/login", data={"login": "admin", "senha": "errada"}, follow_redirects=False)
    r = cliente.post("/login", data={"login": "admin", "senha": _senha_admin()}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"


def test_cabecalho_cf_nao_escolhe_o_ip_quando_o_socket_nao_e_proxy_confiavel(monkeypatch):
    """O TestClient chega do socket 'testclient' (não é IP, logo não é proxy confiável): trocar o CF-Connecting-IP a
    cada tentativa não escapa do limite por IP."""
    from mooduo.web.app import app

    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_USUARIO", "0")
    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_IP", "2")
    monkeypatch.setenv("MOODUO_PROXIES_CONFIAVEIS", "172.18.0.0/16")
    with TestClient(app, raise_server_exceptions=False) as c:
        for n in (1, 2):
            c.post("/login", data={"login": "x", "senha": "y"}, headers={"CF-Connecting-IP": f"203.0.113.{n}"},
                   follow_redirects=False)
        r = c.post("/login", data={"login": "x", "senha": "y"}, headers={"CF-Connecting-IP": "203.0.113.3"},
                   follow_redirects=False)
        assert r.status_code == 429


def test_api_servicos_login_tambem_limita(cliente, monkeypatch):
    monkeypatch.setenv("MOODUO_LOGIN_MAX_POR_USUARIO", "2")
    for _ in range(2):
        assert cliente.post("/api/v1/servicos/login", json={"login": "admin", "senha": "x"}).status_code == 401
    r = cliente.post("/api/v1/servicos/login", json={"login": "admin", "senha": _senha_admin()})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
