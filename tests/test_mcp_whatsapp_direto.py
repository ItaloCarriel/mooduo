"""Testes sintéticos: nenhuma chamada ao WhatsApp ou banco real."""
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_mcp import registro as R, whatsapp_mcp as W
from mooduo.orm.env import AccessError


def test_abrir_e_ler_conversa(monkeypatch):
    cid = uuid4()
    env = object()
    monkeypatch.setattr(W.EVO, "iniciar_numero", lambda e, n: cid if (e, n) == (env, "+5511999999999") else None)
    monkeypatch.setattr(W.EVO, "ficha", lambda e, i: {
        "id": str(i), "numero": "+5511999999999", "nome": "QA", "consentido": True,
        "bloqueado": False, "bloqueio": "", "mensagens": [{"corpo": "teste"}]})
    assert W.executar(env, "create", {"numero": "+5511999999999"})["id"] == str(cid)
    assert W.executar(env, "read", {"id": str(cid)})["mensagens"][0]["corpo"] == "teste"
    with pytest.raises(ValueError):
        W.executar(env, "create", {"numero": "123", "cliente_id": str(uuid4())})


def test_envio_revalida_conexao_em_cada_etapa(monkeypatch):
    estado = SimpleNamespace(autorizado=True, etapas=0)
    f = {"modelo": W.MODELO, "operacao": "write"}
    env = object()
    @contextmanager
    def fresh(**kwargs):
        yield env
    monkeypatch.setattr(W.db, "pooled_env", fresh)
    monkeypatch.setattr(R, "conexao_do_usuario", lambda e, c: estado.autorizado)
    monkeypatch.setattr(R, "ferramenta", lambda e, n: f)
    monkeypatch.setattr(R, "autorizada_conexao", lambda e, tool, c: estado.autorizado)
    def enviar(factory, conversa, nonce, corpo, *, consentimento):
        with factory():
            estado.etapas += 1
        estado.autorizado = False
        with factory():
            estado.etapas += 1
        return "aceito"
    monkeypatch.setattr(W.EVO, "_enviar", enviar)
    args = {"id": str(uuid4()), "nonce": str(uuid4()), "corpo": "teste", "consentimento": True}
    with pytest.raises(AccessError):
        W.enviar(uuid4(), uuid4(), uuid4(), "ferramenta", args)
    assert estado.etapas == 1


def test_esquema_de_envio_exige_nonce_e_consentimento():
    f = {"modelo": W.MODELO, "operacao": "write", "contrato": R.CONTRATOS[W.MODELO], "nome": "teste"}
    d = R.definicao(f)
    assert set(d["inputSchema"]["required"]) == {"id", "nonce", "corpo", "consentimento"}
    assert d["annotations"]["openWorldHint"] is True
