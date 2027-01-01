"""PDV › Controle de caixa: a mesma tela para todos os tipos de caixa (PDV, balcão, recebimento, comandas, outros).

* ``/pdv/controle``: os caixas da loja com o tipo, quem abriu e o dinheiro na gaveta; abrir caixa; últimos turnos.
* ``/pdv/controle/sessao/{id}``: o turno aberto: sangria, suprimento, transferência (banco ou outro caixa),
  recebimento de títulos (crediário, boletos, OS, pacotes) e os movimentos do turno.
* ``/pdv/controle/sessao/{id}/fechar``: conferência por forma (sistema x contado = diferença) e fechamento.
* ``/pdv/controle/sessao/{id}/relatorio``: relatório do turno (leitura X com o caixa aberto, fechamento depois).
* ``/pdv/controle/os/{ordem}``: atalho "Receber no caixa" da OS (serviços e pet shop): abre o turno de balcão ou de
  recebimento do usuário com os títulos da OS; ``/os/{ordem}/lancar`` lança o recebimento da OS ainda aberta.

A venda continua na tela do PDV (``/pdv/caixa/{id}``). O caixa com computador vinculado só opera naquele computador
(mesma regra do PDV); caixa sem computador (recebimento no escritório, por exemplo) opera em qualquer um.
"""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_pos_base import caixa as C
from ..addons.mooduo_pos_base import terminal as T
from ..orm import Filter
from . import pdv_terminal as PT

router = APIRouter()


def _brl(valor) -> str:
    """Valor em reais nas mensagens ao operador: R$ 1.234,50 (e não R$ 1234.50)."""
    from .app import brl

    return brl(valor)
BASE = "/pdv/controle"


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _uuid(valor):
    try:
        return uuid.UUID(str(valor))
    except (ValueError, TypeError):
        raise C.CaixaErro("Registro inválido.") from None


def _valor(texto, rotulo="Valor") -> Decimal:
    s = str(texto or "").strip().replace("R$", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        v = Decimal(s or "0")
    except InvalidOperation:
        raise C.CaixaErro(f"{rotulo}: use um valor como 150,00.") from None
    if not v.is_finite():
        raise C.CaixaErro(f"{rotulo}: use um valor como 150,00.")
    return v.quantize(Decimal("0.01"))


def _checar_computador(request: Request, env, caixa_id) -> None:
    """Caixa com computador vinculado só opera no computador dele (a mesma regra do PDV)."""
    caixa = env["fin.caixa"].browse([caixa_id])
    if not caixa:
        raise C.CaixaErro("Este caixa não existe nesta loja.")
    C.exigir_loja_ativa_no_lab(env, caixa)
    if caixa.terminal_id:
        motivo = T.verificar_acesso(env, PT.token_do_pedido(request), caixa.id)
        if motivo:
            raise C.CaixaErro(motivo)


def _remoto(env, remoto) -> bool:
    """Fechar de outro computador: só o gerente, e só quando pedido (``remoto=1``)."""
    if str(remoto or "") != "1":
        return False
    if not T.pode_gerenciar_caixas(env):
        raise C.CaixaErro("Só o administrador ou o gerente do PDV pode fechar um caixa a partir de outro computador.")
    return True


def _sessao(env, sessao_id):
    s = env["fin.sessao_caixa"].browse([_uuid(sessao_id)])
    if not s:
        raise C.CaixaErro("Sessão de caixa não encontrada.")
    C.exigir_loja_ativa_no_lab(env, s)
    return s


def _acao(request: Request, fn, sucesso, volta):
    env_of, erro, load_context, _render, toast = _web()
    ctx = load_context(request)
    resultado = None
    try:
        if not ctx.get("company_id"):
            raise C.CaixaErro("Escolha a loja no topo. O caixa é de uma empresa.")
        with env_of(ctx) as env:
            resultado = fn(env, ctx)
        texto = sucesso(resultado) if callable(sucesso) else sucesso
        if texto:
            toast(request, "success", texto)
        destino = volta(resultado) if callable(volta) else volta
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", C.MENSAGEM_FINANCEIRO_LAB if isinstance(exc, C.CaixaFinanceiroEmRevisao) else erro(exc))
        destino = volta(None) if callable(volta) else volta
    return RedirectResponse(destino, status_code=303)


def _ultimos_turnos(env, limite=15) -> list[dict]:
    saida = []
    for s in env["fin.sessao_caixa"].search(Filter.eq("estado", "fechada"), order="aberta_em desc", limit=limite):
        cx = env["fin.caixa"].browse([s.caixa_id])
        dif = sum((Decimal(str(c.valor_contado or 0)) - Decimal(str(c.valor_sistema or 0))
                   for c in env["fin.sessao_forma"].search(Filter.eq("sessao_id", s.id), limit=200)), Decimal("0"))
        saida.append({"id": str(s.id), "caixa": f"{cx.codigo} {cx.nome}" if cx else "", "aberta_em": s.aberta_em,
                      "fechada_em": s.fechada_em, "diferenca": dif.quantize(Decimal("0.01"))})
    return saida


# ------------------------------------------------------------------ painel
@router.get(BASE, response_class=HTMLResponse)
def painel(request: Request, os: str = ""):
    env_of, _erro, load_context, render, _toast = _web()
    ctx = load_context(request)
    if not ctx.get("company_id"):
        return render(request, "caixa_controle.html", ctx, modo="painel", sem_empresa=True, caixas=[], turnos=[],
                      tipos=C.TIPOS_CAIXA, sugeridos=[])
    with env_of(ctx) as env:
        caixas = C.painel(env)
        turnos = _ultimos_turnos(env)
        sugeridos = C.tipos_da_empresa(env)
        gerente = T.pode_gerenciar_caixas(env)
    try:
        os_id = str(uuid.UUID(os)) if os else ""
    except ValueError:
        os_id = ""
    return render(request, "caixa_controle.html", ctx, modo="painel", sem_empresa=False, caixas=caixas, turnos=turnos,
                  tipos=C.TIPOS_CAIXA, sugeridos=sugeridos, rotulos=dict(C.TIPOS_CAIXA), os_id=os_id,
                  gerente=gerente)


@router.post(BASE + "/{caixa_id}/abrir")
def abrir(request: Request, caixa_id: str, fundo: str = Form("0")):
    def fn(env, ctx):
        cid = _uuid(caixa_id)
        _checar_computador(request, env, cid)
        return C.abrir(env, cid, _valor(fundo, "Fundo de troco"), ctx["user"]["id"],
                       token_terminal=PT.token_do_pedido(request))

    return _acao(request, fn, "Caixa aberto.",
                 lambda s: f"{BASE}/sessao/{s.id}?imprimir=abertura:{s.id}" if s is not None else BASE)


# ------------------------------------------------------------------ turno aberto
@router.get(BASE + "/sessao/{sessao_id}", response_class=HTMLResponse)
def sessao(request: Request, sessao_id: str, q: str = "", os: str = ""):
    env_of, erro, load_context, render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            s = _sessao(env, sessao_id)
            if s.estado != "aberta":
                return RedirectResponse(f"{BASE}/sessao/{s.id}/relatorio", status_code=303)
            _checar_computador(request, env, s.caixa_id)
            rel = C.relatorio(env, s.id)
            da_os = None
            financeiro_revisao = C.financeiro_em_revisao(env)
            if financeiro_revisao:
                # O turno próprio continua visível, mas não consulta nem oferece
                # operações financeiras cuja fronteira ainda não foi revisada.
                rel["capacidades"]["recebe_titulos"] = False
                for movimento in rel["movimentos"]:
                    movimento["estornavel"] = False
            if os and rel["capacidades"]["recebe_titulos"]:
                r = C.receber_ordem(env, _uuid(os), ctx["user"]["id"])
                da_os = {"id": str(r["ordem"].id), "nome": r["ordem"].nome, "valor": r["valor_os"],
                         "estado": r["ordem"].estado, "fatura_id": str(r["fatura_id"]) if r["fatura_id"] else "",
                         "titulos": r["titulos"]}
            if da_os is not None:
                titulos = da_os["titulos"]
            else:
                titulos = C.titulos_em_aberto(env, q) if rel["capacidades"]["recebe_titulos"] else []
            formas = [{"id": str(f.id), "nome": f.nome, "tipo": f.tipo} for f in env["pgto.forma"].search(
                Filter.and_(Filter.eq("ativo", True), Filter.eq("company_id", env.company_id)), order="nome", limit=50)
                if (f.tipo or "") != "crediario"]
            destinos = C.destinos_de_transferencia(env, s.id)
            pode_dispensar = C.pode_dispensar_encargos(env)
        return render(request, "caixa_controle.html", ctx, modo="sessao", rel=rel, titulos=titulos, formas=formas,
                      destinos=destinos, q=q, chave=str(uuid.uuid4()), da_os=da_os, pode_dispensar=pode_dispensar,
                      financeiro_revisao=C.MENSAGEM_FINANCEIRO_LAB if financeiro_revisao else "")
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
        return RedirectResponse(BASE, status_code=303)


def _no_turno(request, sessao_id, fazer, sucesso, imprimir: str | None = None):
    def fn(env, ctx):
        s = _sessao(env, sessao_id)
        _checar_computador(request, env, s.caixa_id)
        return fazer(env, ctx, s)

    volta = f"{BASE}/sessao/{sessao_id}"
    return _acao(request, fn, sucesso,
                 lambda r: f"{volta}?imprimir={imprimir}:{r.id}" if (r is not None and imprimir) else volta)


@router.post(BASE + "/sessao/{sessao_id}/sangria")
def sangria(request: Request, sessao_id: str, valor: str = Form(...), motivo: str = Form("")):
    return _no_turno(request, sessao_id, lambda env, ctx, s: C.sangria(env, s.id, _valor(valor), motivo,
                                                                         ctx["user"]["id"]),
                     "Sangria registrada.", "sangria")


@router.post(BASE + "/sessao/{sessao_id}/suprimento")
def suprimento(request: Request, sessao_id: str, valor: str = Form(...), motivo: str = Form("")):
    return _no_turno(request, sessao_id, lambda env, ctx, s: C.suprimento(env, s.id, _valor(valor), motivo,
                                                                            ctx["user"]["id"]),
                     "Suprimento registrado.", "suprimento")


@router.post(BASE + "/sessao/{sessao_id}/transferir")
def transferir(request: Request, sessao_id: str, valor: str = Form(...), destino: str = Form(""),
               motivo: str = Form("")):
    return _no_turno(request, sessao_id, lambda env, ctx, s: C.transferir(env, s.id, _valor(valor), destino, motivo,
                                                                            ctx["user"]["id"]),
                     "Transferência registrada.", "sangria")


@router.post(BASE + "/sessao/{sessao_id}/receber")
def receber(request: Request, sessao_id: str, parcela_id: str = Form(...), forma_id: str = Form(""),
            valor: str = Form(""), chave: str = Form(""), juros: str = Form(""), multa: str = Form(""),
            os: str = Form("")):
    def fazer(env, ctx, s):
        return C.receber_titulo(env, s.id, _uuid(parcela_id), forma_id or None,
                                _valor(valor) if str(valor).strip() else None, ctx["user"]["id"], chave or None,
                                juros=_valor(juros, "Juros") if str(juros).strip() else None,
                                multa=_valor(multa, "Multa") if str(multa).strip() else None)

    def ok(r):
        if r is None:
            return None
        extra = f" (juros {_brl(r.juros)}, multa {_brl(r.multa)})" if (r.juros or r.multa) else ""
        return f"Recebido {_brl(r.valor)}{extra}."

    def fn(env, ctx):
        s = _sessao(env, sessao_id)
        _checar_computador(request, env, s.caixa_id)
        return fazer(env, ctx, s)

    volta = f"{BASE}/sessao/{sessao_id}" + (f"?os={_uuid(os)}" if os.strip() else "")
    return _acao(request, fn, ok, volta)


# ------------------------------------------------------------------ atalho da ordem de serviço
@router.get(BASE + "/os/{ordem_id}")
def receber_os(request: Request, ordem_id: str):
    """Botão "Receber no caixa" da OS (também a do pet shop): abre o turno de balcão ou de recebimento do usuário já
    com os títulos da OS. Sem caixa aberto, leva ao painel com a orientação para abrir um."""
    env_of, erro, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        if not ctx.get("company_id"):
            raise C.CaixaErro("Escolha a loja no topo. O caixa é de uma empresa.")
        with env_of(ctx) as env:
            r = C.receber_ordem(env, _uuid(ordem_id), ctx["user"]["id"])
        if r["sessao"] is None:
            toast(request, "warning", "Você não tem caixa de balcão ou de recebimento aberto. Abra um caixa aqui e "
                                      "volte à OS para receber.")
            return RedirectResponse(f"{BASE}?os={_uuid(ordem_id)}", status_code=303)
        return RedirectResponse(f"{BASE}/sessao/{r['sessao'].id}?os={_uuid(ordem_id)}", status_code=303)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", C.MENSAGEM_FINANCEIRO_LAB if isinstance(exc, C.CaixaFinanceiroEmRevisao) else erro(exc))
        return RedirectResponse(f"/servicos/{ordem_id}", status_code=303)


@router.post(BASE + "/os/{ordem_id}/lancar")
def lancar_os(request: Request, ordem_id: str):
    """OS ainda aberta: lança o recebimento (fatura de cliente), pelo mesmo caminho do botão Receber da OS, e volta ao
    caixa com as parcelas dela para receber."""
    def fn(env, ctx):
        r = C.receber_ordem(env, _uuid(ordem_id), ctx["user"]["id"], lancar=True)
        if r["sessao"] is not None:
            _checar_computador(request, env, r["sessao"].caixa_id)
        return r

    def volta(r):
        if r and r["sessao"] is not None:
            return f"{BASE}/sessao/{r['sessao'].id}?os={_uuid(ordem_id)}"
        return f"{BASE}/os/{ordem_id}"

    return _acao(request, fn, lambda r: "Recebimento da OS lançado. Receba as parcelas abaixo." if r else None, volta)


@router.post(BASE + "/sessao/{sessao_id}/estornar/{movimento_id}")
def estornar(request: Request, sessao_id: str, movimento_id: str, motivo: str = Form("")):
    return _no_turno(request, sessao_id, lambda env, ctx, s: C.estornar_recebimento(env, _uuid(movimento_id), motivo,
                                                                                      ctx["user"]["id"]),
                     "Recebimento estornado. A parcela voltou a ficar em aberto.")


# ------------------------------------------------------------------ fechamento e relatório
@router.get(BASE + "/sessao/{sessao_id}/fechar", response_class=HTMLResponse)
def conferencia(request: Request, sessao_id: str, remoto: str = ""):
    env_of, erro, load_context, render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            s = _sessao(env, sessao_id)
            de_fora = _remoto(env, remoto)
            if not de_fora:
                _checar_computador(request, env, s.caixa_id)
            elif s.estado != "aberta":
                raise C.CaixaErro("Este turno já foi fechado.")
            linhas = C.previa_fechamento(env, s.id)
            ja = {str(l["forma_id"]) for l in linhas}
            outras = [{"id": str(f.id), "nome": f.nome} for f in env["pgto.forma"].search(
                Filter.and_(Filter.eq("ativo", True), Filter.eq("company_id", env.company_id)), order="nome", limit=50)
                if str(f.id) not in ja and (f.tipo or "") != "crediario"]
            rel = C.relatorio(env, s.id)
            computador = T._nome_terminal(env, env["fin.caixa"].browse([s.caixa_id]).terminal_id) if de_fora else ""
        return render(request, "caixa_controle.html", ctx, modo="fechar", rel=rel, linhas=linhas, outras=outras,
                      remoto=de_fora, computador=computador)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
        return RedirectResponse(BASE if str(remoto) == "1" else f"{BASE}/sessao/{sessao_id}", status_code=303)


@router.post(BASE + "/sessao/{sessao_id}/fechar")
async def fechar(request: Request, sessao_id: str):
    form = await request.form()

    remoto = str(form.get("remoto") or "") == "1"

    def fn(env, ctx):
        s = _sessao(env, sessao_id)
        de_fora = _remoto(env, form.get("remoto"))
        if not de_fora:
            _checar_computador(request, env, s.caixa_id)
        contagens = {}
        for k, v in form.multi_items():
            if k.startswith("contado_"):
                contagens[_uuid(k[len("contado_"):])] = _valor(v, "Valor contado")
        if de_fora:
            return T.fechar_de_outro_computador(env, s.id, contagens, form.get("justificativa"), ctx["user"]["id"])
        return C.fechar_sessao(env, s.id, contagens, ctx["user"]["id"])

    def ok(linhas):
        dif = sum((l["diferenca"] for l in linhas), Decimal("0"))
        return f"Caixa fechado. Diferença total {_brl(dif)}."

    volta_erro = f"{BASE}/sessao/{sessao_id}/fechar" + ("?remoto=1" if remoto else "")
    return _acao(request, fn, ok, lambda r: (f"{BASE}/sessao/{sessao_id}/relatorio?imprimir=fechamento:{sessao_id}"
                                             if r is not None else volta_erro))


@router.get(BASE + "/sessao/{sessao_id}/relatorio", response_class=HTMLResponse)
def relatorio(request: Request, sessao_id: str):
    env_of, erro, load_context, render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            rel = C.relatorio(env, _uuid(sessao_id))
        return render(request, "caixa_controle.html", ctx, modo="relatorio", rel=rel)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", erro(exc))
        return RedirectResponse(BASE, status_code=303)
