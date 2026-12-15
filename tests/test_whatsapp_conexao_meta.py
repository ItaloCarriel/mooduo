"""A verificação da Meta é leitura, isolada por empresa e sem publicar credenciais."""

from __future__ import annotations

import io
import json
import urllib.error

from mooduo.addons.mooduo_whatsapp import conexao_meta as C


def test_consulta_envia_get_apenas_para_conta_meta_sem_token_na_url():
    def abrir(req, *, timeout):
        assert req.get_method() == "GET" and req.data is None
        assert req.full_url == "https://graph.facebook.com/v27.0/12345?fields=id%2Chealth_status"
        assert req.get_header("Authorization") == "Bearer token-falso"
        assert timeout == 8
        return io.BytesIO(json.dumps({"id": "12345", "health_status": {"can_send_message": "AVAILABLE"}}).encode())
    assert C.consultar_conta("12345", "token-falso", "27.0", abrir=abrir) == "conta_disponivel"


def test_insumo_invalido_nao_chama_meta():
    def proibido(*a, **kw):
        raise AssertionError("Não deve abrir conexão")
    for waba, token, versao in (("12/3", "token", "v27.0"), ("123", "", "v27.0"), ("123", "token", "ruim")):
        assert C.consultar_conta(waba, token, versao, abrir=proibido) == "incompleto"


def test_erro_meta_nao_devolve_dados_brutos():
    def erro(req, *, timeout):
        raise urllib.error.HTTPError(req.full_url, 403, "não divulgar", {}, io.BytesIO(b"token-falso; dados de terceiros"))
    assert C.consultar_conta("123", "token-falso", "v27.0", abrir=erro) == "recusado"


def test_conta_divergente_nao_confirma():
    def abrir(*a, **kw):
        return io.BytesIO(b'{"id":"999","health_status":{"can_send_message":"AVAILABLE"}}')
    assert C.consultar_conta("123", "token-falso", "v27.0", abrir=abrir) == "inconclusivo"


def test_instalacao_local_nao_le_token_nem_consulta(monkeypatch):
    monkeypatch.setattr(C.CA, "eh_central", lambda: False)
    assert C.diagnosticar(None) == "fora_central"


def test_tela_admin_testa_somente_com_post(monkeypatch):
    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    executou = []
    monkeypatch.setattr(C, "diagnosticar", lambda env: executou.append(env.company_id) or "conta_disponivel")
    url = "/configuracoes/whatsapp/conexao"
    with TestClient(app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}, follow_redirects=False).status_code == 303
        pagina = c.get(url)
        assert pagina.status_code == 200 and pagina.headers["cache-control"] == "no-store"
        assert "Verificar conta na Meta" in pagina.text and executou == []
        resposta = c.post(url)
        assert resposta.status_code == 200 and "Nenhuma mensagem foi enviada." in resposta.text and len(executou) == 1
