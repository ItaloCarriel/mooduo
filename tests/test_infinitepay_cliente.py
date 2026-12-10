"""Testes de contrato sem rede/banco: python -m unittest tests.test_infinitepay_cliente."""
import os
import unittest
from unittest.mock import patch

import httpx

from mooduo.addons.mooduo_infinitepay.cliente import Cliente, InfinitePayErro, chave, checkout_url, pagamento_valido, url_https
from mooduo.addons.mooduo_fatura.pagamentos_api import exigir_provedor_homologado


class CheckoutContrato(unittest.TestCase):
    def setUp(self):
        self.valid = {'success': True, 'paid': True, 'amount': 1500, 'paid_amount': 1510,
                      'installments': 1, 'capture_method': 'pix'}

    def test_taxa_paga_pelo_cliente(self):
        self.assertTrue(pagamento_valido(self.valid, 1500))

    def test_recusa_respostas_inseguras(self):
        for field, value in [('success', False), ('paid', False), ('paid', 'true'), ('amount', '1500'),
                             ('amount', 1499), ('amount', True), ('paid_amount', 1499),
                             ('installments', 0), ('capture_method', 'cash')]:
            with self.subTest(field=field, value=value):
                self.assertFalse(pagamento_valido({**self.valid, field: value}, 1500))

    def test_chave_somente_em_variavel_permitida(self):
        with self.assertRaises(InfinitePayErro):
            chave('PATH')
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(InfinitePayErro):
            chave('MOODUO_INFINITEPAY_EMPRESA')

    def test_url_publica(self):
        self.assertEqual(url_https('https://erp.exemplo.com/'), 'https://erp.exemplo.com')
        for url in ['http://erp.com', 'https://a:b@erp.com', 'https://erp.com?token=x', 'javascript:alert(1)']:
            with self.subTest(url=url), self.assertRaises(InfinitePayErro):
                url_https(url)

    def test_consulta_envia_conta_e_identificadores(self):
        def handler(req):
            import json
            self.assertEqual(req.url.path, '/payment_check')
            self.assertEqual(req.headers['X-Api-Key'], 'valor-simulado-sem-credencial')
            self.assertEqual(json.loads(req.content), {'handle': 'loja', 'order_nsu': 'pedido',
                                                       'transaction_nsu': 'nsu', 'slug': 'slug'})
            return httpx.Response(200, json=self.valid)
        with patch.dict(os.environ, {'MOODUO_INFINITEPAY_TEST': 'valor-simulado-sem-credencial'}):
            with httpx.Client(transport=httpx.MockTransport(handler)) as client:
                data = Cliente('MOODUO_INFINITEPAY_TEST', client).consultar('loja', 'pedido', 'nsu', 'slug')
                self.assertTrue(pagamento_valido(data, 1500))

    def test_rejeita_checkout_em_dominio_estranho(self):
        with patch.dict(os.environ, {'MOODUO_INFINITEPAY_TEST': 'valor-simulado-sem-credencial'}):
            with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={'url': 'https://fraude.com'}))) as c:
                with self.assertRaises(InfinitePayErro):
                    Cliente('MOODUO_INFINITEPAY_TEST', c).criar({})

    def test_aceita_dominios_oficiais_de_checkout_mas_nao_painel_ou_link_vazio(self):
        for host in ('buy.infinitepay.io', 'checkout.infinitepay.com.br', 'checkout.infinitepay.io'):
            url = f'https://{host}/loja/compra-ficticia'
            with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={'url': url}))) as c:
                self.assertEqual(Cliente(client=c, chave_api='simulada').criar({}), url)
        for url in ('https://app.infinitepay.io/external-checkout',
                    'http://checkout.infinitepay.io/pagar', 'https://checkout.infinitepay.io/',
                    'https://checkout.infinitepay.io.exemplo.org/pagar',
                    'https://checkout.infinitepay.io:8443/pagar', 'https://a@checkout.infinitepay.io/pagar',
                    'https://checkout.infinitepay.com.br/', 'https://checkout.infinitepay.com.br.exemplo.org/pagar'):
            self.assertIsNone(checkout_url(url))

    def test_indica_checkout_desligado_sem_expor_resposta(self):
        resposta = {'code': 'external_checkout_not_enabled', 'message': 'nunca exiba este conteúdo'}
        with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403, json=resposta))) as c:
            with self.assertRaisesRegex(InfinitePayErro, 'Ative o Checkout Integrado') as exc:
                Cliente(client=c, chave_api='simulada').criar({})
            self.assertNotIn(resposta['message'], str(exc.exception))

    def test_erro_de_rede_nao_expoe_resposta(self):
        with patch.dict(os.environ, {'MOODUO_INFINITEPAY_TEST': 'valor-simulado-sem-credencial'}):
            with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403, text='conteudo-sensivel'))) as c:
                with self.assertRaises(InfinitePayErro) as exc:
                    Cliente('MOODUO_INFINITEPAY_TEST', c).criar({})
                self.assertNotIn('conteudo-sensivel', str(exc.exception))

    def test_dda_pagamento_nao_dispara_sem_banco_homologado(self):
        with self.assertRaises(RuntimeError):
            exigir_provedor_homologado('infinitepay')


if __name__ == '__main__':
    unittest.main()
