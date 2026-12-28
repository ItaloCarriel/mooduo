"""Contrato do atestado, exclusivamente com chave efêmera em teste."""
import hashlib
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mooduo.addons.mooduo_entrada import promocoes_brinde_atestado as A


@pytest.fixture
def caso_atestado(monkeypatch):
    chave = Ed25519PrivateKey.generate()
    pub = chave.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    monkeypatch.setenv(A._ENV_CHAVE, pub.hex())
    criado = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    e = {"id": uuid4(), "tentativa_id": uuid4(), "company_id": uuid4(), "uso_id": uuid4(),
         "operacao": "autorizacao", "criado_em": criado, **{k: "a"*64 for k in A._HASHES}}
    r = {k: e[k] for k in (*A._IDS[1:], *A._HASHES, "operacao")}
    r.update(execucao_id=e["id"], execucao_criada_em=criado, recebido_em=criado+timedelta(seconds=1),
             origem="worker_mtls_v1", chave_atestado_sha256=hashlib.sha256(pub).hexdigest(),
             status_http=503, estado_transporte="resposta", resposta=b"fixture 503",
             resposta_sha256=hashlib.sha256(b"fixture 503").hexdigest())
    r["assinatura"] = chave.sign(A._payload(r))
    return e, r, chave, criado+timedelta(minutes=1)


def test_atestado_nao_autoriza(caso_atestado):
    e, r, _, agora = caso_atestado
    ret = A.verificar_atestado(e, r, agora=agora)
    assert ret["atestado_worker_verificado"]
    assert not ret["evidencia_autorizacao"] and not ret["permite_consumir"]
    assert ret["status_http"] == 503
    assert "resposta" not in ret and "assinatura" not in ret
    # Conversão de fuso preserva a identidade UTC assinada.
    r["recebido_em"] = r["recebido_em"].astimezone(timezone(timedelta(hours=-4)))
    assert A.verificar_atestado(e, r, agora=agora) == ret


@pytest.mark.parametrize("campo", [*A._IDS, *A._HASHES, "operacao", "execucao_criada_em"])
def test_replay_ou_divergencia(caso_atestado, campo):
    e, r, _, agora = caso_atestado
    r[campo] = (uuid4() if campo in A._IDS else "b"*64 if campo in A._HASHES else
                "consulta" if campo == "operacao" else e["criado_em"]-timedelta(seconds=1))
    with pytest.raises(ValueError, match="não corresponde"):
        A.verificar_atestado(e, r, agora=agora)


def test_arquivo_status_e_horario_manipulados(caso_atestado):
    e, r, chave, agora = caso_atestado
    for alteracao in ({"status_http": 200}, {"recebido_em": agora},
                     {"resposta": b"outro", "resposta_sha256": hashlib.sha256(b"outro").hexdigest()}):
        with pytest.raises(ValueError, match="Assinatura"):
            A.verificar_atestado(e, {**r, **alteracao}, agora=agora)
    with pytest.raises(ValueError, match="Hash do corpo"):
        A.verificar_atestado(e, {**r, "resposta": b"outro"}, agora=agora)
    with pytest.raises(ValueError, match="horário"):
        A.verificar_atestado(e, {**r, "recebido_em": agora+timedelta(seconds=1)}, agora=agora)
    # Assinatura de outra mensagem/domínio não serve.
    with pytest.raises(ValueError, match="Assinatura"):
        A.verificar_atestado(e, {**r, "assinatura": chave.sign(b"outro dominio")}, agora=agora)
    with pytest.raises(ValueError, match="Origem"):
        A.verificar_atestado(e, {**r, "origem": "fixture_sintetica"}, agora=agora)


def test_chave_configurada_independente(caso_atestado, monkeypatch):
    e, r, _, agora = caso_atestado
    monkeypatch.delenv(A._ENV_CHAVE)
    with pytest.raises(ValueError, match="não configurada"):
        A.verificar_atestado(e, r, agora=agora)
    outra = Ed25519PrivateKey.generate()
    pub = outra.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    monkeypatch.setenv(A._ENV_CHAVE, pub.hex())
    with pytest.raises(ValueError, match="não reconhecida"):
        A.verificar_atestado(e, r, agora=agora)


@pytest.mark.parametrize("estado,status", [("timeout", None), ("falha", None), ("excedeu_limite", 200)])
def test_transporte_inconclusivo(caso_atestado, estado, status):
    e, r, chave, agora = caso_atestado
    r.update(estado_transporte=estado, status_http=status, resposta=None, resposta_sha256=None)
    r["assinatura"] = chave.sign(A._payload(r))
    resultado = A.verificar_atestado(e, r, agora=agora)
    assert resultado["estado_transporte"] == estado and not resultado["permite_consumir"]
    assert resultado["resposta_sha256"] is None
    with pytest.raises(ValueError, match="Corpo incompatível"):
        A.verificar_atestado(e, {**r, "resposta": b""}, agora=agora)


def test_limite_e_status(caso_atestado, monkeypatch):
    e, r, _, agora = caso_atestado
    monkeypatch.setattr(A.R, "_MAX_RESPOSTA", 2)
    with pytest.raises(ValueError, match="acima do limite"):
        A.verificar_atestado(e, r, agora=agora)
    with pytest.raises(ValueError, match="Status HTTP"):
        A.verificar_atestado(e, {**r, "status_http": True}, agora=agora)
