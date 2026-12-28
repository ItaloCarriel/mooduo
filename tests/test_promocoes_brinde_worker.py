"""Núcleo de transporte local; nenhum teste chama o worker mTLS habilitado."""
import hashlib
import ssl
from contextlib import contextmanager
from uuid import uuid4

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mooduo.addons.mooduo_entrada import promocoes_brinde_worker as W


def _req():
    url, envelope = "https://local.example.test/soap", b"<fixture/>"
    return {"url": url, "envelope": envelope, "acao": "urn:fixture",
            "execucao": {"requisicao_sha256": hashlib.sha256(envelope).hexdigest(),
                         "destino_sha256": hashlib.sha256(url.encode()).hexdigest()}}


@pytest.mark.parametrize("status", [200, 302, 429, 503])
def test_captura_original_sem_retry_redirecionamento(status):
    chamadas = []
    bruto = b"fixture\x00"
    def responder(req):
        chamadas.append(req)
        assert req.method == "POST" and req.content == b"<fixture/>"
        assert req.headers["Accept-Encoding"] == "identity"
        return httpx.Response(status, stream=httpx.ByteStream(bruto), headers={"Location": "/outro"})

    with httpx.Client(transport=httpx.MockTransport(responder), follow_redirects=True) as s:
        ret = W._capturar_sessao(s, **_req())
    assert len(chamadas) == 1
    assert ret == {"estado_transporte": "resposta", "status_http": status, "resposta": bruto,
                   "resposta_sha256": hashlib.sha256(bruto).hexdigest()}


@pytest.mark.parametrize("erro,estado", [(httpx.ReadTimeout, "timeout"), (httpx.ConnectError, "falha")])
def test_falha_sem_repeticao(erro, estado):
    chamadas = []
    def responder(req):
        chamadas.append(req)
        raise erro("fixture")
    with httpx.Client(transport=httpx.MockTransport(responder)) as s:
        ret = W._capturar_sessao(s, **_req())
    assert len(chamadas) == 1
    assert ret == {"estado_transporte": estado, "status_http": None, "resposta": None, "resposta_sha256": None}


def test_limite_e_hashes(monkeypatch):
    chamadas = []
    def responder(req):
        chamadas.append(req)
        return httpx.Response(200, stream=httpx.ByteStream(b"123456"))
    monkeypatch.setattr(W.R, "_MAX_RESPOSTA", 5)
    with httpx.Client(transport=httpx.MockTransport(responder)) as s:
        req = _req()
        ret = W._capturar_sessao(s, **req)
        assert ret["estado_transporte"] == "excedeu_limite" and ret["resposta"] is None
        req["envelope"] = b"outro"
        with pytest.raises(ValueError, match="compromisso"):
            W._capturar_sessao(s, **req)
        req = _req()
        req["url"] = "https://other.example.test/soap"
        with pytest.raises(ValueError, match="compromisso"):
            W._capturar_sessao(s, **req)
    assert len(chamadas) == 1


def test_tls_exige_verificacao():
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    W._conferir_tls(ctx)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with pytest.raises(ValueError, match="autenticação"):
        W._conferir_tls(ctx)


def test_worker_desligado_nao_abre_conexao(monkeypatch):
    monkeypatch.delenv(W._FLAG, raising=False)
    with pytest.raises(RuntimeError, match="desabilitado"):
        W.executar(None, empresa=uuid4(), autor=uuid4(), canal="vendas", referencia="teste", tentativa_id=uuid4())


def test_chave_privada_protegida_e_fingerprint(tmp_path, monkeypatch):
    chave = Ed25519PrivateKey.generate()
    raw = chave.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                              serialization.NoEncryption())
    public = chave.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    p = tmp_path/"efemera.key"
    p.write_bytes(raw); p.chmod(0o600)
    monkeypatch.setenv(W._FLAG, "1")
    monkeypatch.setenv(W._KEY_FILE, str(p))
    monkeypatch.setenv(W.A._ENV_CHAVE, public.hex())
    loaded, fp = W._credencial_worker()
    assert loaded.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw) == public
    assert fp == hashlib.sha256(public).hexdigest()
    p.chmod(0o644)
    with pytest.raises(RuntimeError, match="protegida"):
        W._credencial_worker()
    p.chmod(0o600)
    link = tmp_path/"link.key"
    link.symlink_to(p)
    monkeypatch.setenv(W._KEY_FILE, str(link))
    with pytest.raises(RuntimeError, match="protegida"):
        W._credencial_worker()
    monkeypatch.setenv(W._KEY_FILE, str(p))
    monkeypatch.setenv(W.A._ENV_CHAVE, "a"*64)
    with pytest.raises(RuntimeError, match="não corresponde"):
        W._credencial_worker()


def test_falha_commit_antes_rede(monkeypatch):
    """Não executar capture real nem produzir atestado nem com key fictícia."""
    sinais = []
    @contextmanager
    def lock(*a):
        yield
    @contextmanager
    def transacao(*a, **k):
        yield object()
        raise RuntimeError("falha commit sintetico")
    monkeypatch.setattr(W, "_credencial_worker", lambda: (None, ""))
    monkeypatch.setattr(W, "_travas_sessao", lock)
    monkeypatch.setattr(W.T, "_transacao_duravel", transacao)
    monkeypatch.setattr(W, "_preparar", lambda *a: (None, None, None, None, None))
    monkeypatch.setattr(W, "_capturar_mtls", lambda *a, **k: sinais.append("rede"))
    with pytest.raises(RuntimeError, match="falha commit"):
        W.executar(None, empresa=uuid4(), autor=uuid4(), canal="vendas", referencia="teste", tentativa_id=uuid4())
    assert sinais == []


def test_falha_de_captura_nao_reivindica_nem_assina(monkeypatch):
    sinais = []
    @contextmanager
    def lock(*a):
        yield
    @contextmanager
    def transacao(*a, **k):
        sinais.append("inicio")
        yield object()
        sinais.append("commit")
    def capturar(*a, **k):
        sinais.append("captura")
        raise RuntimeError("queda sintetica")
    monkeypatch.setattr(W, "_credencial_worker", lambda: (None, ""))
    monkeypatch.setattr(W, "_travas_sessao", lock)
    monkeypatch.setattr(W.T, "_transacao_duravel", transacao)
    monkeypatch.setattr(W, "_preparar", lambda *a: (None, None, None, None, None))
    monkeypatch.setattr(W, "_capturar_mtls", capturar)
    with pytest.raises(RuntimeError, match="queda"):
        W.executar(None, empresa=uuid4(), autor=uuid4(), canal="vendas", referencia="teste", tentativa_id=uuid4())
    assert sinais == ["inicio", "commit", "captura"]
