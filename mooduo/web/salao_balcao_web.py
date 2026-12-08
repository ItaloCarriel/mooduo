"""Telas do salão e da barbearia que ficam fora do formulário da comanda: pagamento no balcão (e, a seguir, a
confirmação do horário, a ficha da cliente e o relatório de comissão)."""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..addons.mooduo_service import balcao as BL
from ..addons.mooduo_service.servico import OsErro

router = APIRouter()


def _web():
    from .app import env_of, friendly_error, load_context, render, toast

    return env_of, friendly_error, load_context, render, toast


def _valor(texto) -> str:
    """Valor digitado em pt-BR (150,00 ou 1.250,50) para o decimal que o caixa entende; vazio fica vazio."""
    s = str(texto or "").strip().replace("R$", "").replace(" ", "")
    if not s:
        return ""
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        v = Decimal(s)
    except InvalidOperation:
        raise OsErro("Valor inválido: use um número como 150,00.") from None
    if not v.is_finite():
        raise OsErro("Valor inválido: use um número como 150,00.")
    return str(v.quantize(Decimal("0.01")))


def _reais(v) -> str:
    return "R$ " + f"{Decimal(str(v or 0)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _so_balcao(env):
    from ..addons.mooduo_service.acesso import pode_receber_pagamento

    if not pode_receber_pagamento(env):
        raise OsErro("O pagamento é feito pela recepção ou pelo gerente.")


def _acao(request: Request, fn, ok, volta: str):
    env_of, friendly_error, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        if not ctx.get("company_id"):
            raise OsErro("Escolha a loja no topo.")
        with env_of(ctx) as env:
            _so_balcao(env)
            resultado = fn(env, ctx)
            if isinstance(resultado, str) and resultado.startswith("/"):
                volta = resultado
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, (OsErro, ValueError)) else friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", ok(resultado) if callable(ok) else ok)
    return RedirectResponse(volta, status_code=303)


@router.get("/servicos/{rid}/pagamento", response_class=HTMLResponse)
def pagamento_pagina(request: Request, rid: uuid.UUID):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _so_balcao(env)
            ordem = env["svc.ordem"].browse([rid])
            if not ordem:
                raise OsErro("Comanda não encontrada nesta empresa.")
            st = BL.situacao(env, ordem, ctx["user"]["id"])
            sessao = st.pop("sessao")
            caixa = env["fin.caixa"].browse([sessao.caixa_id]) if sessao else None
            info = {"id": ordem.id, "nome": ordem.nome, "cliente": ordem.cliente_nome or "", "estado": ordem.estado}
            formas = [{"id": f.id, "nome": f.nome} for f in BL.formas_de_balcao(env)]
            caixas = [{"id": c.id, "nome": c.nome} for c in BL.caixas_para_abrir(env)]
            pode = BL.pode_receber(env, ordem)
            caixa_nome = caixa.nome if caixa else ""
            from ..views import ramo_do_env

            barbearia = ramo_do_env(env) == "barbearia"
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc))
        return RedirectResponse("/servicos", status_code=303)
    return render(request, "servicos_pagamento.html", ctx, os=info, st=st, formas=formas, caixas=caixas,
                  caixa_nome=caixa_nome, pode=pode, chave=str(uuid.uuid4()), barbearia=barbearia)


@router.post("/servicos/{rid}/pagamento/caixa")
def pagamento_abrir_caixa(request: Request, rid: uuid.UUID, caixa_id: str = Form(""), fundo: str = Form("")):
    from .caixa_controle_web import _checar_computador

    def abrir(env, ctx):
        cid = uuid.UUID(caixa_id) if caixa_id else None
        if cid:
            _checar_computador(request, env, cid)
        BL.abrir_caixa(env, ctx["user"]["id"], _valor(fundo) or 0, cid)

    return _acao(request, abrir, "Caixa aberto. Já dá para receber.", f"/servicos/{rid}/pagamento")


@router.post("/servicos/{rid}/pagamento")
def pagamento_receber(request: Request, rid: uuid.UUID, forma_1: str = Form(""), valor_1: str = Form(""),
                      forma_2: str = Form(""), valor_2: str = Form(""), forma_3: str = Form(""),
                      valor_3: str = Form(""), chave: str = Form(""), entregue: str = Form("")):
    def receber(env, ctx):
        pares = [(forma_1, valor_1), (forma_2, valor_2), (forma_3, valor_3)]
        pagos = []
        for f, v in pares:
            if f and str(v).strip():
                pagos.append((uuid.UUID(f), _valor(v)))
        return BL.receber_no_balcao(env, rid, pagos, ctx["user"]["id"], chave, _valor(entregue) or None)

    def aviso(st):
        troco = st["troco"] if st else 0
        texto = "Pagamento recebido." + (f" Troco: {_reais(troco)}." if troco > 0 else "")
        nfse = (st or {}).get("nfse")                      # NFS-e automática (opcional), tentada depois da baixa
        if nfse:
            texto += f" {nfse}." if "não emitida" not in nfse else \
                f" {nfse}. O pagamento ficou registrado: abra a comanda e emita a NFS-e de novo pelo botão dela."
        return texto

    return _acao(request, receber, aviso, f"/servicos/{rid}/pagamento")


@router.post("/servicos/{rid}/pagamento/fechar")
def pagamento_fechar_sem_receber(request: Request, rid: uuid.UUID):
    """Fecha a comanda e lança a fatura sem receber agora (fiado, cobrança depois)."""
    from ..addons.mooduo_service import servico as SV

    def fechar(env, ctx):
        ordem = env["svc.ordem"].browse([rid])
        if not ordem:
            raise OsErro("Comanda não encontrada nesta empresa.")
        SV.receber(env, ordem)

    return _acao(request, fechar, "Comanda fechada. O valor ficou a receber na fatura.", f"/servicos/{rid}/pagamento")


# ------------------------------------------------------------------ agendamento: iniciar e finalizar e cobrar
@router.post("/servicos/agendamentos/{rid}/iniciar")
def horario_iniciar(request: Request, rid: uuid.UUID):
    """A cliente chegou: abre a comanda com o serviço do horário e leva para ela."""
    from ..addons.mooduo_service import agenda as AG

    def fazer(env, ctx):
        ag = env["svc.agendamento"].browse([rid])
        if not ag:
            raise OsErro("Agendamento não encontrado nesta empresa.")
        return f"/servicos/{AG.iniciar(env, ag).id}"

    return _acao(request, fazer, "Atendimento iniciado.", f"/servicos/agendamentos/{rid}")


@router.post("/servicos/agendamentos/{rid}/finalizar")
def horario_finalizar(request: Request, rid: uuid.UUID):
    """Termina o atendimento e abre a tela de pagamento da comanda."""
    from ..addons.mooduo_service import agenda as AG

    def fazer(env, ctx):
        ag = env["svc.agendamento"].browse([rid])
        if not ag:
            raise OsErro("Agendamento não encontrado nesta empresa.")
        return f"/servicos/{AG.finalizar(env, ag).id}/pagamento"

    return _acao(request, fazer, "Atendimento finalizado. Agora é só cobrar.", f"/servicos/agendamentos/{rid}")


# ------------------------------------------------------------------ recibo
@router.get("/servicos/{rid}/recibo", response_class=HTMLResponse)
def recibo_pagina(request: Request, rid: uuid.UUID):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _so_balcao(env)
            ordem = env["svc.ordem"].browse([rid])
            if not ordem:
                raise OsErro("Comanda não encontrada nesta empresa.")
            dados = BL.recibo(env, ordem)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc))
        return RedirectResponse("/servicos", status_code=303)
    return render(request, "servicos_recibo.html", ctx, r=dados, os_id=rid)


# ------------------------------------------------------------------ fechar o caixa do balcão
@router.get("/servicos/caixa-balcao/fechar", response_class=HTMLResponse)
def caixa_fechar_pagina(request: Request):
    env_of, _fe, load_context, render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _so_balcao(env)
            t = BL.turno_para_fechar(env, ctx["user"]["id"])
            dados = {"caixa": t["caixa"], "esperado": t["esperado"], "fundo": t["sessao"].fundo_troco or 0,
                     "linhas": [{"forma_id": str(l["forma_id"]), "nome": l["nome"], "sistema": l["valor_sistema"]}
                                for l in t["linhas"]]}
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc))
        return RedirectResponse("/servicos", status_code=303)
    return render(request, "servicos_caixa_fechar.html", ctx, t=dados)


@router.post("/servicos/caixa-balcao/fechar")
async def caixa_fechar(request: Request):
    form = await request.form()

    def fechar(env, ctx):
        contagens = {}
        for k, v in form.multi_items():
            if k.startswith("contado_") and str(v).strip():
                contagens[uuid.UUID(k[len("contado_"):])] = _valor(v)
        return BL.fechar_turno(env, ctx["user"]["id"], contagens)

    def aviso(linhas):
        dif = sum((l["diferenca"] for l in linhas), Decimal("0"))
        return "Caixa fechado. " + ("Conferiu certinho." if dif == 0 else f"Diferença total: {_reais(dif)}.")

    env_of, erro_amigavel, load_context, _render, toast = _web()
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            _so_balcao(env)
            resultado = fechar(env, ctx)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, (OsErro, ValueError)) else erro_amigavel(exc))
        return RedirectResponse("/servicos/caixa-balcao/fechar", status_code=303)
    toast(request, "success", aviso(resultado))
    return RedirectResponse("/servicos", status_code=303)
