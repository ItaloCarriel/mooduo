"""Evolution independente da Meta, com HTTP capturado e banco isolado."""
import json
import urllib.error

import pytest

from mooduo.addons.mooduo_service import envio as EV
from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_whatsapp import credenciais as CR
from mooduo.addons.mooduo_whatsapp_evolution import envio as EVO
from tests.test_whatsapp_cloud import Resposta, _mensagem


def configurar(env):
    S.set_values(env, {"servicos.usar_evolution": True, "servicos.wa_url": "http://evolution:8080",
                       "servicos.wa_instancia": "empresa A", "servicos.wa_chave": "CHAVE-TESTE"})


def test_instalacao_independente_e_envio(make_env, monkeypatch):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    monkeypatch.delenv("MOODUO_WA_CENTRAL", raising=False)
    with make_env("A") as env:
        env.conn.execute("UPDATE mooduo_module_state SET state = 'uninstalled' WHERE name = 'mooduo_whatsapp'")
        env.conn.execute("DROP TABLE wa_credencial")
        configurar(env)
        n = _mensagem(env)
        chamadas = []

        def abrir(req, timeout):
            chamadas.append(req)
            assert timeout == 20
            assert req.full_url == "http://evolution:8080/message/sendText/empresa%20A"
            assert req.get_header("Apikey") == "CHAVE-TESTE"
            assert json.loads(req.data)["number"] == "5569988887777"
            return Resposta({"key": {"id": "EVO-1"}})

        assert EV.whatsapp_automatico_disponivel(env)
        assert EV.enviar_uma(env, n, "", abrir=abrir)
        assert len(chamadas) == 1
        assert n.estado == "enviada"


def test_chave_cifrada_troca_limpeza_e_empresa(make_env):
    with make_env("A", allowed="AB") as env:
        configurar(env)
        assert EVO.chave(env) == "CHAVE-TESTE"
        assert S.get_values_info(env, [CR.CHAVE_EVOLUTION])[CR.CHAVE_EVOLUTION]["value"] == "definido"
        assert env.conn.execute("SELECT count(*) FROM settings_value WHERE key = %s AND value IS NOT NULL",
                                (CR.CHAVE_EVOLUTION,)).fetchone()[0] == 0
        with S.for_company(env, env.conn.execute("SELECT id FROM core_company WHERE id <> %s LIMIT 1",
                                                (env.company_id,)).fetchone()[0]) as other:
            assert EVO.chave(other) is None
        S.set_values(env, {CR.CHAVE_EVOLUTION: "NOVA"})
        assert EVO.chave(env) == "NOVA"
        S.set_values(env, {CR.CHAVE_EVOLUTION: S.MANTER})
        assert EVO.chave(env) == "NOVA"
        S.set_values(env, {CR.CHAVE_EVOLUTION: None})
        assert EVO.chave(env) is None
        assert not EVO.configurado(env)


def test_sem_modulo_ou_configuracao_nao_cai_na_meta(make_env, monkeypatch):
    with make_env("A") as env:
        configurar(env)
        monkeypatch.setattr(EVO, "modulo_instalado", lambda conn: False)
        assert not EV.whatsapp_automatico_disponivel(env)
        n = _mensagem(env)
        assert not EV.enviar_uma(env, n, "")
        assert n.tentativas == 0


def test_trava_mantem_pendente(make_env, monkeypatch):
    monkeypatch.delenv("MOODUO_WHATSAPP_ENVIO_REAL", raising=False)
    with make_env("A") as env:
        configurar(env)
        n = _mensagem(env)
        assert not EV.enviar_uma(env, n, "")
        assert n.estado == "pendente" and n.tentativas == 0


@pytest.mark.parametrize("status, tentativas", [(401, 3), (429, 1), (500, 1)])
def test_erros_nao_expoem_resposta(make_env, monkeypatch, status, tentativas):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    with make_env("A") as env:
        configurar(env)
        n = _mensagem(env)

        def abrir(req, timeout):
            raise urllib.error.HTTPError(req.full_url, status, "segredo", {}, None)

        assert not EV.enviar_uma(env, n, "", abrir=abrir)
        assert n.estado == "pendente" and n.tentativas == tentativas
        assert "segredo" not in n.erro and "CHAVE-TESTE" not in n.erro


def test_sem_id_nao_marca_enviada(make_env, monkeypatch):
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    with make_env("A") as env:
        configurar(env)
        n = _mensagem(env)
        assert not EV.enviar_uma(env, n, "", abrir=lambda *a, **kw: Resposta({}))
        assert n.estado == "pendente"


def test_chave_legada_reaproveitada_sem_meta(make_env):
    from tests.test_whatsapp_revisao import _gravar_settings_direto

    with make_env("A") as env:
        env.conn.execute("DROP TABLE wa_credencial")
        _gravar_settings_direto(env, CR.CHAVE_EVOLUTION, "LEGADA")
        assert EVO.chave(env) == "LEGADA"
        assert EVO.chave(env) == "LEGADA"
        assert env.conn.execute("SELECT value FROM settings_value WHERE key = %s AND company_id = %s",
                                (CR.CHAVE_EVOLUTION, env.company_id)).fetchone()[0] is None


def test_desligado_por_padrao(make_env):
    with make_env("A") as env:
        assert not S.get_value(env, "servicos.usar_evolution")
        assert not EVO.configurado(env)



def test_app_webhook_e_listas_nativas(make_env, monkeypatch):
    import re
    from uuid import UUID

    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W
    from mooduo.web import evolution_web as web

    monkeypatch.delenv("MOODUO_WHATSAPP_ENVIO_REAL", raising=False)
    assert not next(a for a in W.apps_for(set()) if a["key"] == "whatsapp_evolution")["ready"]
    assert next(a for a in W.apps_for({"mooduo_whatsapp_evolution"}) if a["key"] == "whatsapp_evolution")["ready"]
    with make_env("A", rollback=False) as a:
        cid = a.company_id
    with make_env("B", rollback=False) as b:
        outra = b.company_id
    with TestClient(W.app) as cliente:
        cliente.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        cliente.post("/empresa", data={"company_id": str(cid)})
        assert 'href="/whatsapp-evolution"' in cliente.get("/").text
        assert "servicos.wa_chave" not in cliente.get("/configuracoes").text
        lista = cliente.get(web.BASE)
        assert lista.status_code == 200 and 'class="o-list"' in lista.text
        assert "data-searchview" in lista.text and web.BASE + "/conexao" in lista.text
        assert cliente.get(web.BASE + "/conexao").status_code == 200
        dados = {"servicos.wa_url": "https://evolution.example", "servicos.wa_instancia": "Teste ArtLayer",
                 "servicos.wa_chave": "segredo-evolution-teste"}
        assert cliente.post(web.BASE + "/conexao", data=dados, follow_redirects=False).status_code == 303
        assert "segredo-evolution-teste" not in cliente.get(web.BASE + "/conexao").text
        assert "Teste ArtLayer" in cliente.get(web.BASE, params={"q":"ArtLayer"}).text
        assert "Nenhuma conexão" in cliente.get(web.BASE, params={"q":"sem-correspondencia"}).text

        alvo = web.HOOK + "/" + str(cid)
        payload = {"instance":"Teste ArtLayer", "event":"messages.upsert",
                   "data":{"key":{"id":"id-sintetico", "fromMe":False, "remoteJid":"1@s.whatsapp.net"},
                           "message":{"conversation":"texto que não pode ir para o diagnóstico"}}}
        with TestClient(W.app) as remetente:
            assert remetente.post(alvo, json=payload).status_code == 404
            gerado = cliente.post(web.BASE + "/webhooks", data={"acao":"gerar"}, follow_redirects=False)
            assert gerado.status_code == 200 and gerado.headers["cache-control"] == "no-store"
            token = re.findall(r"<code>([A-Za-z0-9_-]{43})</code>", gerado.text)[0]
            hdr = {"X-Mooduo-Evolution-Token": token}
            assert remetente.post(alvo, json=payload, headers=hdr).status_code == 404
            assert token not in cliente.get(web.BASE + "/webhooks").text
            assert cliente.post(web.BASE + "/webhooks", data={"acao":"ativar"}, follow_redirects=False).status_code == 303
            assert remetente.post(web.HOOK + "/" + str(outra), json=payload, headers=hdr).status_code == 404
            assert remetente.post(alvo, json={**payload,"instance":"outra"}, headers=hdr).status_code == 400
            for _ in range(2):
                assert remetente.post(alvo, json=payload, headers=hdr).status_code == 204
            eventos = cliente.get(web.BASE + "/eventos", params={"f":"evolution", "q":"mensagem"})
            assert eventos.status_code == 200 and "texto que não pode" not in eventos.text
            ids = set(re.findall(r"/eventos/([0-9a-f-]{36})", eventos.text))
            assert len(ids) == 1
            registro = UUID(ids.pop())
            assert cliente.get(f"{web.BASE}/eventos/{registro}").status_code == 200
            cliente.post("/empresa", data={"company_id": str(outra)})
            assert cliente.get(f"{web.BASE}/eventos/{registro}").status_code == 404
            cliente.post("/empresa", data={"company_id": str(cid)})
            assert cliente.post(web.BASE + "/webhooks", data={"acao":"desativar"},
                                follow_redirects=False).status_code == 303
            assert remetente.post(alvo, json=payload, headers=hdr).status_code == 404

    with make_env("A", rollback=False) as a:
        a.conn.execute("DELETE FROM evo_webhook_evento WHERE company_id=%s",(cid,))
        a.conn.execute("DELETE FROM evo_webhook WHERE company_id=%s",(cid,))
        S.set_values(a, {"servicos.wa_url": None, "servicos.wa_instancia": None, "servicos.wa_chave": None})
