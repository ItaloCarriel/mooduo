"""Telas administrativas e recepção pública de avisos sem confiar no aviso para dar baixa."""
import uuid
from decimal import Decimal
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from mooduo.addons.mooduo_infinitepay import credenciais as K
from mooduo.addons.mooduo_infinitepay import email_cobranca as E
from mooduo.addons.mooduo_infinitepay import servico as S
from mooduo.addons.mooduo_infinitepay.cliente import InfinitePayErro, checkout_url
from .records import CONFIG, _admin_cfg, form_create, form_new, form_open, form_save, list_page

router = APIRouter()
BASE = '/infinitepay'


def _chave_da_conta(env, rec):
    """Indicadores da tela da conta. O valor da chave nunca entra na linha do formulário."""
    cadastrado = K.situacao(env, rec._records[0]['company_id']) if rec else None
    if not cadastrado:
        return {'chave_definida': False, 'chave_ausente': True, 'chave_status': ''}
    from .app import fmt_dt
    return {'chave_definida': True, 'chave_ausente': False,
            'chave_status': f'Chave cadastrada em {fmt_dt(cadastrado)}'}


def _botoes_chave(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    botoes = [{'url': f'{BASE}/contas/{rec.id}/testar', 'label': 'Testar credenciais', 'method': 'post'}]
    if not K.situacao(rec.env, rec.company_id):
        return botoes
    return botoes + [
        {'url': f'{BASE}/contas/{rec.id}/chave', 'label': 'Alterar chave', 'method': 'get'},
        {'url': f'{BASE}/contas/{rec.id}/chave/remover', 'label': 'Remover chave', 'method': 'post',
         'confirm': 'A chave da API desta empresa será apagada. Enquanto não houver outra, nenhum link é gerado.',
         'confirm_title': 'Remover a chave da API?'},
    ]


CONFIG['infinitepay.config'] = _admin_cfg(
    BASE + '/contas', 'Contas InfinitePay', 'conta InfinitePay', 'contas InfinitePay', 'Cadastrar conta',
    row_extra=_chave_da_conta, flow_buttons=_botoes_chave)


def _ctx(request):
    from .app import load_context
    ctx = load_context(request)
    if not ctx['user']['is_admin']:
        raise HTTPException(403, 'Somente administradores financeiros podem operar esta integração no piloto.')
    return ctx


ESTADOS = {
    'fila': ('Na fila', 'muted'),
    'enviando': ('Gerando link', 'wait'),
    'incerta': ('Envio a conferir', 'wait'),
    'aberta': ('Aguardando pagamento', 'info'),
    'baixada': ('Baixada', 'ok'),
    'divergencia': ('Em conferência', 'wait'),
}

_COBRANCAS = """ FROM infinitepay_cobranca c
    JOIN fin_movimento_linha l ON l.id=c.linha_id AND l.company_id=c.company_id
    JOIN fin_movimento m ON m.id=l.movimento_id AND m.company_id=c.company_id
    LEFT JOIN fin_parcela p ON p.id=l.parcela_id
    WHERE c.company_id=%s"""
_COLUNAS = """SELECT c.id,c.referencia,c.estado,c.url,c.valor_centavos,c.criado_em,c.detalhe,c.pagamento_id,
    c.expira_em<=now() AS expirado, m.id AS movimento_id,m.nome,m.parceiro_id,p.numero,p.vencimento,
    (m.estado='lancado' AND NOT coalesce(m.estornado,false) AND m.estorno_de IS NULL
     AND p.saldo*100=c.valor_centavos) AS saldo_compativel,
    EXISTS (SELECT 1 FROM infinitepay_evento e WHERE e.cobranca_id=c.id AND e.company_id=c.company_id
            AND e.estado='divergencia' AND e.pagamento_id IS NULL) AS pode_reconsultar"""


def _apresentar(c):
    from .app import brl

    c['valor_formatado'] = brl(Decimal(c['valor_centavos']) / 100)
    c['rotulo'], c['tom'] = ESTADOS[c['estado']]
    c['link'] = None
    if c['estado'] == 'aberta':
        if c['expirado']:
            c['rotulo'], c['tom'] = 'Link vencido', 'wait'
        elif not c['saldo_compativel']:
            c['rotulo'], c['tom'] = 'Saldo alterado', 'wait'
        else:
            c['link'] = checkout_url(c['url'])


def _url_lista(movimento=None, **kwargs):
    params = {k: v for k, v in kwargs.items() if v}
    if movimento:
        params['movimento'] = str(movimento)
    return BASE + ('?' + urlencode(params) if params else '')


@router.get(BASE, response_class=HTMLResponse)
def painel(request: Request, movimento: uuid.UUID | None = None, q: str = '', estado: str = '', pagina: int = 1):
    from .app import env_of, render

    ctx = _ctx(request)
    q, estado = q.strip()[:100], estado if estado in ESTADOS else ''
    busca = '%' + q + '%'
    condicao = (" AND (%s::uuid IS NULL OR m.id=%s) AND (%s='' OR c.estado=%s) "
                "AND (%s='' OR m.nome ILIKE %s OR c.referencia ILIKE %s)")
    with env_of(ctx) as env, env.conn.cursor(row_factory=S.dict_row) as cur:
        args = (env.company_id, movimento, movimento, estado, estado, q, busca, busca)
        total = cur.execute('SELECT count(*) AS n' + _COBRANCAS + condicao, args).fetchone()['n']
        limite = 30
        pagina = min(max(1, pagina), max(1, (total + limite - 1) // limite))
        inicio = (pagina - 1) * limite
        cobrancas = cur.execute(
            _COLUNAS + _COBRANCAS + condicao + ' ORDER BY c.criado_em DESC, c.id DESC LIMIT %s OFFSET %s',
            (*args, limite, inicio)).fetchall()
    for c in cobrancas:
        _apresentar(c)
    facetas = []
    if q:
        facetas.append({'kind': 'search', 'label': q, 'remove': _url_lista(movimento, estado=estado)})
    if estado:
        facetas.append({'kind': 'filter', 'label': ESTADOS[estado][0], 'remove': _url_lista(movimento, q=q)})
    filtros = [(valor, info[0], _url_lista(movimento, q=q, estado=valor if valor != estado else ''))
               for valor, info in ESTADOS.items()]
    return render(request, 'infinitepay.html', ctx, cobrancas=cobrancas, facetas=facetas, filtros=filtros,
                  busca_oculta={'movimento': str(movimento) if movimento else '', 'estado': estado},
                  q=q, estado=estado,
                  movimento=movimento, lista=_url_lista(movimento), total=total,
                  primeiro=inicio + 1 if total else 0, ultimo=min(inicio + limite, total),
                  anterior=_url_lista(movimento, q=q, estado=estado, pagina=pagina - 1) if pagina > 1 else None,
                  proxima=_url_lista(movimento, q=q, estado=estado, pagina=pagina + 1)
                  if inicio + limite < total else None)


@router.get(BASE + '/novo', response_class=HTMLResponse)
def novo(request: Request, movimento: uuid.UUID | None = None):
    from .app import brl, env_of, render

    ctx = _ctx(request)
    if movimento is None:
        return RedirectResponse(BASE, status_code=303)
    with env_of(ctx) as env:
        fat = env['fin.movimento'].browse([movimento])
        if not S.configuracao_para_fatura(env, fat):
            raise HTTPException(404, 'Fatura não disponível para geração de link InfinitePay.')
        nome_fatura = fat.nome
        titulos = S.parcelas_para_checkout(env, fat)
    for t in titulos:
        t['saldo_formatado'] = brl(t['saldo'])
    return render(request, 'infinitepay_novo.html', ctx, titulos=titulos,
                  movimento=movimento, nome_fatura=nome_fatura, lista=_url_lista(movimento))


@router.get(BASE + '/cobrancas/{rid}', response_class=HTMLResponse)
def ficha(request: Request, rid: uuid.UUID):
    from .app import brl, env_of, installed_modules, render

    ctx = _ctx(request)
    with env_of(ctx) as env, env.conn.cursor(row_factory=S.dict_row) as cur:
        c = cur.execute(_COLUNAS + _COBRANCAS + ' AND c.id=%s', (env.company_id, rid)).fetchone()
        if not c:
            raise HTTPException(404, 'Cobrança não encontrada na empresa ativa.')
        _apresentar(c)
        email = E.preparar(env, c, formula_brl=brl, instalado='mooduo_email' in installed_modules(env.conn))
    return render(request, 'infinitepay_ficha.html', ctx, c=c, email=email, lista=_url_lista(c['movimento_id']))


@router.post(BASE + '/cobrancas/{rid}/email')
async def enviar_email(request: Request, rid: uuid.UUID):
    from .app import brl, env_of, installed_modules, toast

    ctx = _ctx(request)
    form = await request.form()
    try:
        with env_of(ctx) as env:
            novo_email = E.enfileirar(env, rid, form.get('destino_confirmado'), formula_brl=brl,
                                      instalado='mooduo_email' in installed_modules(env.conn))
        toast(request, 'success', 'E-mail colocado na fila.' if novo_email else 'O e-mail desta cobrança já foi registrado.')
    except InfinitePayErro as exc:
        toast(request, 'error', str(exc))
    return RedirectResponse(f'{BASE}/cobrancas/{rid}', status_code=303)


@router.post(BASE + '/gerar/{linha_id}')
def gerar(request: Request, linha_id: uuid.UUID, movimento: uuid.UUID | None = None):
    from .app import env_of, toast

    ctx = _ctx(request)
    if movimento is None:
        toast(request, 'error', 'Abra a fatura para gerar seu link de pagamento.')
        return RedirectResponse(BASE, status_code=303)
    try:
        with env_of(ctx) as env:
            rid = S.reservar(env, linha_id, movimento_id=movimento)
    except InfinitePayErro as exc:
        toast(request, 'error', str(exc))
        return RedirectResponse(BASE + '/novo' + ('?movimento=' + str(movimento) if movimento else ''),
                                status_code=303)
    # A intenção foi confirmada. O mesmo lock protege o botão, outro clique e o agendador.
    S.enviar_cobranca(ctx['company_id'], rid)
    return RedirectResponse(f'{BASE}/cobrancas/{rid}', status_code=303)


@router.post(BASE + '/contas/{rid}/testar')
def testar_credenciais(request: Request, rid: uuid.UUID):
    from .app import env_of, toast
    ctx = _ctx(request)
    try:
        with env_of(ctx) as env:
            _conta_da_empresa(env, rid)
            mensagem = S.testar_credenciais(env)
        toast(request, 'success', mensagem)
    except InfinitePayErro as exc:
        toast(request, 'error', str(exc))
    return RedirectResponse(f'{BASE}/contas/{rid}', status_code=303)


@router.get(BASE + '/contas')
def contas(request: Request):
    _ctx(request)
    return list_page(request, 'infinitepay.config', '', [], '', None, 0)


@router.post(BASE + '/reconsultar/{rid}')
def reconsultar(request: Request, rid: uuid.UUID):
    from .app import env_of
    ctx = _ctx(request)
    with env_of(ctx) as env:
        env.conn.execute("UPDATE infinitepay_evento SET estado='fila',tentativas=0,proxima_em=now() "
                         "WHERE cobranca_id=%s AND company_id=%s AND estado='divergencia' AND pagamento_id IS NULL",
                         (rid, env.company_id))
    return RedirectResponse(f'{BASE}/cobrancas/{rid}', status_code=303)


def _conta_da_empresa(env, rid):
    rec = env['infinitepay.config'].browse([rid])
    if not rec:
        raise InfinitePayErro('Conta InfinitePay inacessível nesta empresa.')
    return rec


@router.get(BASE + '/contas/{rid}/chave', response_class=HTMLResponse)
def alterar_chave(request: Request, rid: uuid.UUID):
    from .app import env_of, render, toast
    ctx = _ctx(request)
    with env_of(ctx) as env:
        try:
            nome = _conta_da_empresa(env, rid).display_name
        except InfinitePayErro as exc:
            toast(request, 'error', str(exc))
            return RedirectResponse(BASE + '/contas', status_code=303)
    return render(request, 'infinitepay_chave.html', ctx, rid=rid, nome=nome)


@router.post(BASE + '/contas/{rid}/chave')
async def gravar_chave(request: Request, rid: uuid.UUID):
    from .app import env_of, toast
    ctx = _ctx(request)
    form = await request.form()
    valor = form.get('chave_api') or ''
    try:
        with env_of(ctx) as env:
            rec = _conta_da_empresa(env, rid)
            acao = K.definir(env, rec._records[0]['company_id'], valor)
        toast(request, 'success', 'Chave da API ' + ('alterada.' if acao == 'alterar' else 'cadastrada.'))
    except InfinitePayErro as exc:      # mensagens do módulo nunca trazem o valor digitado
        toast(request, 'error', str(exc))
        return RedirectResponse(f'{BASE}/contas/{rid}/chave', status_code=303)
    return RedirectResponse(f'{BASE}/contas/{rid}', status_code=303)


@router.post(BASE + '/contas/{rid}/chave/remover')
def remover_chave(request: Request, rid: uuid.UUID):
    from .app import env_of, toast
    ctx = _ctx(request)
    try:
        with env_of(ctx) as env:
            rec = _conta_da_empresa(env, rid)
            apagou = K.remover(env, rec._records[0]['company_id'])
        toast(request, 'success' if apagou else 'error',
              'Chave da API removida.' if apagou else 'Esta empresa não tinha chave cadastrada.')
    except InfinitePayErro as exc:
        toast(request, 'error', str(exc))
    return RedirectResponse(f'{BASE}/contas/{rid}', status_code=303)


@router.get(BASE + '/contas/novo')
def nova_conta(request: Request):
    _ctx(request)
    return form_new(request, 'infinitepay.config')


@router.post(BASE + '/contas')
async def criar_conta(request: Request):
    _ctx(request)
    return await form_create(request, 'infinitepay.config')


@router.get(BASE + '/contas/{rid}')
def abrir_conta(request: Request, rid: uuid.UUID):
    _ctx(request)
    return form_open(request, 'infinitepay.config', rid)


@router.post(BASE + '/contas/{rid}')
async def salvar_conta(request: Request, rid: uuid.UUID):
    _ctx(request)
    return await form_save(request, 'infinitepay.config', rid)


@router.post('/api/infinitepay/aviso/{company_id}')
async def aviso(request: Request, company_id: uuid.UUID):
    # Não depende da sessão ou da empresa selecionada no navegador.
    raw = await request.body()
    if len(raw) > 32768:
        raise HTTPException(413)
    try:
        import json
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise InfinitePayErro('Aviso inválido.')
        # Sem assinatura no webhook: nunca confiar no payload. Registra e
        # confirma na hora via payment_check; só baixa com paid=true e
        # valor conferindo (ver servico.processar_evento).
        resultado = S.verificar_agora(
            company_id, body.get('order_nsu'), body.get('transaction_nsu'),
            body.get('invoice_slug') or body.get('slug'))
    except (ValueError, InfinitePayErro):
        raise HTTPException(400, 'Aviso inválido') from None
    if resultado == 'pendente':
        # Ainda não confirmado (ou API fora do ar): 400 para a InfinitePay
        # reenviar; o evento também fica na fila para reconsulta automática.
        raise HTTPException(400, 'Pagamento ainda não confirmado; reenvie o aviso')
    return JSONResponse({'accepted': True, 'resultado': resultado})


@router.get(BASE + '/retorno/{company_id}', response_class=HTMLResponse)
def retorno(company_id: uuid.UUID, order_nsu: str = '', transaction_nsu: str = '',
            slug: str = '', invoice_slug: str = ''):
    # Fallback: os parâmetros da URL só disparam a conferência server-side
    # (payment_check). Nunca são prova de pagamento por si só.
    slug = slug or invoice_slug
    resultado = 'sem_dados'
    if order_nsu and transaction_nsu and slug:
        try:
            resultado = S.verificar_agora(company_id, order_nsu, transaction_nsu, slug)
        except InfinitePayErro:
            resultado = 'desconhecido'
    from html import escape
    from urllib.parse import urlencode
    if resultado == 'concluido':
        titulo, texto = 'Pagamento confirmado', 'Recebemos a confirmação da InfinitePay e o título foi baixado. Obrigado!'
        acao = ''
    elif resultado == 'divergencia':
        titulo = 'Pagamento em conferência'
        texto = 'A InfinitePay respondeu, mas o valor não confere com o título. Nossa equipe vai conferir; guarde o comprovante.'
        acao = ''
    else:
        titulo = 'Aguardando confirmação'
        texto = ('Ainda não recebemos a confirmação da InfinitePay. Se você já pagou, '
                 'aguarde alguns instantes e verifique de novo — não pague outra vez.')
        if order_nsu and transaction_nsu and slug:
            qs = urlencode({'order_nsu': order_nsu, 'transaction_nsu': transaction_nsu, 'slug': slug})
            acao = f'<p><a href="{BASE}/retorno/{company_id}?{escape(qs, quote=True)}">Verificar de novo</a></p>'
        else:
            acao = ''
    return HTMLResponse('<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
                        '<meta name="viewport" content="width=device-width, initial-scale=1">'
                        f'<title>{titulo}</title><main style="font-family:system-ui;max-width:32rem;'
                        f'margin:3rem auto;padding:0 1rem"><h1>{titulo}</h1><p>{texto}</p>{acao}</main></html>')
