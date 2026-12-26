import httpx
import unittest
import uuid
from unittest.mock import patch
from mooduo.site_publico.cloud_conteudo import (CloudSiteErro, buscar_publicacao, encaminhar, validar_publicacao)
import os
import json
class Tests(unittest.TestCase):
    def setUp(self):
        self.doc={"schema_version":1,"revision":1,"published_at":"2026-12-26T16:00:00Z","document":{"empresa":{"razao_social":"Empresa teste","nome_fantasia":"","cnpj":"","descricao":"","endereco":""},"contatos":[],"planos":[],"condicoes":[],"representantes":[],"secoes":[],"blog":[],"treinamentos":[],"suporte":{"titulo":"","texto":"","email":"","telefone":""}}}
        self.payload={"idempotency_key":str(uuid.uuid4()),"consent_revision":"a"*64,"nome":"Teste","email":"teste@example.invalid","empresa":"","mensagem":"Teste","telefone":""}
    def test_publicacao(self):
        def responder(req):
            self.assertEqual(str(req.url),"https://cloud.mooduo.com.br/internal/site/v1/publicacao")
            self.assertEqual(req.headers["Authorization"],"Bearer "+ "a"*32)
            return httpx.Response(200,json=self.doc,headers={"ETag":('"' + 'c'*64 + '"')})
        with patch("mooduo.site_publico.cloud_conteudo._token",return_value="a"*32):
            self.assertEqual(buscar_publicacao(transport=httpx.MockTransport(responder)),(self.doc,('"' + 'c'*64 + '"')))
    def test_304(self):
        with patch("mooduo.site_publico.cloud_conteudo._token",return_value="a"*32):
            self.assertEqual(buscar_publicacao(etag=('"' + 'c'*64 + '"'),transport=httpx.MockTransport(lambda r:httpx.Response(304))),(None,('"' + 'c'*64 + '"')))
    def test_injecao_campo(self):
        self.doc["document"]["empresa"]["token"]="proibido"
        with self.assertRaises(ValueError): validar_publicacao(self.doc)
    def test_429(self):
        with patch("mooduo.site_publico.cloud_conteudo._token",return_value="a"*32):
            with self.assertRaises(CloudSiteErro) as e:
                encaminhar("leads",self.payload,transport=httpx.MockTransport(lambda r:httpx.Response(429,headers={"Retry-After":"30"})))
        self.assertEqual((e.exception.status,e.exception.retry_after),(429,30))
    def test_lead(self):
        with patch("mooduo.site_publico.cloud_conteudo._token",return_value="b"*32):
            def responder(req):
                self.assertEqual(req.url.path,"/internal/site/v1/leads")
                self.assertEqual(req.method,"POST")
                self.assertEqual(req.headers["Authorization"],"Bearer "+ "b"*32)
                self.assertEqual(json.loads(req.content),self.payload)
                return httpx.Response(202,json={"request_id":"d5a20299-ec28-4fdc-a7ed-26a8a78d6dfa"})
            self.assertEqual(encaminhar("leads",self.payload,transport=httpx.MockTransport(responder)), "d5a20299-ec28-4fdc-a7ed-26a8a78d6dfa")
    def test_redirecionamento(self):
        with patch("mooduo.site_publico.cloud_conteudo._token",return_value="a"*32):
            with self.assertRaises(CloudSiteErro):
                buscar_publicacao(transport=httpx.MockTransport(lambda r:httpx.Response(302,headers={"Location":"https://malicious.invalid"})))
    def test_publicacao_nao_publicada(self):
        with patch("mooduo.site_publico.cloud_conteudo._token",return_value="a"*32):
            with self.assertRaises(CloudSiteErro):
                buscar_publicacao(transport=httpx.MockTransport(lambda r:httpx.Response(503)))
    def test_sem_token(self):
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(CloudSiteErro): buscar_publicacao()

