"""Fluxo transacional: somente no banco isolado do conftest, com API simulada."""
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mooduo.addons.mooduo_fatura import servico as F
from mooduo.addons.mooduo_infinitepay import email_cobranca as E, servico as S
from mooduo.addons.mooduo_infinitepay.cliente import InfinitePayErro
from mooduo.orm import Filter
from tests.test_entrada import _produto
from tests.test_fatura import _cliente


def preparar(env, monkeypatch, *, reservar=True, diario_correto=True):
    monkeypatch.setenv('MOODUO_INFINITEPAY_PILOTO', 'valor-simulado-sem-credencial')
    cli = _cliente(env)
    prod = _produto(env, 'INFINITEPAY-PILOTO', valor_compra=Decimal('1'))
    ped = env['venda.pedido'].create({'parceiro_id': cli.id, 'item_ids': [('create', {
        'produto_id': prod.id, 'descricao': 'Piloto', 'quantidade': 1, 'preco_unitario': 150})]})
    conta = F.conta(env, 'estoque')  # Conta descartável de teste, sem conta bancária real.
    diario = env['fin.diario'].create({'nome': 'Recebível piloto', 'codigo': 'INFP', 'tipo': 'banco',
                                      'conta_padrao_id': conta.id})
    cfg = env['infinitepay.config'].create({'nome': 'Piloto', 'handle': 'lojapiloto', 'diario_id': diario.id,
                                          'segredo_ref': 'MOODUO_INFINITEPAY_PILOTO',
                                          'url_publica': 'https://erp.exemplo.com'})
    fat = F.faturar_venda(env, F.confirmar_venda(env, ped))
    if diario_correto:
        fat.write({'diario_id': diario.id})
    fat = F.lancar(env, fat)
    linha = env['fin.movimento_linha'].search(Filter.and_(Filter.eq('movimento_id', fat.id),
                                                        Filter.eq('tipo_linha', 'contrapartida')), limit=1)
    rid = S.reservar(env, linha.id) if reservar else None
    cob = S._one(env, 'SELECT * FROM infinitepay_cobranca WHERE id=%s', (rid,)) if rid else None
    return SimpleNamespace(linha=linha, diario=diario, rid=rid, cob=cob, fat=fat, ped=ped, cfg=cfg)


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
        pagamento = env['fin.movimento'].browse([cob['pagamento_id']])
        assert pagamento.estado == 'lancado' and pagamento.diario_id == t.diario.id
        lancamentos = env.conn.execute(
            'SELECT conta_id,debito,credito FROM fin_movimento_linha WHERE movimento_id=%s',
            (pagamento.id,)).fetchall()
        assert (t.linha.conta_id, Decimal('0'), Decimal('150')) in lancamentos
        assert (t.diario.conta_padrao_id, Decimal('150'), Decimal('0')) in lancamentos
        assert F.residual_da_linha(env, t.linha, t.fat) == 0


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


def test_lista_ficha_e_botao_exclusivo_da_fatura_geram_so_um_checkout(make_env, monkeypatch):
    from contextlib import nullcontext

    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W
    from mooduo.web import fatura_web, infinitepay_web

    link = 'https://buy.infinitepay.io/lojapiloto/teste'
    provedor = Mock(return_value=link)
    with make_env('A') as env:
        t = preparar(env, monkeypatch, reservar=False)
        cliente = env['core.parceiro'].browse([t.fat.parceiro_id])
        cliente.write({'email': 'cliente-ficticio@example.org'})
        monkeypatch.setattr(E.smtp, 'envio_real', lambda: True)
        monkeypatch.setattr(E.mail, 'servidor_ativo', lambda _env: object())
        monkeypatch.setattr(E.mail, 'config_envio', lambda _env: {'origem': 'empresa'})
        ctx_original = infinitepay_web._ctx

        def contexto(request):
            ctx = ctx_original(request)
            return {**ctx, 'company_id': env.company_id, 'company_ids': [env.company_id]}

        # Só para as transações da cobrança: registros sintéticos ficam dentro da transação descartável.
        monkeypatch.setattr(W, 'env_of', lambda ctx: nullcontext(env))
        monkeypatch.setattr(infinitepay_web, '_ctx', contexto)
        fake_db = SimpleNamespace(pooled_env=lambda **kw: nullcontext(env))
        monkeypatch.setattr(S, 'enviar_cobranca', lambda cid, rid: S._enviar_uma(fake_db, cid, rid=rid))
        monkeypatch.setattr(S.Cliente, 'criar', provedor)
        wizard = f'/infinitepay/novo?movimento={t.fat.id}'
        gerar_url = f'/infinitepay/gerar/{t.linha.id}?movimento={t.fat.id}'
        assert any(wizard == b['url'] for b in fatura_web.botoes_movimento(t.fat))
        assert not any('/infinitepay' in b['url'] for b in fatura_web.botoes_venda(t.ped))
        # Não rode o seed do lifespan enquanto a transação sintética da venda está em aberto.
        with nullcontext(TestClient(W.app)) as client:
            client.post('/login', data={'login': 'admin', 'senha': ADMIN_PASSWORD})
            lista = client.get(f'/infinitepay?movimento={t.fat.id}')
            assert lista.status_code == 200 and '<table class="o-list">' in lista.text and 'Filtros e agrupamentos' in lista.text
            assert wizard not in lista.text
            assert client.get('/infinitepay/novo', follow_redirects=False).headers['location'] == '/infinitepay'
            novo = client.get(wizard)
            assert novo.status_code == 200 and gerar_url in novo.text
            response = client.post(f'/infinitepay/gerar/{t.linha.id}', follow_redirects=False)
            assert response.headers['location'] == '/infinitepay'
            response = client.post(f'/infinitepay/gerar/{t.linha.id}?movimento={uuid.uuid4()}', follow_redirects=False)
            assert '/novo?movimento=' in response.headers['location']
            provedor.assert_not_called()
            pr = client.post(gerar_url, follow_redirects=False)
            assert pr.status_code == 303 and pr.headers['location'].startswith('/infinitepay/cobrancas/')
            ficha = client.get(pr.headers['location'])
            assert ficha.status_code == 200 and link in ficha.text and 'Copiar link' in ficha.text
            assert 'cliente-ficticio@example.org' in ficha.text
            email_url = pr.headers['location'] + '/email'
            with monkeypatch.context() as restrito:
                restrito.setattr(E.smtp, 'envio_real', lambda: False)
                assert 'modo de teste' in client.get(pr.headers['location']).text
                client.post(email_url, data={'destino_confirmado': 'cliente-ficticio@example.org'})
            with monkeypatch.context() as restrito:
                restrito.setattr(E.mail, 'servidor_ativo', lambda _env: None)
                assert 'servidor SMTP ativo' in client.get(pr.headers['location']).text
                client.post(email_url, data={'destino_confirmado': 'cliente-ficticio@example.org'})
            assert client.post(email_url, data={'destino_confirmado': 'outro@example.org'},
                               follow_redirects=False).status_code == 303
            origem = Filter.eq('origem_modelo', E.ORIGEM)
            assert env['email.mensagem'].search_count(origem) == 0
            for _ in range(2):
                assert client.post(email_url, data={'destino_confirmado': 'cliente-ficticio@example.org'},
                                   follow_redirects=False).status_code == 303
            mensagens = env['email.mensagem'].search(origem)
            assert len(mensagens.ids) == 1 and mensagens.estado == 'fila'
            assert mensagens.para == 'cliente-ficticio@example.org' and link in mensagens.corpo_texto
            assert 'Na fila' in client.get(pr.headers['location']).text
            repetida = client.post(gerar_url, follow_redirects=False)
            assert repetida.headers['location'] == pr.headers['location']
            lista = client.get(f'/infinitepay?movimento={t.fat.id}&estado=aberta')
            assert link in lista.text and 'Abrir link de pagamento' in lista.text
            assert link not in client.get(f'/infinitepay?movimento={t.fat.id}&estado=baixada').text
        assert provedor.call_count == 1
        assert F.residual_da_linha(env, t.linha, t.fat) == Decimal('150')


def test_agendador_enxerga_infinitepay_instalado_sem_reinicio(monkeypatch, conn):
    from contextlib import nullcontext

    from mooduo.addons.mooduo_studio import automacao
    from mooduo.web import app as W

    mudanca = iter([set(), {'mooduo_infinitepay'}])
    voltas = iter([False, False, True])
    tick = Mock()
    monkeypatch.setattr(W, '_modulos_ativos', set())
    monkeypatch.setattr(W.db, 'init_pool', lambda: SimpleNamespace(connection=lambda: nullcontext(conn)))
    monkeypatch.setattr(W, 'installed_modules', lambda c: next(mudanca))
    monkeypatch.setattr(automacao, 'tick', lambda c: None)
    monkeypatch.setattr(S, 'tick', tick)
    W._scheduler_loop(1, SimpleNamespace(wait=lambda interval: next(voltas)))
    tick.assert_called_once_with()


def test_nao_envia_link_em_fila_se_a_parcela_ja_foi_baixada(make_env, monkeypatch):
    from contextlib import nullcontext

    provedor = Mock()
    monkeypatch.setattr(S.Cliente, 'criar', provedor)
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        F.pagar_ou_receber(env, t.linha.id, t.diario.id)
        fake_db = SimpleNamespace(pooled_env=lambda **kw: nullcontext(env))
        assert S._enviar_uma(fake_db, env.company_id, rid=t.rid) is True
        cob = S._one(env, 'SELECT estado,url FROM infinitepay_cobranca WHERE id=%s', (t.rid,))
        assert cob['estado'] == 'divergencia' and cob['url'] is None
    provedor.assert_not_called()


def test_diario_diferente_nao_aparece_e_post_nao_cria_checkout(make_env, monkeypatch):
    from contextlib import nullcontext

    from fastapi.testclient import TestClient

    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W
    from mooduo.web import fatura_web

    with make_env('A') as env:
        t = preparar(env, monkeypatch, reservar=False, diario_correto=False)
        prod_post = Mock()
        monkeypatch.setattr(S, 'enviar_cobranca', prod_post)
        monkeypatch.setattr(W, 'env_of', lambda ctx: nullcontext(env))
        assert not fatura_web._botoes_infinitepay(t.fat)
        assert S.parcelas_para_checkout(env, t.fat) == []
        with pytest.raises(InfinitePayErro, match='diário da conta InfinitePay'):
            S.reservar(env, t.linha.id)
        with nullcontext(TestClient(W.app)) as cli:
            cli.post('/login', data={'login': 'admin', 'senha': ADMIN_PASSWORD})
            wizard = f'/infinitepay/novo?movimento={t.fat.id}'
            assert cli.get(wizard).status_code == 404
            ret = cli.post(f'/infinitepay/gerar/{t.linha.id}?movimento={t.fat.id}', follow_redirects=False)
            assert ret.status_code == 303 and ret.headers['location'] == wizard
        assert S._one(env, 'SELECT id FROM infinitepay_cobranca WHERE linha_id=%s', (t.linha.id,)) is None
        prod_post.assert_not_called()


def test_configuracao_inativa_e_outra_empresa_nao_liberam_nova_cobranca(make_env, monkeypatch, companies):
    from mooduo.orm import Environment

    with make_env('A', allowed='AB') as env:
        t = preparar(env, monkeypatch, reservar=False)
        outra = Environment(env.conn, user_id=None, company_id=companies['B'],
                            company_ids=[env.company_id, companies['B']])
        assert not S.configuracao_para_fatura(outra, t.fat)
        t.cfg.write({'ativo': False})
        assert not S.configuracao_para_fatura(env, t.fat)
        with pytest.raises(InfinitePayErro, match='diário da conta InfinitePay'):
            S.reservar(env, t.linha.id)


def test_cobranca_em_fila_nao_envia_se_a_conta_foi_desativada(make_env, monkeypatch):
    from contextlib import nullcontext

    provedor = Mock()
    monkeypatch.setattr(S.Cliente, 'criar', provedor)
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        t.cfg.write({'ativo': False})
        fake_db = SimpleNamespace(pooled_env=lambda **kw: nullcontext(env))
        assert S._enviar_uma(fake_db, env.company_id, rid=t.rid)
        cob = S._one(env, 'SELECT estado,url FROM infinitepay_cobranca WHERE id=%s', (t.rid,))
        assert cob['estado'] == 'divergencia' and cob['url'] is None
    provedor.assert_not_called()


def test_journal_antigo_nao_descarta_pagamento_ja_enviado(make_env, monkeypatch):
    with make_env('A') as env:
        t = preparar(env, monkeypatch)
        # Representa uma cobrança da versão anterior, emitida com diário fiscal diferente da conta do provedor.
        anterior = F.diario(env, 'venda')
        env.conn.execute('UPDATE fin_movimento SET diario_id=%s WHERE id=%s', (anterior.id, t.fat.id))
        env.conn.execute("UPDATE infinitepay_cobranca SET estado='aberta' WHERE id=%s", (t.rid,))
        cliente = Mock()
        cliente.consultar.return_value = resposta()
        S.processar_evento(env, evento(env, t.cob)['id'], cliente)
        cob = S._one(env, 'SELECT estado,pagamento_id FROM infinitepay_cobranca WHERE id=%s', (t.rid,))
        assert cob['estado'] == 'baixada' and cob['pagamento_id']




def test_pedido_pago_na_loja_bloqueia_link_nativo_sem_criar_dependencia(make_env, monkeypatch, companies):
    from contextlib import nullcontext

    provedor = Mock()
    monkeypatch.setattr(S.Cliente, 'criar', provedor)
    with make_env('A', allowed='AB') as env:
        t = preparar(env, monkeypatch)
        assert S.configuracao_para_fatura(env, t.fat)
        env.conn.execute("""CREATE TEMP TABLE ecommerce_pedido
            (company_id uuid, venda_id uuid, online_provedor text) ON COMMIT DROP""")
        env.conn.execute("INSERT INTO ecommerce_pedido VALUES (%s,%s,%s),(%s,%s,NULL)",
                         (companies['B'], t.ped.id, 'infinitepay', env.company_id, t.ped.id))
        assert S.configuracao_para_fatura(env, t.fat)
        env.conn.execute("UPDATE ecommerce_pedido SET online_provedor='mercado_pago' WHERE company_id=%s",
                         (env.company_id,))
        assert not S.configuracao_para_fatura(env, t.fat)
        assert S.parcelas_para_checkout(env, t.fat) == []
        with pytest.raises(InfinitePayErro, match='pedido da loja'):
            S.reservar(env, t.linha.id)
        fake_db = SimpleNamespace(pooled_env=lambda **kw: nullcontext(env))
        assert S._enviar_uma(fake_db, env.company_id, rid=t.rid)
        cob = S._one(env, 'SELECT estado,url FROM infinitepay_cobranca WHERE id=%s', (t.rid,))
        assert cob['estado'] == 'divergencia' and cob['url'] is None
    provedor.assert_not_called()
