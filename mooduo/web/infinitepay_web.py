"""Telas administrativas e recepção pública de avisos sem confiar no aviso para dar baixa."""
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from mooduo import db
from mooduo.addons.mooduo_infinitepay import servico as S
from mooduo.addons.mooduo_infinitepay.cliente import InfinitePayErro
from .records import CONFIG, _admin_cfg, form_create, form_new, form_open, form_save, list_page

router = APIRouter()
BASE = '/infinitepay'
CONFIG['infinitepay.config'] = _admin_cfg(
    BASE + '/contas', 'Contas InfinitePay', 'conta InfinitePay', 'contas InfinitePay', 'Cadastrar conta')


def _ctx(request):
    from .app import load_context
    ctx = load_context(request)
    if not ctx['user']['is_admin']:
        raise HTTPException(403, 'Somente administradores financeiros podem operar esta integração no piloto.')
    return ctx


@router.get(BASE, response_class=HTMLResponse)
def painel(request: Request, movimento: uuid.UUID | None = None):
    from decimal import Decimal
    from .app import brl, env_of, render
    ctx = _ctx(request)
    with env_of(ctx) as env:
        with env.conn.cursor(row_factory=S.dict_row) as cur:
            cobrancas = cur.execute('SELECT * FROM infinitepay_cobranca WHERE company_id=%s ORDER BY criado_em DESC LIMIT 100',
                                    (env.company_id,)).fetchall()
            titulos = cur.execute("SELECT l.id,m.nome,p.numero,p.saldo FROM fin_movimento_linha l "
                                  "JOIN fin_movimento m ON m.id=l.movimento_id JOIN fin_parcela p ON p.id=l.parcela_id "
                                  "WHERE l.company_id=%s AND m.tipo='venda' AND m.estado='lancado' "
                                  "AND NOT coalesce(m.estornado,false) AND m.estorno_de IS NULL "
                                  "AND l.tipo_linha='contrapartida' AND p.saldo>=1 "
                                  "AND (%s::uuid IS NULL OR m.id=%s) ORDER BY p.vencimento LIMIT 100",
                                  (env.company_id, movimento, movimento)).fetchall()
    for c in cobrancas:
        c['valor_formatado'] = brl(Decimal(c['valor_centavos']) / 100)
    for t in titulos:
        t['saldo_formatado'] = brl(t['saldo'])
    return render(request, 'infinitepay.html', ctx, cobrancas=cobrancas, titulos=titulos)


@router.post(BASE + '/gerar/{linha_id}')
def gerar(request: Request, linha_id: uuid.UUID):
    from .app import env_of, toast
    ctx = _ctx(request)
    try:
        with env_of(ctx) as env:
            S.reservar(env, linha_id)
        toast(request, 'success', 'Cobrança na fila. O link aparecerá após a geração pelo agendador.')
    except InfinitePayErro as exc:
        toast(request, 'error', str(exc))
    return RedirectResponse(BASE, status_code=303)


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
    return RedirectResponse(BASE, status_code=303)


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
        with db.pooled_env(user_id=None, company_id=company_id, company_ids=[company_id]) as env:
            S.registrar_aviso(env, body)
    except (ValueError, InfinitePayErro):
        raise HTTPException(400, 'Aviso inválido') from None
    return JSONResponse({'accepted': True})


@router.get(BASE + '/retorno/{company_id}', response_class=HTMLResponse)
def retorno(company_id: uuid.UUID, order_nsu: str = '', transaction_nsu: str = '', slug: str = ''):
    # Retorno apenas enfileira conferência; nunca confirma um pagamento por parâmetros do navegador.
    if order_nsu and transaction_nsu and slug:
        try:
            with db.pooled_env(user_id=None, company_id=company_id, company_ids=[company_id]) as env:
                S.registrar_aviso(env, {'order_nsu': order_nsu, 'transaction_nsu': transaction_nsu, 'slug': slug})
        except InfinitePayErro:
            pass
    return HTMLResponse('<!doctype html><html lang="pt-BR"><meta charset="utf-8">'
                        '<title>Pagamento em verificação</title><h1>Pagamento em verificação</h1>'
                        '<p>A confirmação será enviada ao financeiro após a conferência com a InfinitePay.</p></html>')
