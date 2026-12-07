"""WhatsApp pela Cloud API oficial da Meta (módulo opcional mooduo_whatsapp). Todo HTTP é simulado: nada sai para a Meta."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import urllib.error

import pytest

from mooduo.orm import Filter

from mooduo.addons.mooduo_service import envio as EV
from mooduo.addons.mooduo_service import mensagens as MS
from mooduo.addons.mooduo_settings.models import set_values
from mooduo.addons.mooduo_whatsapp import cloud_api as CA
from mooduo.addons.mooduo_whatsapp import envio_wa as WA
from mooduo.addons.mooduo_whatsapp import webhook as WH


class Resposta:
    status = 200

    def __init__(self, corpo: dict | None = None):
        self._corpo = json.dumps(corpo if corpo is not None else {"messages": [{"id": "wamid.ABC"}]}).encode()

    def read(self):
        return self._corpo

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _erro_http(req, status, corpo: dict):
    return urllib.error.HTTPError(req.full_url, status, "erro", {}, io.BytesIO(json.dumps(corpo).encode()))


@pytest.fixture()
def central(monkeypatch):
    monkeypatch.setenv("MOODUO_WA_CENTRAL", "1")
    monkeypatch.delenv("MOODUO_WHATSAPP_ENVIO_REAL", raising=False)


def _mensagem(env, texto="Olá Rita, sua OS está pronta.", telefone="(69) 98888-7777", **extra):
    cli = env["core.parceiro"].create({"nome": "Rita Lima", "tipo_pessoa": "fisica", "eh_cliente": True,
                                       "telefone": telefone})
    tipo = env["svc.tipo"].search(Filter.TRUE, limit=1)
    ordem = env["svc.ordem"].create({"parceiro_id": cli.id, "cliente_nome": cli.nome, "defeito": "Teste",
                                     "atende": "nenhum", **({"tipo_id": tipo.id} if tipo else {})})
    return MS.criar_notificacao(env, ordem, texto, canal="whatsapp", **extra)


def _configurar(env):
    set_values(env, {"servicos.envio_whatsapp": True, "servicos.wa_phone_number_id": "111222333",
                     "servicos.wa_token": "TOKEN-DE-TESTE"})


# ------------------------------------------------------------------ adaptador
def test_payload_de_texto_e_de_modelo():
    assert CA.montar_texto("5569988887777", "Oi") == {
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": "5569988887777", "type": "text",
        "text": {"preview_url": False, "body": "Oi"}}
    m = CA.montar_modelo("5569988887777", "aviso_os", "pt_BR", ["Rita", "OS 10"])
    assert m["type"] == "template"
    assert m["template"]["name"] == "aviso_os" and m["template"]["language"] == {"code": "pt_BR"}
    assert m["template"]["components"] == [{"type": "body", "parameters": [
        {"type": "text", "text": "Rita"}, {"type": "text", "text": "OS 10"}]}]
    assert "components" not in CA.montar_modelo("55", "x", "pt_BR")["template"]


@pytest.mark.parametrize("entrada,saida", [
    ("(69) 98888-7777", "5569988887777"), ("6933334444", "556933334444"), ("+55 69 98888-7777", "5569988887777"),
])
def test_normalizacao_do_numero(entrada, saida):
    assert CA.normalizar_numero(entrada) == saida


@pytest.mark.parametrize("entrada", ["", "abc", "123"])
def test_numero_invalido(entrada):
    with pytest.raises(CA.WhatsAppErro) as e:
        CA.normalizar_numero(entrada)
    assert e.value.permanente


def test_versao_da_graph_api_configuravel():
    assert CA.normalizar_versao(None) == "v27.0" == CA.VERSAO_PADRAO
    assert CA.normalizar_versao("26.0") == "v26.0"
    with pytest.raises(CA.WhatsAppErro):
        CA.normalizar_versao("ultima")


def test_trava_de_envio_real_desligada_simula_sem_chamar_a_meta(monkeypatch):
    monkeypatch.delenv("MOODUO_WHATSAPP_ENVIO_REAL", raising=False)
    chamadas = []
    r = CA.chamar("111", "tok", CA.montar_texto("5569988887777", "Oi"), abrir=lambda *a, **k: chamadas.append(a))
    assert chamadas == [] and r["simulado"] and r["id"].startswith("teste-")


def test_trava_ligada_chama_a_graph_com_bearer(monkeypatch):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    vistos = []

    def abrir(req, timeout):
        vistos.append((req, timeout))
        return Resposta()

    r = CA.chamar("111222333", "tok-secreto", CA.montar_texto("5569988887777", "Oi"), versao="v27.0", abrir=abrir)
    req, timeout = vistos[0]
    assert req.full_url == "https://graph.facebook.com/v27.0/111222333/messages" and timeout == 15
    assert req.get_header("Authorization") == "Bearer tok-secreto"
    assert r == {"id": "wamid.ABC", "simulado": False}


@pytest.mark.parametrize("status,corpo,permanente,trecho", [
    (401, {"error": {"code": 190, "message": "Invalid OAuth access token"}}, True, "token"),
    (400, {"error": {"code": 132001, "message": "Template name does not exist"}}, True, "modelo"),
    (400, {"error": {"code": 131047, "message": "Re-engagement message"}}, True, "24 h"),
    (400, {"error": {"code": 100, "message": "Unsupported post request"}}, True, "parâmetro"),
    (429, {"error": {"code": 130429, "message": "Rate limit hit"}}, False, "esperar"),
    (500, {"error": {"code": 131000, "message": "Something went wrong"}}, False, "indisponível"),
    (503, {}, False, "indisponível"),
])
def test_erros_da_meta_viram_mensagem_em_portugues(monkeypatch, status, corpo, permanente, trecho):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")

    def abrir(req, timeout):
        raise _erro_http(req, status, corpo)

    with pytest.raises(CA.WhatsAppErro) as e:
        CA.chamar("111", "tok", CA.montar_texto("5569988887777", "Oi"), abrir=abrir)
    assert e.value.permanente is permanente
    assert trecho.lower() in str(e.value).lower()


def test_sem_conexao_e_passageiro(monkeypatch):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")

    def abrir(req, timeout):
        raise urllib.error.URLError("sem rede")

    with pytest.raises(CA.WhatsAppErro) as e:
        CA.chamar("111", "tok", CA.montar_texto("5569988887777", "Oi"), abrir=abrir)
    assert not e.value.permanente and "Sem conexão" in str(e.value)


# ------------------------------------------------------------------ fila do Serviços
def test_canais_ligados_com_os_campos_novos_e_travas(make_env, monkeypatch):
    with make_env("A") as env:
        _configurar(env)
        monkeypatch.delenv("MOODUO_WA_CENTRAL", raising=False)
        assert "whatsapp" not in EV.canais_ligados(env)                  # fora da central não envia
        monkeypatch.setenv("MOODUO_WA_CENTRAL", "1")
        assert EV.canais_ligados(env) == {"whatsapp"}
        env.conn.execute("UPDATE mooduo_module_state SET state = 'uninstalled' WHERE name = 'mooduo_whatsapp'")
        assert "whatsapp" not in EV.canais_ligados(env)                  # sem o módulo: só o link wa.me
        env.conn.execute("UPDATE mooduo_module_state SET state = 'installed' WHERE name = 'mooduo_whatsapp'")
        set_values(env, {"servicos.wa_phone_number_id": ""})
        assert "whatsapp" not in EV.canais_ligados(env)


def test_envio_simulado_na_fila_grava_id_de_teste(make_env, central):
    with make_env("A") as env:
        _configurar(env)
        n = _mensagem(env)
        env["wa.modelo"].create({"tipo": "*", "nome_meta": "aviso_os", "status_meta": "APPROVED"})
        chamadas = []
        EV.enviar_pendentes(env, limite=1000, abrir=lambda *a, **k: chamadas.append(a))
        n = env["svc.notificacao"].browse([n.id])
        wamid = env.conn.execute("SELECT wa_mensagem_id FROM svc_notificacao WHERE id = %s", (n.id,)).fetchone()[0]
        assert chamadas == [] and n.estado == "enviada" and wamid.startswith("teste-")


def test_fora_da_central_a_mensagem_fica_pendente_sem_gastar_tentativa(make_env, monkeypatch):
    monkeypatch.delenv("MOODUO_WA_CENTRAL", raising=False)
    with make_env("A") as env:
        _configurar(env)
        n = _mensagem(env)
        assert EV.enviar_pendentes(env, limite=1000) == {"enviadas": 0, "falhas": 0}
        assert not EV.enviar_uma(env, n, "https://erp.exemplo")
        n = env["svc.notificacao"].browse([n.id])
        assert n.estado == "pendente" and (n.tentativas or 0) == 0


def test_janela_de_24h_aberta_manda_texto(make_env, central, monkeypatch):
    from mooduo import clock
    from mooduo.uuid7 import uuid7

    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    with make_env("A") as env:
        _configurar(env)
        n = _mensagem(env)
        env.conn.execute("INSERT INTO wa_janela (id, company_id, numero, ultima_entrada_em) VALUES (%s, %s, %s, %s)",
                         (uuid7(), env.company_id, "5569988887777", clock.now()))
        vistos = []

        def abrir(req, timeout):
            vistos.append(json.loads(req.data))
            return Resposta()

        assert EV.enviar_uma(env, n, "", abrir=abrir)
        assert vistos[0]["type"] == "text" and vistos[0]["text"]["body"] == "Olá Rita, sua OS está pronta."


def test_modelo_nao_aprovado_nao_chama_a_meta(make_env, central, monkeypatch):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    with make_env("A") as env:
        _configurar(env)
        n = _mensagem(env)
        env["wa.modelo"].create({"tipo": "*", "nome_meta": "aviso_os", "status_meta": "PENDENTE"})
        chamadas = []
        EV.enviar_uma(env, n, "", abrir=lambda *a, **k: chamadas.append(a))
        n = env["svc.notificacao"].browse([n.id])
        assert chamadas == [] and n.estado == "pendente" and n.tentativas == 0 and "Sem modelo aprovado" in n.erro


# ------------------------------------------------------------------ webhook
def _assinar(corpo: bytes, segredo: str) -> str:
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def test_assinatura_do_webhook(monkeypatch):
    monkeypatch.setenv("MOODUO_WA_APP_SECRET", "segredo-de-teste")
    corpo = b'{"object":"whatsapp_business_account"}'
    assert WH.verificar_assinatura(corpo, _assinar(corpo, "segredo-de-teste"))
    assert not WH.verificar_assinatura(corpo, _assinar(corpo, "outro"))
    assert not WH.verificar_assinatura(corpo, None)
    assert not WH.verificar_assinatura(corpo + b" ", _assinar(corpo, "segredo-de-teste"))
    monkeypatch.delenv("MOODUO_WA_APP_SECRET")
    assert not WH.verificar_assinatura(corpo, _assinar(corpo, "segredo-de-teste"))   # sem segredo configurado: recusa


def test_verificacao_get(monkeypatch):
    monkeypatch.setenv("MOODUO_WA_VERIFY_TOKEN", "verifica-teste")
    assert WH.verificar_get("subscribe", "verifica-teste", "12345") == "12345"
    assert WH.verificar_get("subscribe", "errado", "12345") is None
    assert WH.verificar_get(None, "verifica-teste", "12345") is None


def _agora_ts() -> str:
    import time

    return str(int(time.time()))


def _payload_status(pnid, wamid, estado, ts=None):
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": pnid},
        "statuses": [{"id": wamid, "status": estado, "timestamp": ts or _agora_ts(), "recipient_id": "5569988887777"}]}}]}]}


def _payload_entrada(pnid, wamid, de="5569988887777"):
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": pnid},
        "messages": [{"from": de, "id": wamid, "timestamp": _agora_ts(), "type": "text", "text": {"body": "ok"}}]}}]}]}


def _processar_no_env(env, payload):
    """Processa usando o env do teste (mesma transação), resolvendo a empresa pelo número configurado."""
    from mooduo.addons.mooduo_settings.models import get_value

    def resolver(pnid):
        v = get_value(env, "servicos.wa_phone_number_id")
        return [env.company_id] if v and str(v) == pnid else []

    return _processar_com_env(env, payload, resolver)


def _processar_com_env(env, payload, resolver):
    import contextlib

    from mooduo import db

    @contextlib.contextmanager
    def mesmo_env(*a, **k):
        yield env

    orig_pool, orig_tx = db.pooled_env, db.env_transaction
    db.pooled_env, db.env_transaction = mesmo_env, mesmo_env
    try:
        return WH.processar(payload, resolver=resolver)
    finally:
        db.pooled_env, db.env_transaction = orig_pool, orig_tx


def test_status_atualiza_a_notificacao_de_forma_idempotente(make_env):
    with make_env("A") as env:
        _configurar(env)
        n = _mensagem(env)
        env.conn.execute("UPDATE svc_notificacao SET wa_mensagem_id = 'wamid.S1' WHERE id = %s", (n.id,))

        def estado():
            return env.conn.execute("SELECT entrega_estado FROM svc_notificacao WHERE id = %s", (n.id,)).fetchone()[0]

        r = _processar_no_env(env, _payload_status("111222333", "wamid.S1", "delivered"))
        assert r["gravados"] == 1 and estado() == "delivered"
        r = _processar_no_env(env, _payload_status("111222333", "wamid.S1", "delivered"))
        assert r["repetidos"] == 1                                              # mesmo evento de novo: ignorado
        _processar_no_env(env, _payload_status("111222333", "wamid.S1", "sent"))
        assert estado() == "delivered"                                          # atrasado não volta
        _processar_no_env(env, _payload_status("111222333", "wamid.S1", "read"))
        assert estado() == "read"


def test_entrada_do_cliente_abre_a_janela(make_env):
    with make_env("A") as env:
        _configurar(env)
        _processar_no_env(env, _payload_entrada("111222333", "wamid.E1"))
        assert WA.janela_aberta(env, "5569988887777")


def test_numero_desconhecido_fica_registrado(make_env):
    with make_env("A") as env:
        _configurar(env)
        r = _processar_no_env(env, _payload_status("999999", "wamid.X1", "sent"))
        assert r["sem_empresa"] == 1
        assert env.conn.execute("SELECT count(*) FROM wa_evento_entrada WHERE phone_number_id = '999999'"
                                ).fetchone()[0] == 0
        WH._marcar_sistema(env.conn)
        row = env.conn.execute("SELECT motivo FROM wa_evento_quarentena WHERE phone_number_id = '999999'").fetchone()
        assert row and "desconhecido" in row[0]


def test_status_de_modelo_atualiza_o_cadastro(make_env):
    with make_env("A") as env:
        _configurar(env)
        env["wa.modelo"].create({"tipo": "padrao", "nome_meta": "aviso_os", "status_meta": "PENDENTE"})
        payload = {"entry": [{"changes": [{"field": "message_template_status_update", "value": {
            "event": "APPROVED", "message_template_id": 1, "message_template_name": "aviso_os",
            "message_template_language": "pt_BR", "metadata": {"phone_number_id": "111222333"}}}]}]}
        _processar_no_env(env, payload)
        assert env.conn.execute("SELECT status_meta FROM wa_modelo WHERE nome_meta = 'aviso_os'").fetchone()[0] == "APPROVED"


# ------------------------------------------------------------------ rotas HTTP
@pytest.fixture(scope="module", autouse=True)
def _app_iniciado(database):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app):
        pass


def test_rotas_do_webhook(monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    monkeypatch.setenv("MOODUO_WA_VERIFY_TOKEN", "verifica-teste")
    monkeypatch.setenv("MOODUO_WA_APP_SECRET", "segredo-de-teste")
    monkeypatch.delenv("MOODUO_WA_CENTRAL", raising=False)
    with TestClient(app) as c:
        r = c.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "verifica-teste",
                                                "hub.challenge": "42"})
        assert r.status_code == 404                                              # fora da central
        monkeypatch.setenv("MOODUO_WA_CENTRAL", "1")
        r = c.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "verifica-teste",
                                                "hub.challenge": "42"})
        assert r.status_code == 200 and r.text == "42"
        r = c.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "42"})
        assert r.status_code == 403
        corpo = json.dumps({"object": "whatsapp_business_account", "entry": []}).encode()
        assert c.post("/webhooks/whatsapp", content=corpo).status_code == 403     # sem assinatura
        assert c.post("/webhooks/whatsapp", content=corpo,
                      headers={"X-Hub-Signature-256": _assinar(corpo, "errado")}).status_code == 403
        r = c.post("/webhooks/whatsapp", content=corpo, headers={"X-Hub-Signature-256": _assinar(corpo, "segredo-de-teste")})
        assert r.status_code == 200 and r.json()["ok"] is True
