"""Fluxo transacional: somente no banco isolado do conftest, com API simulada."""
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_infinitepay import servico as S
from mooduo.addons.mooduo_infinitepay.cliente import InfinitePayErro
from mooduo.orm import Filter
from tests.test_entrada import _produto
from tests.test_fatura import _cliente


def preparar(env, monkeypatch):
    monkeypatch.setenv('MOODUO_INFINITEPAY_PILOTO', 'valor-simulado-sem-credencial')
    cli = _cliente(env)
    prod = _produto(env, 'INFINITEPAY-PILOTO', valor_compra=Decimal('1'))
    ped = env['venda.pedido'].create({'parceiro_id': cli.id, 'item_ids': [('create', {
        'produto_id': prod.id, 'descricao': 'Piloto', 'quantidade': 1, 'preco_unitario': 150})]})
    fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
    linha = env['fin.movimento_linha'].search(Filter.and_(Filter.eq('movimento_id', fat.id),
                                                        Filter.eq('tipo_linha', 'contrapartida')), limit=1)
    conta = F.conta(env, 'estoque')  # Conta descartável de teste, sem conta bancária real.
    diario = env['fin.diario'].create({'nome': 'Recebível piloto', 'codigo': 'INFP', 'tipo': 'banco',
                                      'conta_padrao_id': conta.id})
    env['infinitepay.config'].create({'nome': 'Piloto', 'handle': 'lojapiloto', 'diario_id': diario.id,
                                     'segredo_ref': 'MOODUO_INFINITEPAY_PILOTO',
                                     'url_publica': 'https://erp.exemplo.com'})
    rid = S.reservar(env, linha.id)
    cob = S._one(env, 'SELECT * FROM infinitepay_cobranca WHERE id=%s', (rid,))
    return SimpleNamespace(linha=linha, diario=diario, rid=rid, cob=cob)


def evento(env, cob, nsu='nsu-piloto'):
    body = {'order_nsu': cob['referencia'], 'transaction_nsu': nsu, 'invoice_slug': 'slug-piloto'}
    S.registrar_aviso(env, body)
    return S._one(env, 'SELECT * FROM infinitepay_evento WHERE cobranca_id=%s AND transaction_nsu=%s', (cob['id'], nsu))


def resposta(**extra):
    return {'success': True, 'paid': True, 'amount': 15000, 'paid_amount': 15100,
            'installments': 1, 'capture_method': 'credit_card', **extra}


def test_webhook_e_retorno_repetidos_baixam_uma_vez(make_env, monkeypatch):
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        assert S.reservar(env, t.linha.id) == t.rid
        ev = evento(env, t.cob)
        assert evento(env, t.cob)['id'] == ev['id']
        client = Mock()
        client.consultar.return_value = resposta()
        S.processar_evento(env, ev['id'], client)
        S.processar_evento(env, ev['id'], client)
        assert client.consultar.call_count == 1
        cob = S._one(env, 'SELECT * FROM infinitepay_cobranca WHERE id=%s', (t.rid,))
        assert cob['estado'] == 'baixada' and cob['pagamento_id']
        assert env['fin.parcela_baixa'].search(Filter.eq('pagamento_id', cob['pagamento_id'])).ids


@pytest.mark.parametrize('alteracao', [{'amount': 14999}, {'amount': '15000'}, {'paid_amount': 14999}])
def test_nao_baixa_sem_confirmacao_de_valor(make_env, monkeypatch, alteracao):
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        ev = evento(env, t.cob)
        client = Mock()
        client.consultar.return_value = resposta(**alteracao)
        S.processar_evento(env, ev['id'], client)
        cob = S._one(env, 'SELECT * FROM infinitepay_cobranca WHERE id=%s', (t.rid,))
        assert cob['estado'] == 'divergencia' and not cob['pagamento_id']


def test_baixa_manual_antes_da_confirmacao_vira_divergencia(make_env, monkeypatch):
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        F.pagar_ou_receber(env, t.linha.id, t.diario.id)
        ev = evento(env, t.cob)
        client = Mock()
        client.consultar.return_value = resposta()
        S.processar_evento(env, ev['id'], client)
        cob = S._one(env, 'SELECT * FROM infinitepay_cobranca WHERE id=%s', (t.rid,))
        assert cob['estado'] == 'divergencia' and not cob['pagamento_id']


def test_segundo_pagamento_preservado_sem_segunda_baixa(make_env, monkeypatch):
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        client = Mock()
        client.consultar.return_value = resposta()
        S.processar_evento(env, evento(env, t.cob)['id'], client)
        S.processar_evento(env, evento(env, t.cob, 'segundo-nsu')['id'], client)
        eventos = env.conn.execute('SELECT estado,pagamento_id FROM infinitepay_evento WHERE cobranca_id=%s',
                                  (t.rid,)).fetchall()
        assert sum(bool(e[1]) for e in eventos) == 1
        assert any(e[0] == 'divergencia' for e in eventos)


def test_empresa_diferente_nao_encontra_cobranca(make_env, monkeypatch, companies):
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        from mooduo.orm import Environment
        outra = Environment(env.conn, user_id=None, company_id=companies['B'], company_ids=[companies['B']])
        outra.apply_db_context()
        with pytest.raises(InfinitePayErro, match='desconhecida'):
            evento(outra, t.cob)


def test_falha_de_rede_preserva_evento_para_reprocessar(make_env, monkeypatch):
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        ev = evento(env, t.cob)
        client = Mock()
        client.consultar.side_effect = InfinitePayErro('Falha transitória')
        S.processar_evento(env, ev['id'], client)
        ev = S._one(env, 'SELECT * FROM infinitepay_evento WHERE id=%s', (ev['id'],))
        assert ev['estado'] == 'fila' and ev['tentativas'] == 1 and not ev['pagamento_id']
