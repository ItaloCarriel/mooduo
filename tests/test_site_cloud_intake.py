import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from mooduo.site_publico import cloud_intake as I


class TestIntake(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(I.router)
        self.client = TestClient(self.app, base_url="https://mooduo.com.br")
        self.ctx = patch.object(I, "_contexto", return_value=("x" * 48, "a" * 64))
        self.limit = patch.object(I, "_limite", return_value=True)
        self.ctx.start()
        self.limit.start()

    def tearDown(self):
        self.client.close()
        self.ctx.stop()
        self.limit.stop()

    def data(self, tipo="leads"):
        r = self.client.get("/contato/cloud/sessao/" + tipo)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertIn("HttpOnly", r.headers["set-cookie"])
        self.assertIn("Secure", r.headers["set-cookie"])
        self.assertNotIn("x" * 48, r.text)
        return {**r.json(), "aceite": "1", "nome": "Pessoa fictícia", "email": "teste@example.invalid",
                "empresa": "", "mensagem": "Mensagem de teste", **({"telefone": ""} if tipo == "leads" else {"assunto": "Teste"})}

    def post(self, dados, tipo="leads", origin="https://mooduo.com.br"):
        return self.client.post("/contato/cloud/" + tipo, data=dados, headers={"Origin": origin})

    def test_real_202_identificador_opaco_e_replay_mesma_chave(self):
        dados = self.data()
        rid = str(uuid4())
        enviados = []
        def aceitar(tipo, envio):
            enviados.append((tipo, envio))
            return rid
        with patch.object(I.cloud, "encaminhar", side_effect=aceitar):
            a = self.post(dados)
            b = self.post(dados)
        self.assertEqual(a.status_code, 202)
        self.assertEqual(a.json(), {"request_id": rid})
        self.assertEqual(b.json(), a.json())
        self.assertEqual(enviados[0], enviados[1])
        self.assertEqual(enviados[0][0], "leads")
        self.assertEqual(enviados[0][1]["consent_revision"], "a" * 64)
        self.assertNotIn("csrf", enviados[0][1])

    def test_ticket_chave_exclusiva_e_origem(self):
        lead = self.data()
        ticket = self.data("tickets")
        with patch.object(I.cloud, "encaminhar", return_value=str(uuid4())) as enviar:
            self.assertEqual(self.post(ticket, "tickets", "https://example.invalid").status_code, 403)
            self.assertEqual(self.post({**ticket, "csrf": lead["csrf"]}, "tickets").status_code, 422)
            self.assertEqual(self.post(ticket, "tickets").status_code, 202)
        self.assertEqual(enviar.call_count, 1)
        self.assertEqual(enviar.call_args.args[0], "tickets")

    def test_consentimento_e_segredo_nao_ecoado(self):
        dados = self.data()
        with patch.object(I.cloud, "encaminhar", side_effect=I.cloud.CloudSiteErro(503)) as enviar:
            self.assertEqual(self.post({**dados, "consent_revision": "b"*64}).status_code, 422)
            self.assertEqual(self.post({**dados, "aceite": "0"}).status_code, 422)
            r = self.post(dados)
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("request_id", r.json())
        self.assertNotIn("teste@example.invalid", r.text)
        self.assertEqual(enviar.call_count, 1)

    def test_limite_remoto_e_feature_flag(self):
        dados = self.data()
        with patch.object(I.cloud, "encaminhar", side_effect=I.cloud.CloudSiteErro(429, 30)):
            r = self.post(dados)
        self.assertEqual((r.status_code, r.headers["retry-after"]), (429, "30"))
        with patch.object(I, "_contexto", side_effect=I.cloud.CloudSiteErro(503)):
            self.assertEqual(self.post(dados).status_code, 503)
            self.assertEqual(self.client.get("/contato/cloud/sessao/leads").status_code, 503)
