"""Fila durável de checkout e verificação. Nunca baixa pelo conteúdo do webhook."""
import datetime as dt
import logging
import re
import uuid
from decimal import Decimal

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from mooduo.addons.mooduo_fatura.servico import acao_da_linha, pagar_ou_receber, residual_da_linha
from . import credenciais
from .cliente import BASE_PRODUCAO, CheckoutDiagnostico, Cliente, InfinitePayErro, pagamento_valido, url_https

log = logging.getLogger(__name__)


def _one(env, sql, args=()):
    with env.conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, args).fetchone()


def _checkout_da_loja(env, mov) -> bool:
    """Pedido on-line vinculado cuida do pagamento; módulos opcionais podem não ter essa coluna."""
    if not mov.venda_id:
        return False
    tem_colunas = env.conn.execute("""
        SELECT count(*) = 2 FROM pg_catalog.pg_attribute
        WHERE attrelid=to_regclass('ecommerce_pedido') AND NOT attisdropped
          AND attname IN ('venda_id','online_provedor')
    """).fetchone()[0]
    if not tem_colunas:
        return False
    return bool(env.conn.execute("""
        SELECT 1 FROM ecommerce_pedido
        WHERE company_id=%s AND venda_id=%s AND online_provedor IS NOT NULL LIMIT 1
    """, (env.company_id, mov.venda_id)).fetchone())


def configuracao_para_fatura(env, mov):
    """Nova cobrança só para fatura lançada, no diário ativo do provedor e da empresa ativa."""
    if (not mov or not env.company_id or mov.company_id != env.company_id or not mov.diario_id
            or mov.tipo != 'venda' or mov.estado != 'lancado' or mov.estornado or mov.estorno_de):
        return None
    cfg = _one(env, """
        SELECT c.* FROM infinitepay_config c
        JOIN fin_diario d ON d.id=c.diario_id AND d.company_id=c.company_id
        WHERE c.company_id=%s AND c.diario_id=%s AND c.ativo AND d.tipo IN ('banco','caixa')
    """, (env.company_id, mov.diario_id))
    return cfg if cfg and not _checkout_da_loja(env, mov) else None


def parcelas_para_checkout(env, mov):
    """Projeção de parcelas da fatura (não consulta nem dispara a API)."""
    if not configuracao_para_fatura(env, mov):
        return []
    with env.conn.cursor(row_factory=dict_row) as cur:
        return cur.execute("""
            SELECT l.id,p.numero,p.saldo,p.vencimento,c.id AS cobranca_id
            FROM fin_movimento_linha l
            JOIN fin_parcela p ON p.id=l.parcela_id AND p.company_id=l.company_id AND p.movimento_id=l.movimento_id
            LEFT JOIN infinitepay_cobranca c ON c.linha_id=l.id AND c.company_id=l.company_id
                AND c.estado IN ('fila','enviando','incerta','aberta','divergencia')
            WHERE l.company_id=%s AND l.movimento_id=%s AND l.tipo_linha='contrapartida'
              AND l.debito >= l.credito AND p.situacao='aberta' AND p.saldo>=1
            ORDER BY p.numero,p.vencimento,l.id
            LIMIT 100
        """, (env.company_id, mov.id)).fetchall()


def titulo(env, linha_id, *, exigir_acesso=True):
    if exigir_acesso:
        env.acesso.exigir('fin.movimento_linha', 'write')
        env.acesso.exigir('fin.movimento', 'create')
    ln = env['fin.movimento_linha'].browse([linha_id])
    if not ln or ln.company_id != env.company_id or ln.tipo_linha != 'contrapartida' or not ln.parcela_id:
        raise InfinitePayErro('Escolha uma parcela a receber da empresa ativa.')
    mov = env['fin.movimento'].browse([ln.movimento_id])
    if (not mov or mov.company_id != env.company_id or mov.tipo != 'venda' or mov.estado != 'lancado'
            or mov.estornado or mov.estorno_de
            or acao_da_linha(mov.tipo, ln) != 'receber'):
        raise InfinitePayErro('O título precisa estar lançado e ser de recebimento.')
    return ln, mov


def reservar(env, linha_id, *, movimento_id=None, exigir_acesso=True):
    """Reserva depois de validar parcela e diario, antes de chamar o provedor."""
    ln, mov = titulo(env, linha_id, exigir_acesso=exigir_acesso)
    env.conn.execute('SELECT id FROM fin_movimento_linha WHERE id=%s FOR UPDATE', (ln.id,))
    ln, mov = titulo(env, linha_id, exigir_acesso=exigir_acesso)
    if movimento_id is not None and mov.id != movimento_id:
        raise InfinitePayErro('A parcela não pertence à fatura informada.')
    if _checkout_da_loja(env, mov):
        raise InfinitePayErro('O pagamento desta venda é tratado no pedido da loja. Não gere outro link.')
    cfg = configuracao_para_fatura(env, mov) if exigir_acesso else _config_ativa(env)
    if not cfg:
        raise InfinitePayErro('Selecione na fatura o diário da conta InfinitePay ativa desta empresa antes de lançar.')
    parcela = env['fin.parcela'].browse([ln.parcela_id])
    if not parcela or parcela.company_id != env.company_id or parcela.movimento_id != mov.id:
        raise InfinitePayErro('Parcela a receber inválida nesta fatura.')
    saldo = residual_da_linha(env, ln, mov)
    centavos = int((saldo * 100).quantize(Decimal('1')))
    if centavos < 100:
        raise InfinitePayErro('O saldo mínimo para checkout é R$ 1,00.')
    anterior = _one(env, "SELECT * FROM infinitepay_cobranca WHERE company_id=%s AND linha_id=%s "
                    "AND estado IN ('fila','enviando','incerta','aberta','divergencia')",
                    (env.company_id, ln.id))
    if anterior:
        if anterior['valor_centavos'] != centavos or anterior['expira_em'] <= dt.datetime.now(dt.timezone.utc):
            raise InfinitePayErro('Há uma cobrança anterior pendente de conferência. Não gere outro link.')
        return anterior['id']
    if not re.fullmatch(r'[a-zA-Z0-9_.-]+', cfg['handle']):
        raise InfinitePayErro('Informe a InfiniteTag sem $ e sem espaços.')
    credenciais.chave_da_empresa(env, env.company_id, cfg['segredo_ref'])   # só confere: o valor não é guardado
    diario = env['fin.diario'].browse([cfg['diario_id']])
    if not diario or diario.company_id != env.company_id or diario.tipo not in ('banco', 'caixa'):
        raise InfinitePayErro('Escolha um diário bancário da empresa ativa.')
    base_api = _base_conta(cfg)
    ref = uuid.uuid4().hex
    rid = uuid.uuid4()
    expira = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1)
    base = url_https(cfg['url_publica'])
    body = {'handle': cfg['handle'], 'order_nsu': ref,
            'items': [{'quantity': 1, 'price': centavos, 'description': f'Título {mov.nome or mov.id}'}],
            'redirect_url': base + f'/infinitepay/retorno/{env.company_id}',
            'webhook_url': base + f'/api/infinitepay/aviso/{env.company_id}',
            'options': {'single_payment': True, 'valid_until': expira.isoformat(),
                        'payment_methods_enabled': ['credit_card', 'pix']}}
    env.conn.execute('INSERT INTO infinitepay_cobranca '
                     '(id,company_id,referencia,linha_id,config_id,handle,segredo_ref,diario_id,valor_centavos,corpo,expira_em,url_base) '
                     'VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                     (rid, env.company_id, ref, ln.id, cfg['id'], cfg['handle'], cfg['segredo_ref'], cfg['diario_id'],
                      centavos, Jsonb(body), expira, base_api))
    return rid


def registrar_aviso(env, body):
    if not isinstance(body, dict):
        raise InfinitePayErro('Aviso inválido.')
    ref, nsu, slug = body.get('order_nsu'), body.get('transaction_nsu'), body.get('invoice_slug') or body.get('slug')
    if not all(isinstance(v, str) and 0 < len(v) <= 200 for v in (ref, nsu, slug)):
        raise InfinitePayErro('Referência, transação e slug são obrigatórios.')
    cob = _one(env, 'SELECT id FROM infinitepay_cobranca WHERE company_id=%s AND referencia=%s',
               (env.company_id, ref))
    if not cob:
        raise InfinitePayErro('Cobrança desconhecida.')
    env.conn.execute('INSERT INTO infinitepay_evento(id,company_id,cobranca_id,transaction_nsu,slug) '
                     'VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                     (uuid.uuid4(), env.company_id, cob['id'], nsu, slug))
    ev = _one(env, 'SELECT id FROM infinitepay_evento WHERE company_id=%s AND cobranca_id=%s '
              'AND transaction_nsu=%s AND slug=%s', (env.company_id, cob['id'], nsu, slug))
    log.info('Aviso InfinitePay recebido: referencia=%s evento=%s', ref, ev['id'] if ev else None)
    return ev['id'] if ev else None


def processar_evento(env, evento_id, cliente=None):
    ev = _one(env, 'SELECT * FROM infinitepay_evento WHERE id=%s AND company_id=%s FOR UPDATE',
              (evento_id, env.company_id))
    if not ev:
        return 'desconhecido'
    if ev['estado'] != 'fila':
        return ev['estado']
    cob = _one(env, 'SELECT * FROM infinitepay_cobranca WHERE id=%s AND company_id=%s FOR UPDATE',
               (ev['cobranca_id'], env.company_id))
    # Serializa por conta/transação inclusive quando avisos apontam para cobranças distintas.
    env.conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
                     (f"infinitepay:{env.company_id}:{ev['transaction_nsu']}",))
    pago = _one(env, 'SELECT pagamento_id FROM infinitepay_evento WHERE company_id=%s AND transaction_nsu=%s '
                'AND pagamento_id IS NOT NULL', (env.company_id, ev['transaction_nsu']))
    if pago:
        env.conn.execute("UPDATE infinitepay_evento SET estado='concluido', detalhe='Transação já processada' WHERE id=%s",
                         (ev['id'],))
        return 'concluido'
    try:
        data = (cliente or _cliente(env, cob)).consultar(cob['handle'], cob['referencia'],
                                                      ev['transaction_nsu'], ev['slug'])
    except InfinitePayErro:
        _adiar(env, ev)
        return 'pendente'
    env.conn.execute('UPDATE infinitepay_evento SET confirmado=%s WHERE id=%s', (Jsonb(data), ev['id']))
    if data.get('success') is False or data.get('paid') is False:
        _adiar(env, ev)
        return 'pendente'
    if not pagamento_valido(data, cob['valor_centavos']):
        _divergencia(env, ev, cob, 'Pagamento não confirmado ou valor divergente na consulta ao provedor.')
        return 'divergencia'
    env.conn.execute('SELECT id FROM fin_movimento_linha WHERE id=%s FOR UPDATE', (cob['linha_id'],))
    try:
        ln, mov = titulo(env, cob['linha_id'])
        saldo = residual_da_linha(env, ln, mov)
        if saldo != Decimal(cob['valor_centavos']) / 100 or cob['pagamento_id']:
            raise InfinitePayErro('Saldo alterado ou segundo pagamento: conferir recebimento excedente.')
        # Savepoint: erro financeiro não pode deixar uma baixa parcial antes da divergência.
        with env.conn.transaction():
            pag = pagar_ou_receber(env, ln.id, cob['diario_id'], valor=saldo)
    except ValueError:
        _divergencia(env, ev, cob, 'Título ou diário mudou; conferir pagamento aprovado sem baixa.')
        return 'divergencia'
    env.conn.execute("UPDATE infinitepay_evento SET estado='concluido',pagamento_id=%s WHERE id=%s", (pag.id, ev['id']))
    env.conn.execute("UPDATE infinitepay_cobranca SET estado='baixada',pagamento_id=%s,detalhe=%s WHERE id=%s",
                     (pag.id, 'Pagamento confirmado e título baixado. Repasse ainda não conciliado.', cob['id']))
    log.info('Pagamento InfinitePay confirmado e baixado: referencia=%s', cob['referencia'])
    return 'concluido'


def _cliente(env, cob):
    return Cliente(cob['segredo_ref'], chave_api=credenciais.chave_da_empresa(env, cob['company_id'], cob['segredo_ref']),
                   base_url=cob.get('url_base'))


def _divergencia(env, ev, cob, detalhe):
    env.conn.execute("UPDATE infinitepay_evento SET estado='divergencia',detalhe=%s WHERE id=%s", (detalhe, ev['id']))
    env.conn.execute("UPDATE infinitepay_cobranca SET estado=CASE WHEN pagamento_id IS NULL THEN 'divergencia' "
                     "ELSE estado END,detalhe=%s WHERE id=%s", (detalhe, cob['id']))


def _adiar(env, ev):
    tentativas = ev['tentativas'] + 1
    env.conn.execute("UPDATE infinitepay_evento SET tentativas=%s, proxima_em=now() + %s * interval '1 second', "
                     "estado=%s, detalhe='Consulta pendente; conferir na InfinitePay' WHERE id=%s",
                     (tentativas, min(3600, 30 * 2 ** min(tentativas, 7)),
                      'divergencia' if tentativas >= 8 else 'fila', ev['id']))
    if tentativas >= 8:
        env.conn.execute("UPDATE infinitepay_cobranca SET detalhe='Confirmação pendente após oito consultas; "
                         "conferir na InfinitePay e reconsultar.' WHERE id=%s", (ev['cobranca_id'],))


def tick():
    """Cada envio tem intenção confirmada ANTES da rede; envio interrompido fica incerto e nunca é repetido."""
    from mooduo import db

    with db.init_pool().connection() as conn:
        empresas = [r[0] for r in conn.execute('SELECT id FROM core_company')]
    for cid in empresas:
        try:
            _tick_empresa(db, cid)
        except Exception:  # noqa: BLE001 - isola falhas por empresa sem registrar dados do provedor
            log.error('Fila InfinitePay pendente na empresa %s', cid)


def _tick_empresa(db, cid):
    for _ in range(10):
        if not _enviar_uma(db, cid):
            break
    for _ in range(20):
        with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
            ev = _one(env, "SELECT id FROM infinitepay_evento WHERE company_id=%s AND estado='fila' AND proxima_em<=now() "
                      'LIMIT 1 FOR UPDATE SKIP LOCKED', (cid,))
            if not ev:
                break
            processar_evento(env, ev['id'])


def enviar_cobranca(cid, rid) -> bool:
    """Processa só a cobrança escolhida e já confirmada, sem consumir a fila inteira."""
    from mooduo import db

    return _enviar_uma(db, cid, rid=rid)


def _enviar_uma(db, cid, *, rid=None) -> bool:
    """Envia uma cobrança da fila. False: fila vazia ou chave indisponível (nada foi enviado, nada é marcado)."""
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        cob = _one(env, "SELECT * FROM infinitepay_cobranca WHERE company_id=%s AND estado='fila' "
                   "AND expira_em>now() AND (%s::uuid IS NULL OR id=%s) "
                   'ORDER BY criado_em LIMIT 1 FOR UPDATE SKIP LOCKED', (cid, rid, rid))
        if not cob:
            return False
        env.conn.execute('SELECT id FROM fin_movimento_linha WHERE id=%s FOR UPDATE', (cob['linha_id'],))
        try:
            ln, mov = titulo(env, cob['linha_id'])
            cfg = configuracao_para_fatura(env, mov)
            elegivel = (bool(cfg) and cfg['id'] == cob['config_id'] and cfg['diario_id'] == cob['diario_id']
                        and cfg['handle'] == cob['handle']
                        and residual_da_linha(env, ln, mov) == Decimal(cob['valor_centavos']) / 100)
        except InfinitePayErro:
            elegivel = False
        if not elegivel:
            env.conn.execute("UPDATE infinitepay_cobranca SET estado='divergencia', "
                             "detalhe='Diário, conta ou saldo mudou antes do envio; nenhum link foi gerado.' "
                             "WHERE id=%s AND company_id=%s", (cob['id'], cid))
            return True
        try:
            chave_api = credenciais.chave_da_empresa(env, cid, cob['segredo_ref'])
        except InfinitePayErro:
            # Falta de credencial não marca ou envia uma cobrança que ainda é elegível.
            log.error('Fila InfinitePay parada na empresa %s: chave da API indisponível; nada foi enviado.', cid)
            return False
        env.conn.execute("UPDATE infinitepay_cobranca SET estado='enviando',detalhe='Envio iniciado; "
                         "se interrompido, conferir no painel antes de qualquer nova cobrança.' WHERE id=%s", (cob['id'],))
    try:
        url = Cliente(cob['segredo_ref'], chave_api=chave_api, base_url=cob.get('url_base')).criar(cob['corpo'])
        estado, detalhe = 'aberta', 'Aguardando pagamento. Repasse não conciliado.'
    except CheckoutDiagnostico as exc:
        url, estado, detalhe = None, 'incerta', str(exc)
    except InfinitePayErro:
        url, estado, detalhe = None, 'incerta', 'Criação sem confirmação. Conferir no painel InfinitePay.'
    with db.pooled_env(user_id=None, company_id=cid, company_ids=[cid]) as env:
        env.conn.execute("UPDATE infinitepay_cobranca SET url=%s,estado=CASE WHEN estado='enviando' THEN %s "
                         "ELSE estado END,detalhe=CASE WHEN estado='enviando' THEN %s ELSE detalhe END "
                         'WHERE id=%s AND company_id=%s', (url, estado, detalhe, cob['id'], cid))
    return True


def _config_ativa(env, company_id=None):
    return _one(env, 'SELECT * FROM infinitepay_config WHERE company_id=%s AND ativo',
                (company_id or env.company_id,))


def _base_conta(cfg):
    base = url_https(cfg.get('url_base') or BASE_PRODUCAO)
    if cfg.get('ambiente') == 'sandbox' or base != BASE_PRODUCAO:
        raise InfinitePayErro("Sandbox não envia nem baixa cobranças neste servidor.")
    return base


def disponivel(env, company_id=None) -> bool:
    """Método aparece no fechamento só com conta ativa, handle válido, URL
    pública HTTPS, URL base válida e chave utilizável (cadastrada ou variável)."""
    try:
        cfg = _config_ativa(env, company_id)
        if not cfg or not re.fullmatch(r'[a-zA-Z0-9_.-]+', cfg['handle'] or ''):
            return False
        url_https(cfg['url_publica'])
        _base_conta(cfg)
        credenciais.chave_da_empresa(env, cfg['company_id'], cfg['segredo_ref'])
        return True
    except Exception:  # noqa: BLE001 - qualquer falha de configuração esconde o método
        return False


def testar_credenciais(env, company_id=None) -> str:
    """Confere presença/formato sem gerar cobrança nem chamar a API.

    A API do Checkout Integrado não tem endpoint inofensivo de validação:
    criar link geraria cobrança de verdade. Então o teste valida handle,
    ambiente, URLs e se a chave cadastrada abre com a chave-mestra — e diz
    exatamente isso. A prova real é o pagamento em sandbox (ver README).
    """
    cfg = _config_ativa(env, company_id)
    if not cfg:
        raise InfinitePayErro('Nenhuma conta InfinitePay ativa nesta empresa. Cadastre a conta primeiro.')
    if not re.fullmatch(r'[a-zA-Z0-9_.-]+', cfg['handle'] or ''):
        raise InfinitePayErro('Informe a InfiniteTag (handle) sem $ e sem espaços.')
    url_https(cfg['url_publica'])
    base = _base_conta(cfg)
    chave_api = credenciais.chave_da_empresa(env, cfg['company_id'], cfg['segredo_ref'])
    formato = 'começa com inchk_' if chave_api.startswith('inchk_') \
        else 'não começa com inchk_ — confira se colou a chave da API (e não outro código)'
    ambiente = 'sandbox' if cfg.get('ambiente') == 'sandbox' else 'produção'
    return (f'Configuração conferida ({ambiente}): handle {cfg["handle"]}, API em {base}, '
            f'chave presente e legível pelo servidor ({formato}). '
            'Nenhuma cobrança foi criada: a API não tem teste inofensivo, '
            'então a validação de verdade é um pagamento em sandbox.')


def enviar_cobranca_agora(company_id, cobranca_id, cliente=None) -> str:
    """Cria o link na hora e devolve a URL do checkout.

    A reserva já deve estar confirmada (transação anterior). Cobrança já
    aberta devolve o mesmo link; 'incerta'/'divergencia' não gera outro
    link (evita cobrança duplicada) — conferir no painel InfinitePay.
    """
    from mooduo import db

    with db.pooled_env(user_id=None, company_id=company_id, company_ids=[company_id]) as env:
        cob = _one(env, 'SELECT * FROM infinitepay_cobranca WHERE id=%s AND company_id=%s FOR UPDATE',
                   (cobranca_id, company_id))
        if not cob:
            raise InfinitePayErro('Cobrança não encontrada.')
        if cob['estado'] == 'aberta' and cob['url']:
            return cob['url']
        if cob['estado'] == 'baixada':
            raise InfinitePayErro('Este título já foi pago.')
        if cob['estado'] != 'fila':
            raise InfinitePayErro('Há uma cobrança anterior pendente de conferência. '
                                  'Confira no painel InfinitePay antes de gerar outro link.')
        chave_api = credenciais.chave_da_empresa(env, company_id, cob['segredo_ref'])
        env.conn.execute("UPDATE infinitepay_cobranca SET estado='enviando',detalhe='Envio iniciado; "
                         "se interrompido, conferir no painel antes de qualquer nova cobrança.' WHERE id=%s",
                         (cob['id'],))
        corpo, segredo_ref, base_api = cob['corpo'], cob['segredo_ref'], cob.get('url_base')
    try:
        url = (cliente or Cliente(segredo_ref, chave_api=chave_api, base_url=base_api)).criar(corpo)
    except InfinitePayErro:
        with db.pooled_env(user_id=None, company_id=company_id, company_ids=[company_id]) as env:
            env.conn.execute("UPDATE infinitepay_cobranca SET estado='incerta',"
                             "detalhe='Criação sem confirmação. Conferir no painel InfinitePay.' "
                             "WHERE id=%s AND estado='enviando'", (cobranca_id,))
        raise
    with db.pooled_env(user_id=None, company_id=company_id, company_ids=[company_id]) as env:
        env.conn.execute("UPDATE infinitepay_cobranca SET url=%s,estado='aberta',"
                         "detalhe='Aguardando pagamento. Repasse não conciliado.' WHERE id=%s",
                         (url, cobranca_id))
    return url


def verificar_agora(company_id, order_nsu, transaction_nsu, slug, cliente=None) -> str:
    """Fallback do retorno e webhook: registra o aviso e confirma já via
    payment_check (nunca confia nos parâmetros). Devolve o resultado:
    'concluido' (pago e baixado), 'pendente' (ainda não confirmado),
    'divergencia' (valor/estado não confere) ou 'desconhecido'."""
    from mooduo import db

    with db.pooled_env(user_id=None, company_id=company_id, company_ids=[company_id]) as env:
        evento_id = registrar_aviso(env, {'order_nsu': order_nsu,
                                          'transaction_nsu': transaction_nsu, 'slug': slug})
        if not evento_id:
            return 'desconhecido'
        resultado = processar_evento(env, evento_id, cliente)
        log.info('Verificação InfinitePay: referencia=%s resultado=%s', order_nsu, resultado)
        return resultado or 'pendente'
