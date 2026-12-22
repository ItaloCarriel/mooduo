"""WhatsApp pela Evolution API: escolha do canal, envio, QR/estado e webhook. Todo HTTP é simulado."""

from __future__ import annotations

import io
import json
import urllib.error

import pytest

from mooduo.addons.mooduo_settings import models as _settings

from mooduo.addons.mooduo_whatsapp import evolution_api as EA
from mooduo.addons.mooduo_whatsapp import evolution_webhook as EW
from mooduo.addons.mooduo_whatsapp import envio_wa as WA
from mooduo.addons.mooduo_whatsapp.cloud_api import WhatsAppErro
from tests.test_whatsapp_cloud import _mensagem

set_values = lambda env, values: _settings.set_values(env, values)  # noqa: E731 — pelo módulo, p/ valer o gancho de segredos


class Resposta:
    status = 200

    def __init__(self, corpo: dict):
        self._corpo = json.dumps(corpo).encode()

    def read(self):
        return self._corpo

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _configurar_evolution(env):
    set_values(env, {"servicos.envio_whatsapp": True, "servicos.wa_provedor": "evolution",
                     "servicos.wa_url": "https://evolution.exemplo.com.br",
                     "servicos.wa_instancia": "loja-centro", "servicos.wa_evolution_numero": "(69) 98483-5850",
                     "servicos.wa_chave": "CHAVE-EVOLUTION-TESTE"})


# ------------------------------------------------------------------ cliente
def test_url_e_instancia_validadas():
    assert EA.normalizar_url("https://evo.exemplo.com.br/") == "https://evo.exemplo.com.br"
    assert EA.normalizar_url("http://localhost:8080") == "http://localhost:8080"
    with pytest.raises(WhatsAppErro):
        EA.normalizar_url("http://evo.exemplo.com.br")
    with pytest.raises(WhatsAppErro):
        EA.normalizar_instancia("loja centro")


def test_enviar_texto_chama_sendtext_com_apikey(monkeypatch):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    chamadas = []

    def abrir(req, timeout=None):
        chamadas.append(req)
        return Resposta({"key": {"id": "3EB0ABC"}})

    r = EA.enviar_texto("https://evo.exemplo.com.br", "segredo", "loja", "(69) 98888-7777", "Olá", abrir=abrir)
    assert r == {"id": "3EB0ABC", "simulado": False}
    req = chamadas[0]
    assert req.full_url == "https://evo.exemplo.com.br/message/sendText/loja"
    assert req.headers["Apikey"] == "segredo"
    assert json.loads(req.data) == {"number": "5569988887777", "text": "Olá"}


def test_envio_simulado_sem_trava(monkeypatch):
    monkeypatch.delenv("MOODUO_WHATSAPP_ENVIO_REAL", raising=False)
    r = EA.enviar_texto("https://evo.exemplo.com.br", "segredo", "loja", "69988887777", "Olá",
                        abrir=lambda *a, **k: (_ for _ in ()).throw(AssertionError("não pode abrir rede")))
    assert r["simulado"] and r["id"].startswith("teste-")


def test_conectar_cria_instancia_quando_nao_existe():
    urls = []

    def abrir(req, timeout=None):
        urls.append((req.method, req.full_url))
        if req.method == "GET" and len(urls) == 1:
            raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, io.BytesIO(b"{}"))
        if req.method == "POST":
            corpo = json.loads(req.data)
            assert corpo["integration"] == "WHATSAPP-BAILEYS" and corpo["qrcode"] is True
            return Resposta({"instance": {"instanceName": "loja"}, "qrcode": {"base64": "data:image/png;base64,QR"}})
        return Resposta({})

    r = EA.conectar("https://evo.exemplo.com.br", "segredo", "loja", abrir=abrir)
    assert r["base64"].endswith("QR")
    assert urls[0][0] == "GET" and urls[1][0] == "POST"


def test_estado_open_e_inexistente():
    r = EA.estado("https://evo.exemplo.com.br", "s", "loja",
                  abrir=lambda req, timeout=None: Resposta({"instance": {"state": "open"}}))
    assert r == "open"

    def nf(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, io.BytesIO(b"{}"))

    assert EA.estado("https://evo.exemplo.com.br", "s", "loja", abrir=nf) == "close"


# ------------------------------------------------------------------ canal no módulo
def test_provedor_padrao_meta_e_configurado_evolution(make_env):
    with make_env("A") as env:
        assert WA.provedor(env) == "meta"
        assert not WA.configurado(env)
        _configurar_evolution(env)
        assert WA.provedor(env) == "evolution"
        assert WA.configurado(env)


def test_envio_pela_evolution_sem_janela_nem_modelo(make_env, monkeypatch):
    with make_env("A") as env:
        monkeypatch.delenv("MOODUO_WHATSAPP_ENVIO_REAL", raising=False)
        _configurar_evolution(env)
        n = _mensagem(env)
        r = WA.enviar_notificacao(env, n, "Sua OS está pronta.")
        assert r["modo"] == "evolution" and r["simulado"]
        row = env.conn.execute("SELECT wa_mensagem_id FROM svc_notificacao WHERE id = %s", (n.id,)).fetchone()
        assert row[0] == r["id"]


def test_chave_evolution_guardada_cifrada_e_substituivel(make_env):
    with make_env("A") as env:
        from mooduo.addons.mooduo_whatsapp import credenciais as CR

        _configurar_evolution(env)
        assert CR.evolution_chave(env) == "CHAVE-EVOLUTION-TESTE"
        bruto = env.conn.execute(
            "SELECT valor_enc FROM wa_credencial_arquivo WHERE company_id = %s", (env.company_id,)).fetchone()[0]
        assert "CHAVE-EVOLUTION-TESTE" not in bruto
        set_values(env, {"servicos.wa_chave": "CHAVE-NOVA"})
        assert CR.evolution_chave(env) == "CHAVE-NOVA"


# ------------------------------------------------------------------ webhook
def _processar(env, payload, segredo):
    """Processa no env do teste (mesma transação), resolvendo a empresa pela instância configurada."""
    import contextlib

    from mooduo import db
    from mooduo.addons.mooduo_settings.models import get_value

    @contextlib.contextmanager
    def mesmo_env(*a, **k):
        yield env

    def resolver(instancia):
        v = get_value(env, "servicos.wa_instancia")
        return [env.company_id] if v and str(v) == instancia else []

    orig = db.pooled_env
    db.pooled_env = mesmo_env
    try:
        return EW.processar(payload, segredo, resolver=resolver)
    finally:
        db.pooled_env = orig


def _payload(texto="Oi, minha OS ficou pronta?", msg_id="MSG1", from_me=False, jid="5569988887777@s.whatsapp.net"):
    return {"event": "messages.upsert", "instance": "loja-centro",
            "data": {"key": {"id": msg_id, "fromMe": from_me, "remoteJid": jid},
                     "message": {"conversation": texto}}}


def test_webhook_mensagem_abre_janela_e_eh_idempotente(make_env):
    with make_env("A") as env:
        _configurar_evolution(env)
        r = _processar(env, _payload(), "CHAVE-EVOLUTION-TESTE")
        assert r == {"autorizado": True, "mensagens": 1}
        assert WA.janela_aberta(env, "5569988887777")
        assert _processar(env, _payload(), "CHAVE-EVOLUTION-TESTE") == {"autorizado": True, "repetidos": 1}


def test_webhook_segredo_errado_nao_grava(make_env):
    with make_env("A") as env:
        _configurar_evolution(env)
        assert _processar(env, _payload(), "errado") == {"autorizado": False}
        assert not WA.janela_aberta(env, "5569988887777")


def test_webhook_ignora_eco_e_grupo(make_env):
    with make_env("A") as env:
        _configurar_evolution(env)
        assert _processar(env, _payload(from_me=True), "CHAVE-EVOLUTION-TESTE")["ignorados"] == 1
        assert _processar(env, _payload(jid="120363@g.us"), "CHAVE-EVOLUTION-TESTE")["ignorados"] == 1
