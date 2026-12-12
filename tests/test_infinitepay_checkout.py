"""Checkout InfinitePay no fechamento: mock da API, sem rede e sem credencial real."""
import json
from contextlib import contextmanager
from unittest.mock import Mock

import httpx
import pytest

from mooduo.addons.mooduo_infinitepay import servico as S
from mooduo.addons.mooduo_infinitepay.cliente import Cliente, InfinitePayErro
from tests.test_infinitepay_fluxo import preparar, resposta


def _pooled(env):
    @contextmanager
    def fake(**kw):
        yield env
    return fake


def test_payload_em_centavos_e_chave_so_no_cabecalho():
    visto = {}

    def handler(req):
        visto['url'] = str(req.url)
        visto['body'] = json.loads(req.content)
        visto['chave'] = req.headers.get('X-Api-Key')
        return httpx.Response(200, json={'url': 'https://buy.infinitepay.io/abc'})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        url = Cliente(client=client, chave_api='inchk_teste_mock').criar({
            'handle': 'loja', 'order_nsu': 'pedido-1',
            'items': [{'description': 'Item', 'quantity': 1, 'price': 7990}],
            'redirect_url': 'https://erp.exemplo.com/infinitepay/retorno/x',
            'webhook_url': 'https://erp.exemplo.com/api/infinitepay/aviso/x'})
    assert url == 'https://buy.infinitepay.io/abc'
    assert visto['url'] == 'https://api.checkout.infinitepay.io/links'
    assert visto['body']['items'][0]['price'] == 7990
    assert type(visto['body']['items'][0]['price']) is int
    assert visto['chave'] == 'inchk_teste_mock'
    assert 'inchk_teste_mock' not in json.dumps(visto['body'])


def test_sandbox_usa_url_base_configurada():
    visto = {}

    def handler(req):
        visto['url'] = str(req.url)
        return httpx.Response(200, json={'url': 'https://checkout-sandbox.exemplo.com/abc'})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        url = Cliente(client=client, chave_api='inchk_teste_mock',
                      base_url='https://api-sandbox.exemplo.com').criar({'handle': 'loja', 'items': []})
    assert visto['url'] == 'https://api-sandbox.exemplo.com/links'
    assert url.startswith('https://checkout-sandbox.exemplo.com/')


def test_disponivel_e_testar_credenciais_sem_criar_cobranca(make_env, monkeypatch):
    with make_env('A') as env:
        assert S.disponivel(env) is False
        with pytest.raises(InfinitePayErro, match='Nenhuma conta'):
            S.testar_credenciais(env)
        preparar(env, monkeypatch)
        assert S.disponivel(env) is True
        mensagem = S.testar_credenciais(env)
        assert 'Nenhuma cobrança foi criada' in mensagem
        assert 'valor-simulado-sem-credencial' not in mensagem


def test_enviar_agora_idempotente_e_incerta_nao_duplica(make_env, monkeypatch):
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        monkeypatch.setattr('mooduo.db.pooled_env', _pooled(env))
        cliente = Mock()
        cliente.criar.return_value = 'https://buy.infinitepay.io/abc'
        assert S.enviar_cobranca_agora(env.company_id, t.rid, cliente) == 'https://buy.infinitepay.io/abc'
        # Segunda chamada devolve o mesmo link, sem nova criação.
        assert S.enviar_cobranca_agora(env.company_id, t.rid, cliente) == 'https://buy.infinitepay.io/abc'
        assert cliente.criar.call_count == 1
        corpo = cliente.criar.call_args[0][0]
        assert corpo['items'][0]['price'] == 15000 and type(corpo['items'][0]['price']) is int
        assert corpo['webhook_url'].endswith(f"/api/infinitepay/aviso/{env.company_id}")
        assert corpo['redirect_url'].endswith(f"/infinitepay/retorno/{env.company_id}")


def test_enviar_falha_vira_incerta_e_nao_gera_outro_link(make_env, monkeypatch):
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        monkeypatch.setattr('mooduo.db.pooled_env', _pooled(env))
        cliente = Mock()
        cliente.criar.side_effect = InfinitePayErro('Falha na comunicação')
        with pytest.raises(InfinitePayErro):
            S.enviar_cobranca_agora(env.company_id, t.rid, cliente)
        cob = S._one(env, 'SELECT estado FROM infinitepay_cobranca WHERE id=%s', (t.rid,))
        assert cob['estado'] == 'incerta'
        with pytest.raises(InfinitePayErro, match='conferência'):
            S.enviar_cobranca_agora(env.company_id, t.rid, cliente)
        assert cliente.criar.call_count == 1


def test_verificar_agora_pago_baixa_e_repetido_e_idempotente(make_env, monkeypatch):
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        monkeypatch.setattr('mooduo.db.pooled_env', _pooled(env))
        cliente = Mock()
        cliente.consultar.return_value = resposta()
        args = (env.company_id, t.cob['referencia'], 'nsu-1', 'slug-1')
        assert S.verificar_agora(*args, cliente) == 'concluido'
        assert S.verificar_agora(*args, cliente) == 'concluido'
        assert cliente.consultar.call_count == 1
        cob = S._one(env, 'SELECT estado,pagamento_id FROM infinitepay_cobranca WHERE id=%s', (t.rid,))
        assert cob['estado'] == 'baixada' and cob['pagamento_id']


@pytest.mark.parametrize('resp,esperado', [
    ({'success': True, 'paid': False}, 'pendente'),
    (resposta(amount=14999), 'divergencia'),
])
def test_verificar_agora_nao_libera_sem_pagamento_confirmado(make_env, monkeypatch, resp, esperado):
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        monkeypatch.setattr('mooduo.db.pooled_env', _pooled(env))
        cliente = Mock()
        cliente.consultar.return_value = resp
        resultado = S.verificar_agora(env.company_id, t.cob['referencia'], 'nsu-2', 'slug-2', cliente)
        assert resultado == esperado
        cob = S._one(env, 'SELECT estado,pagamento_id FROM infinitepay_cobranca WHERE id=%s', (t.rid,))
        assert cob['estado'] != 'baixada' and not cob['pagamento_id']
