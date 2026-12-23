"""Ações da fatura e dos pedidos: confirmar, faturar, lançar, cancelar e estornar."""

from __future__ import annotations

import uuid
from decimal import Decimal
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from ..addons.mooduo_fatura.servico import (FaturaErro, cancelar, confirmar_compra, confirmar_venda, estornar_movimento,
                                            faturar_venda, lancar)
from ..addons.mooduo_fatura.servico import aviso_de_credito, confirmar_e_faturar_venda
from ..orm import Filter
from .app import brl, env_of, friendly_error, load_context, render, toast
from .fatura_smart import botoes_fiscais_fatura
from .records import CONFIG
from .regras_venda import limpar_fatura_cliente, validar_confirmacao_venda

router = APIRouter()


def _aberta(rec, campo: str):
    mov = rec.env["fin.movimento"].search(Filter.and_(
        Filter.eq(campo, rec.id), Filter.is_null("estorno_de"), Filter.not_in("estado", ["cancelado"])), limit=1)
    return mov or None


def _botoes_infinitepay(rec) -> list[dict]:
    from .app import installed_modules

    if (rec.tipo != "venda" or rec.estado != "lancado" or rec.estornado or rec.estorno_de
            or "mooduo_infinitepay" not in installed_modules(rec.env.conn)):
        return []
    uid = rec.env.user_id
    if uid and not rec.env.conn.execute(
            "SELECT 1 FROM core_user WHERE id=%s AND is_admin AND ativo", (uid,)).fetchone():
        return []
    from ..addons.mooduo_infinitepay.servico import parcelas_para_checkout

    if not parcelas_para_checkout(rec.env, rec):
        return []
    return [{"url": f"/infinitepay/novo?movimento={rec.id}",
             "label": "Link de pagamento InfinitePay", "method": "get"}]


def botoes_venda(rec) -> list[dict]:
    base = f"/vendas/{rec.id}"
    out = []
    if rec.estado == "rascunho":
        out.append({"url": base + "/confirmar-faturar", "label": "Confirmar e faturar", "primary": True,
                    "confirm": "O pedido é confirmado e a fatura de cliente nasce em rascunho.",
                    "confirm_title": "Confirmar e faturar?"})
        out.append({"url": base + "/confirmar", "label": "Só confirmar",
                    "confirm": "O pedido fica confirmado. A fatura nasce no passo seguinte.",
                    "confirm_title": "Confirmar o pedido?"})
    if rec.estado == "rascunho":
        from ..addons.mooduo_fatura import promocoes

        try:
            cotacao = promocoes.cotar(rec.env, rec)
        except ValueError as exc:
            for b in out:
                b["confirm"] = str(exc)
        else:
            if cotacao:
                for b in out:
                    b["url"] += "?promocao_token=" + cotacao["token"]
                    b["confirm"] = (f"Preço anterior: {brl(cotacao['antes'])}. "
                                    f"Desconto: {brl(cotacao['desconto'])}. "
                                    f"Total com promoção: {brl(cotacao['total'])}. "
                                    "Confirme os valores para gerar a fatura em rascunho.")
                    b["confirm_title"] = "Aceitar a promoção e confirmar?"
    mov = _aberta(rec, "venda_id")
    if rec.estado == "confirmado" and not mov:
        out.append({"url": base + "/faturar", "label": "Gerar fatura", "primary": True})
    if mov:
        out.append({"url": f"/financeiro/movimentos/{mov.id}", "label": "Abrir fatura", "method": "get",
                    "primary": rec.estado != "rascunho"})
        if mov.estado == "lancado" and not mov.estornado:
            out.append({"url": base + "/devolucao", "label": "Devolução de Venda", "method": "get"})
    if rec.estado == "confirmado" and not mov:
        from ..addons.mooduo_fatura import promocoes

        if promocoes.cancelavel_sem_faturamento(rec.env, rec):
            out.append({"url": base + "/cancelar-promocao", "label": "Cancelar pedido",
                        "confirm": "A reserva da promoção será liberada. O pedido não poderá ser reaberto.",
                        "confirm_title": "Cancelar pedido promocional?"})
    out.append({"url": base + "/pdf", "label": "Imprimir", "method": "get"})
    return out


_NFCE_AGUARDANDO = ("assinada", "retorno_desconhecido", "contingencia")


def _cupom_aguardando(env, movimento_id):
    return env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("company_id", env.company_id), Filter.eq("documento", "nfce"),
        Filter.eq("origem_modelo", "fin.movimento"), Filter.eq("origem_id", str(movimento_id)),
        Filter.in_("situacao", list(_NFCE_AGUARDANDO))), order="criado_em desc", limit=1)


def _botoes_nfe(rec) -> list[dict]:
    """NF-e abre para conferência; NFC-e da fatura lançada pode ser emitida aqui."""
    from .app import installed_modules

    env = rec.env
    if (rec.tipo not in ("venda", "devolucao_venda", "devolucao_compra")
            or rec.estado not in ("rascunho", "lancado") or rec.estornado or rec.estorno_de
            or "mooduo_fiscal_br" not in installed_modules(env.conn)):
        return []
    from ..addons.mooduo_fiscal_br import servico as fiscal

    out, lancado = [], rec.estado == "lancado"
    docs = (("nfe", "Abrir NF-e", "Ver NF-e", "DANFE"),)
    if rec.tipo == "venda":
        docs = (("nfe", "Abrir NF-e", "Ver NF-e", "DANFE"),
                ("nfce", "Conferir cupom", "Ver cupom", "Imprimir cupom"))
    for doc, abrir, ver, pdf in docs:
        if (doc == "nfce" and rec.company_id != env.company_id) or not fiscal.habilitado(env, doc):
            continue
        emitida = env["fiscal.emitido"].search(Filter.and_(
            Filter.eq("company_id", rec.company_id), Filter.eq("origem_modelo", "fin.movimento"), Filter.eq("origem_id", str(rec.id)),
            Filter.eq("documento", doc), Filter.eq("situacao", "autorizada")), limit=1)
        if emitida:
            rid = emitida.id
            out.append({"url": f"/fiscal/{rid}", "label": ver, "method": "get", "primary": lancado and not out})
            if doc != "nfce" or emitida.xml_autorizado:
                out.append({"url": f"/fiscal/{rid}/danfe", "label": pdf, "method": "get", "target": "_blank"})
        elif doc == "nfce" and lancado:
            pendente = _cupom_aguardando(env, rec.id)
            if pendente:
                out.append({"url": f"/fiscal/{pendente.id}", "label": "Consultar cupom", "method": "get"})
                continue
            out.append({"url": f"/financeiro/movimentos/{rec.id}/emitir-nfce", "label": "Emitir cupom",
                        "method": "post", "primary": not out,
                        "emitindo": "Emitindo o cupom fiscal. Aguardando a resposta da SEFAZ…"})
        else:
            qs = "" if doc == "nfe" else "?documento=nfce"
            label = abrir
            if rec.tipo in ("devolucao_venda", "devolucao_compra") and doc == "nfe":
                label = "Gerar/Emitir NF-e de devolu\u00e7\u00e3o"
            out.append({"url": f"/fiscal/fatura/{rec.id}{qs}", "label": label, "method": "get",
                        "primary": lancado and not out})
    out.extend(_botoes_nfse(rec, fiscal, lancado))
    return out


def _botoes_nfse(rec, fiscal, lancado: bool) -> list[dict]:
    """NFS-e Nacional: só aparece se a fatura tem linha de serviço e a empresa está habilitada para NFS-e."""
    env = rec.env
    if not fiscal.habilitado(env, "nfse_nacional"):
        return []
    from ..addons.mooduo_fiscal_br import faturamento

    from .fiscal_nfse_web import botoes_nfse

    tem_servico = bool(faturamento._linhas_da_fatura(env, rec.id, servicos=True))
    producao = fiscal.ambiente_configurado(env) == 1
    texto = ("Será emitida a NFS-e desta fatura em PRODUÇÃO, com valor fiscal." if producao else
             "Será emitida a NFS-e desta fatura em HOMOLOGAÇÃO (teste, sem valor fiscal).")
    emitir = ({"url": f"/fiscal/fatura/{rec.id}/emitir-nfse", "label": "Emitir NFS-e", "primary": lancado,
               "confirm": texto + " Soma as linhas de serviço da fatura.", "confirm_title": "Emitir a NFS-e?"}
              if tem_servico else None)
    # com NFS-e autorizada: "Ver NFS-e" (e "Cancelar NFS-e" para gerente/administrador); rejeitada: "Tentar de novo"
    return botoes_nfse(env, rec.id, emitir)


def botoes_compra(rec) -> list[dict]:
    base = f"/compras/{rec.id}"
    out = []
    if rec.estado == "rascunho":
        out.append({"url": base + "/confirmar", "label": "Confirmar", "primary": True,
                    "confirm": "Confirma o pedido e gera a fatura de fornecedor em rascunho.",
                    "confirm_title": "Confirmar a compra?"})
    mov = _aberta(rec, "compra_id")
    if mov:
        out.append({"url": f"/financeiro/movimentos/{mov.id}", "label": "Abrir fatura", "method": "get",
                    "primary": True})
        if mov.estado == "lancado" and not mov.estornado:
            out.append({"url": base + "/devolucao", "label": "Devolução de Compra", "method": "get"})
    out.append({"url": base + "/pdf", "label": "Imprimir", "method": "get"})
    return out


def _pede_justificativa_financeiro(rec) -> bool:
    from mooduo.addons.mooduo_settings.justificativa import pede_justificativa

    return pede_justificativa(rec.env, "financeiro.exigir_justificativa")


def _botoes_devolucao(rec) -> list[dict]:
    """Devolução de Venda/Compra a partir da fatura lançada; na própria devolução, link para a fatura original."""
    if rec.devolucao_de_id:
        return [{"url": f"/financeiro/movimentos/{rec.devolucao_de_id}", "label": "Ver fatura original", "method": "get"}]
    if rec.tipo in ("venda", "compra"):
        slug, nome = ("devolucao-venda", "Devolução de Venda") if rec.tipo == "venda" else ("devolucao-compra", "Devolução de Compra")
        return [{"url": f"/{slug}/nova/{rec.id}", "label": nome, "method": "get"}]
    return []


def botoes_movimento(rec) -> list[dict]:
    base = f"/financeiro/movimentos/{rec.id}"
    pede = _pede_justificativa_financeiro(rec)
    if rec.estado == "rascunho":
        return [
            {"url": base + "/lancar", "label": "Lançar", "primary": True},
            *_botoes_nfe(rec),
            {"url": base + "/cancelar", "label": "Cancelar", "justificativa": pede,
             "confirm": "O rascunho será cancelado.", "confirm_title": "Cancelar este lançamento?"},
        ]
    if rec.estado == "lancado" and not rec.estornado and not rec.estorno_de:
        aviso = ("Será criado um lançamento invertido. Se esta fatura já foi paga, o pagamento também é estornado "
                 "e a parcela volta ao estado anterior." if rec.tipo != "lancamento" else
                 "O lançamento invertido devolve o valor à parcela. A fatura volta a ficar em aberto.")
        return [*_botoes_infinitepay(rec), *_botoes_nfe(rec), *_botoes_devolucao(rec),
                {"url": base + "/estornar", "label": "Estornar", "justificativa": pede,
                 "confirm": aviso + " O original permanece no histórico.",
                 "confirm_title": "Estornar o lançamento?"}]
    if rec.estorno_de:
        return [{"url": f"/financeiro/movimentos/{rec.estorno_de}", "label": "Ver original", "method": "get"}]
    return []


def _garantir_pagamentos(env):
    from ..addons.mooduo_settings import pagamento

    pagamento.garantir_padroes(env)


CONFIG["venda.pedido"]["antes_form"] = _garantir_pagamentos
CONFIG["compra.pedido"]["antes_form"] = _garantir_pagamentos
CONFIG["fin.movimento"]["antes_form"] = _garantir_pagamentos
def botoes_carrinho(rec) -> list[dict]:
    if not rec or not rec.id:
        return []
    from ..addons.mooduo_entregas import acesso as entregas

    base = f"/carrinhos/{rec.id}"
    out = []
    # App Entregas ligado: registrar e concluir é de quem tem o app; cancelar e reabrir, só do Administrador dele.
    env = getattr(rec, "env", None)
    app = env is not None and entregas.ligado_no_env(env)
    registra = not app or entregas.pode_registrar(env)
    cancela = not app or entregas.pode_cancelar(env)
    if rec.estado in ("pendente", "parcial"):
        feito = "entregue" if rec.tipo == "entrega" else "recebido"
        coisa = "a entrega" if rec.tipo == "entrega" else "o recebimento"
        if app and registra:
            out.append({"url": f"/entregas/carrinhos/{rec.id}/registrar", "method": "get", "modal": "entregas", "primary": True,
                        "label": "Registrar entrega" if rec.tipo == "entrega" else "Registrar recebimento"})
        if registra:
            out.append({"url": base + "/concluir", "label": "Marcar tudo como " + feito, "primary": not app,
                        "confirm": f"Todos os itens ficam {feito}s. Não gera lançamento contábil.", "confirm_title": f"Concluir {coisa}?"})
        if cancela:
            out.append({"url": base + "/cancelar", "label": "Cancelar", "confirm": f"{coisa.capitalize()} sai do controle. Dá para reabrir.",
                        "confirm_title": f"Cancelar {coisa}?"})
    elif rec.estado == "cancelado" and cancela:
        out.append({"url": base + "/reabrir", "label": "Reabrir", "primary": True})
    if rec.venda_id:
        out.append({"url": f"/vendas/{rec.venda_id}", "label": "Abrir o pedido", "method": "get"})
    if rec.compra_id:
        out.append({"url": f"/compras/{rec.compra_id}", "label": "Abrir o pedido", "method": "get"})
    return out


CONFIG["ped.carrinho"]["flow_buttons"] = botoes_carrinho
CONFIG["venda.pedido"]["flow_buttons"] = botoes_venda
CONFIG["compra.pedido"]["flow_buttons"] = botoes_compra
CONFIG["fin.movimento"]["flow_buttons"] = botoes_movimento
CONFIG["fin.movimento"]["smart_buttons"] = botoes_fiscais_fatura


def _origem(request, model: str, rid, nome) -> None:
    """Guarda de onde a fatura foi aberta: o módulo e o caminho (Pedidos de venda / PED… / fatura), como no Odoo."""
    cfg = CONFIG[model]
    request.session["app_origem"] = "vendas" if model == "venda.pedido" else "compras"
    request.session["app_origem_path"] = "/financeiro/movimentos"
    request.session["crumb_origem"] = [[cfg["title"], cfg["base"]], [nome or "", f"{cfg['base']}/{rid}"]]


def _acao(request, model: str, rid: uuid.UUID, fn, ok: str, *, destino=None, aviso=None):
    ctx = load_context(request)
    base = CONFIG[model]["base"]
    volta = f"{base}/{rid}"
    alerta = None
    try:
        with env_of(ctx) as env:
            rec = env[model].browse([rid])
            if not rec:
                raise FaturaErro("Registro não encontrado nesta empresa.")
            nome_ped = rec.nome
            ok = ok(rec) if callable(ok) else ok
            res = fn(env, rec)
            alerta = aviso(env, rec) if aviso else None
            if destino and res:
                novo = destino(res)
                if novo:
                    volta = novo
                    if novo.startswith("/financeiro/") and model in ("venda.pedido", "compra.pedido"):
                        _origem(request, model, rid, nome_ped)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc))
    else:
        if alerta:
            toast(request, "warning", f"{ok} {alerta}")
        else:
            toast(request, "success", ok)
    return RedirectResponse(volta, status_code=303)


@router.post("/vendas/{rid}/confirmar")
def venda_confirmar(request: Request, rid: uuid.UUID):
    def confirmar(env, rec):
        validar_confirmacao_venda(env, rec)
        return confirmar_venda(env, rec, promocao_token=request.query_params.get("promocao_token"))

    return _acao(request, "venda.pedido", rid, confirmar, "Pedido confirmado.")


@router.post("/financeiro/movimentos/{rid}/emitir-nfe")
def fatura_emitir_nfe(request: Request, rid: uuid.UUID):
    """O botão antigo emitia na hora. Agora a fatura só abre a NF-e no Fiscal, para alterar antes de autorizar."""
    return RedirectResponse(f"/fiscal/fatura/{rid}", status_code=303)


@router.post("/financeiro/movimentos/{rid}/emitir-nfce")
def fatura_emitir_nfce(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_dfe.sefaz.certificado import ErroCertificado
    from ..addons.mooduo_fiscal_br import faturamento, servico as fiscal
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal
    from .app import installed_modules

    destino = f"/financeiro/movimentos/{rid}"
    ctx = load_context(request)
    request.session.pop("nfce_imprimir", None)
    aviso = impressao = None
    kind = "error"
    with env_of(ctx) as env:
        mov = env["fin.movimento"].browse([rid])
        if not mov or mov.company_id != env.company_id:
            aviso = "Fatura não encontrada na empresa ativa."
        elif mov.tipo != "venda" or mov.estado != "lancado" or mov.estornado or mov.estorno_de:
            aviso = "O cupom fiscal só pode ser emitido para uma fatura de venda lançada e não estornada."
        elif "mooduo_fiscal_br" not in installed_modules(env.conn) or not fiscal.habilitado(env, "nfce"):
            aviso = "A emissão de NFC-e não está habilitada nesta empresa."
        else:
            origem = ("fin.movimento", str(rid))
            faturamento.travar_emissao_nfce(env, origem)
            filtro = Filter.and_(Filter.eq("company_id", env.company_id), Filter.eq("documento", "nfce"),
                                 Filter.eq("origem_modelo", origem[0]), Filter.eq("origem_id", origem[1]))
            autorizada = Filter.and_(filtro, Filter.eq("situacao", "autorizada"))
            documentos = env["fiscal.emitido"]
            existente = documentos.search(autorizada, limit=1)
            em_andamento = _cupom_aguardando(env, rid)
            if existente:
                kind, aviso = "warning", "Já existe um cupom autorizado para esta fatura. Não foi emitido outro."
            elif em_andamento:
                kind, aviso = "warning", ("Já existe um cupom sem autorização confirmada. "
                                          "Confira a situação no Fiscal antes de tentar nova emissão.")
            else:
                try:
                    resultado = faturamento.emitir_fatura(
                        env, rid, documento="nfce", permitir_producao=fiscal.ambiente_configurado(env) == 1)
                except (ErroFiscal, ErroCertificado, NotImplementedError) as exc:
                    codigo = getattr(exc, "cstat", None)
                    detalhe = getattr(exc, "motivo", None) or str(exc)
                    aviso = f"Cupom sem autorização confirmada{f' ({codigo})' if codigo else ''}: {detalhe}"
                else:
                    doc = documentos.search(Filter.and_(autorizada, Filter.eq("chave", resultado.chave)), limit=1)
                    if resultado.situacao == "autorizada" and doc and doc.xml_autorizado:
                        # Só publicamos o prompt depois que a transação foi confirmada.
                        impressao = str(doc.id)
                    else:
                        kind, aviso = "warning", ("A autorização e o XML do cupom ainda não foram confirmados. "
                                                  "Confira a situação no Fiscal.")
    if aviso:
        toast(request, kind, aviso)
    elif impressao:
        request.session["nfce_imprimir"] = {"fatura": str(rid), "documento": impressao}
    return RedirectResponse(destino, status_code=303)


@router.post("/vendas/{rid}/confirmar-faturar")
def venda_confirmar_faturar(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    try:
        with env_of(ctx) as env:
            ped = env["venda.pedido"].browse([rid])
            if not ped:
                raise FaturaErro("Registro não encontrado nesta empresa.")
            validar_confirmacao_venda(env, ped)
            aviso = aviso_de_credito(env, ped)
            mov = confirmar_e_faturar_venda(env, ped, promocao_token=request.query_params.get("promocao_token"))
            nome_ped = ped.nome
            destino = f"/financeiro/movimentos/{mov.id}"
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc))
        return RedirectResponse(f"/vendas/{rid}", status_code=303)
    toast(request, "warning" if aviso else "success",
          "Pedido confirmado e fatura criada em rascunho." + (f" Atenção: {aviso}" if aviso else ""))
    _origem(request, "venda.pedido", rid, nome_ped)
    return RedirectResponse(destino, status_code=303)


def _abrir_faturas(request: Request, modelo: str, campo: str, rid: uuid.UUID):
    """O botão "Faturas" do pedido: uma fatura abre direto; várias abrem a lista filtrada pelo número do pedido."""
    ctx = load_context(request)
    base = CONFIG[modelo]["base"]
    with env_of(ctx) as env:
        ped = env[modelo].browse([rid])
        if not ped:
            return RedirectResponse(base, status_code=303)
        movs = list(env["fin.movimento"].search(Filter.and_(Filter.eq(campo, rid), Filter.not_in("estado", ["cancelado"])), order="data, id"))
        nome = ped.nome
    _origem(request, modelo, rid, nome)
    if len(movs) == 1:
        return RedirectResponse(f"/financeiro/movimentos/{movs[0].id}", status_code=303)
    if not movs:
        toast(request, "info", "Este pedido ainda não tem fatura.")
        return RedirectResponse(f"{base}/{rid}", status_code=303)
    return RedirectResponse(f"/financeiro/movimentos?q={quote(nome or '')}", status_code=303)


@router.post("/financeiro/lancamentos/gerar-comissao")
async def gerar_comissao(request: Request):
    """Itens do diário → comissões escolhidas viram fatura(s): baixa a provisão e passa o saldo para a conta do vendedor/comprador."""
    from ..addons.mooduo_fatura.servico import gerar_fatura_comissao

    ctx = load_context(request)
    form = await request.form()
    ids = [i for i in form.getlist("ids") if i]
    volta = form.get("back") or "/financeiro/lancamentos"
    if not ids:
        toast(request, "warning", "Escolha as comissões na lista.")
        return RedirectResponse(volta, status_code=303)
    try:
        with env_of(ctx) as env:
            faturas = gerar_fatura_comissao(env, [uuid.UUID(i) for i in ids])
            destino = f"/financeiro/movimentos/{faturas[0].id}" if len(faturas) == 1 else "/financeiro/movimentos?f=lancamentos"
            n = len(faturas)
    except Exception as exc:  # noqa: BLE001
        toast(request, "error", str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc))
        return RedirectResponse(volta, status_code=303)
    toast(request, "success", "Fatura de comissão criada em rascunho. Lance para baixar a provisão." if n == 1
          else f"{n} faturas de comissão criadas em rascunho (uma por pessoa). Lance cada uma para baixar a provisão.")
    return RedirectResponse(destino, status_code=303)


def _dec(txt):
    """Número digitado: aceita 1.234,56 e 1234.56."""
    t = (txt or "").strip().replace("R$", "").replace(" ", "")
    if not t:
        return None
    t = t.replace(".", "").replace(",", ".") if "," in t else t
    try:
        return Decimal(t)
    except Exception:  # noqa: BLE001
        raise FaturaErro("Valor inválido.") from None


def _txt(v) -> str:
    return f"{Decimal(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pagamento_ctx(env, rid, **extra):
    from ..addons.mooduo_fatura.servico import (acao_da_linha, boleto_da_parcela, conta_padrao_da_diferenca, contas_da_diferenca,
                                                diarios_de_pagamento, residual_da_linha, _hoje)

    ln = env["fin.movimento_linha"].browse([rid])
    if not ln or ln.tipo_linha != "contrapartida":
        return None
    mov = env["fin.movimento"].browse([ln.movimento_id])
    receber = acao_da_linha(mov.tipo, ln) == "receber"
    conta = env["fin.conta"].browse([ln.conta_id]) if ln.conta_id else None
    parceiro = env["core.parceiro"].browse([ln.parceiro_id]) if ln.parceiro_id else None
    parcela = env["fin.parcela"].browse([ln.parcela_id]) if ln.parcela_id else None
    residual = residual_da_linha(env, ln, mov)
    data = {"acao_titulo": "Receber" if receber else "Pagar", "receber": receber, "fatura_nome": mov.nome or "Fatura",
            "fatura_url": f"/financeiro/movimentos/{mov.id}", "parceiro_nome": parceiro.display_name if parceiro else "",
            "diarios": diarios_de_pagamento(env), "valor": _txt(residual), "residual": _txt(residual),
            "residual_num": str(residual), "conta_nome": f"{conta.codigo} {conta.nome}" if conta else "",
            "data": str(_hoje(env)), "diario_sel": "", "error": None,
            "parcela_id": str(parcela.id) if parcela else "", "parcela_txt": (
                f"Parcela {parcela.numero} · vence em {parcela.vencimento.strftime('%d/%m/%Y')}" if parcela else ""),
            "boleto": boleto_da_parcela(env, ln.parcela_id), "contas_dif": [(str(c.id), f"{c.codigo} {c.nome}")
                                                                           for c in contas_da_diferenca(env)],
            "conta_dif_sel": "", "diferenca_sel": "aberto",
            "conta_mais": str(getattr(conta_padrao_da_diferenca(env, receber, True), "id", "") or ""),
            "conta_menos": str(getattr(conta_padrao_da_diferenca(env, receber, False), "id", "") or ""), "fragment": False, "action": f"/financeiro/lancamentos/{rid}/pagamento"}
    data.update(extra)
    return data


@router.get("/financeiro/painel", response_class=HTMLResponse)
def painel_financeiro(request: Request):
    """Tela inicial do Financeiro: contas a pagar e a receber em aberto, com o total de cada uma."""
    from ..addons.mooduo_fatura.servico import contas_em_aberto

    ctx = load_context(request)
    with env_of(ctx) as env:
        n = contas_em_aberto(env)
        dados = {k: {"total": brl(v["total"]), "quantidade": v["quantidade"]} for k, v in n.items()}
    return render(request, "financeiro_painel.html", ctx, pagar=dados["pagar"], receber=dados["receber"])


@router.get("/financeiro/lancamentos/{rid}/pagamento", response_class=HTMLResponse)
def pagamento_form(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    modal = request.query_params.get("modal") == "1"
    with env_of(ctx) as env:
        data = _pagamento_ctx(env, rid, fragment=modal,
                              action=f"/financeiro/lancamentos/{rid}/pagamento" + ("?modal=1" if modal else ""))
        if data is None:
            toast(request, "error", "Só a linha a pagar ou a receber da fatura tem pagamento.")
            return RedirectResponse("/financeiro/movimentos", status_code=303)
        return render(request, "pagamento_form.html", ctx, **data)


@router.post("/financeiro/lancamentos/{rid}/pagamento")
async def pagamento_salvar(request: Request, rid: uuid.UUID):
    import datetime as dt

    from ..addons.mooduo_fatura.servico import pagar_ou_receber, salvar_boleto

    ctx = load_context(request)
    modal = request.query_params.get("modal") == "1"
    form = await request.form()
    so_boleto = form.get("acao") == "boleto"
    volta = "/financeiro/movimentos"
    try:
        arquivo = form.get("boleto_pdf")
        conteudo = await arquivo.read() if arquivo is not None and getattr(arquivo, "filename", "") else b""
        with env_of(ctx) as env:
            ln = env["fin.movimento_linha"].browse([rid])
            volta = f"/financeiro/movimentos/{ln.movimento_id}" if ln else volta
            if ln and ln.parcela_id and ("boleto_codigo" in form or conteudo):     # o boleto fica mesmo se a baixa falhar
                salvar_boleto(env, ln.parcela_id, form.get("boleto_codigo"), conteudo, getattr(arquivo, "filename", None))
        if not so_boleto:
            with env_of(ctx) as env:
                conta_dif = form.get("conta_diferenca_id") or ""
                pagar_ou_receber(env, rid, uuid.UUID(form.get("diario_id") or ""), dt.date.fromisoformat(form.get("data") or ""),
                                 _dec(form.get("valor")), form.get("diferenca") or "aberto",
                                 uuid.UUID(conta_dif) if conta_dif else None)
    except Exception as exc:  # noqa: BLE001
        with env_of(ctx) as env:
            data = _pagamento_ctx(env, rid, error=str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc),
                                  diario_sel=form.get("diario_id") or "", data=form.get("data") or "",
                                  valor=form.get("valor") or "", conta_dif_sel=form.get("conta_diferenca_id") or "",
                                  diferenca_sel=form.get("diferenca") or "aberto", fragment=modal,
                                  action=f"/financeiro/lancamentos/{rid}/pagamento" + ("?modal=1" if modal else ""))
            if data is None:
                return RedirectResponse("/financeiro/movimentos", status_code=303)
            if form.get("boleto_codigo") is not None:
                data["boleto"] = {**data["boleto"], "codigo": form.get("boleto_codigo") or ""}
            resp = render(request, "pagamento_form.html", ctx, **data)
            resp.status_code = 422
            return resp
    toast(request, "success", "Boleto salvo." if so_boleto else
          "Baixa feita: o lançamento de banco foi criado e o saldo da parcela foi atualizado.")
    return JSONResponse({"ok": True}) if modal else RedirectResponse(volta, status_code=303)


def _boleto_ctx(env, rid, **extra):
    """Código de barras e PDF do boleto da parcela da linha a pagar/receber (o boleto mora no item do diário)."""
    from ..addons.mooduo_fatura.servico import boleto_da_parcela

    ln = env["fin.movimento_linha"].browse([rid])
    if not ln or ln.tipo_linha != "contrapartida" or not ln.parcela_id:
        return None
    mov = env["fin.movimento"].browse([ln.movimento_id])
    parceiro = env["core.parceiro"].browse([ln.parceiro_id]) if ln.parceiro_id else None
    parcela = env["fin.parcela"].browse([ln.parcela_id])
    data = {"fatura_nome": mov.nome or "Fatura", "fatura_url": f"/financeiro/movimentos/{mov.id}",
            "parceiro_nome": parceiro.display_name if parceiro else "", "parcela_id": str(parcela.id),
            "parcela_txt": f"Parcela {parcela.numero} · vence em {parcela.vencimento.strftime('%d/%m/%Y')}",
            "boleto": boleto_da_parcela(env, ln.parcela_id), "error": None, "fragment": False,
            "action": f"/financeiro/lancamentos/{rid}/boleto"}
    data.update(extra)
    return data


@router.get("/financeiro/lancamentos/{rid}/boleto", response_class=HTMLResponse)
def boleto_form(request: Request, rid: uuid.UUID):
    ctx = load_context(request)
    modal = request.query_params.get("modal") == "1"
    with env_of(ctx) as env:
        data = _boleto_ctx(env, rid, fragment=modal, action=f"/financeiro/lancamentos/{rid}/boleto" + ("?modal=1" if modal else ""))
        if data is None:
            toast(request, "error", "Só a linha a pagar ou a receber de uma fatura tem boleto.")
            return RedirectResponse("/financeiro/lancamentos", status_code=303)
        return render(request, "boleto_form.html", ctx, **data)


@router.post("/financeiro/lancamentos/{rid}/boleto")
async def boleto_salvar(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fatura.servico import salvar_boleto

    ctx = load_context(request)
    modal = request.query_params.get("modal") == "1"
    form = await request.form()
    volta = "/financeiro/lancamentos"
    try:
        arquivo = form.get("boleto_pdf")
        conteudo = await arquivo.read() if arquivo is not None and getattr(arquivo, "filename", "") else b""
        with env_of(ctx) as env:
            ln = env["fin.movimento_linha"].browse([rid])
            if not ln or not ln.parcela_id:
                raise FaturaErro("Só a linha a pagar ou a receber de uma fatura tem boleto.")
            volta = f"/financeiro/movimentos/{ln.movimento_id}"
            salvar_boleto(env, ln.parcela_id, form.get("boleto_codigo"), conteudo, getattr(arquivo, "filename", None))
    except Exception as exc:  # noqa: BLE001
        with env_of(ctx) as env:
            data = _boleto_ctx(env, rid, error=str(exc) if isinstance(exc, FaturaErro) else friendly_error(exc), fragment=modal,
                               action=f"/financeiro/lancamentos/{rid}/boleto" + ("?modal=1" if modal else ""))
            if data is None:
                return RedirectResponse("/financeiro/lancamentos", status_code=303)
            data["boleto"] = {**data["boleto"], "codigo": form.get("boleto_codigo") or ""}
            resp = render(request, "boleto_form.html", ctx, **data)
            resp.status_code = 422
            return resp
    toast(request, "success", "Boleto salvo.")
    return JSONResponse({"ok": True}) if modal else RedirectResponse(volta, status_code=303)


@router.get("/financeiro/parcelas/{pid}/boleto")
def boleto_pdf(request: Request, pid: uuid.UUID):
    """Abre o PDF do boleto guardado na parcela."""
    ctx = load_context(request)
    with env_of(ctx) as env:
        b = next(iter(env["fin.parcela_boleto"].search(Filter.eq("parcela_id", pid), limit=1)), None)
        if b is None or not b.pdf:
            return Response("Esta parcela não tem PDF de boleto.", status_code=404)
        conteudo, nome = bytes(b.pdf), (b.nome or "boleto.pdf").replace('"', "")
    return Response(conteudo, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{nome}"'})


@router.post("/carrinhos/{rid}/concluir")
def carrinho_concluir(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fatura.servico import concluir_carrinho

    return _acao(request, "ped.carrinho", rid, _com_acesso_de_entregas("concluir", concluir_carrinho),
                 lambda r: "Entrega concluída." if r.tipo == "entrega" else "Recebimento concluído.")


@router.post("/carrinhos/{rid}/cancelar")
def carrinho_cancelar(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fatura.servico import cancelar_carrinho

    return _acao(request, "ped.carrinho", rid, _com_acesso_de_entregas("cancelar", cancelar_carrinho),
                 lambda r: "Entrega cancelada." if r.tipo == "entrega" else "Recebimento cancelado.")


@router.post("/carrinhos/{rid}/reabrir")
def carrinho_reabrir(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fatura.servico import reabrir_carrinho

    return _acao(request, "ped.carrinho", rid, _com_acesso_de_entregas("reabrir", reabrir_carrinho),
                 lambda r: "Entrega reaberta." if r.tipo == "entrega" else "Recebimento reaberto.")


def _com_acesso_de_entregas(acao: str, fn):
    """Com o app Entregas ligado, a ação passa pelo grupo dele (cancelar e reabrir só o Administrador); sem o app, igual."""
    from ..addons.mooduo_entregas import acesso as entregas

    def rodar(env, rec):
        entregas.conferir(env, acao)
        return fn(env, rec)

    return rodar


def _abrir_carrinho(request: Request, modelo: str, campo: str, rid: uuid.UUID, app: str):
    ctx = load_context(request)
    base = CONFIG[modelo]["base"]
    with env_of(ctx) as env:
        car = env["ped.carrinho"].search(Filter.eq(campo, rid), limit=1)
        destino = f"/carrinhos/{car.id}?app={app}" if car else f"{base}/{rid}"
    if destino.startswith(base):
        toast(request, "info", "Este pedido ainda não tem carrinho. Ele nasce quando o pedido é confirmado.")
    return RedirectResponse(destino, status_code=303)


@router.get("/vendas/{rid}/carrinho")
def venda_carrinho(request: Request, rid: uuid.UUID):
    return _abrir_carrinho(request, "venda.pedido", "venda_id", rid, "vendas")


@router.get("/compras/{rid}/carrinho")
def compra_carrinho(request: Request, rid: uuid.UUID):
    return _abrir_carrinho(request, "compra.pedido", "compra_id", rid, "compras")


@router.get("/vendas/{rid}/faturas")
def venda_faturas(request: Request, rid: uuid.UUID):
    return _abrir_faturas(request, "venda.pedido", "venda_id", rid)


@router.get("/compras/{rid}/faturas")
def compra_faturas(request: Request, rid: uuid.UUID):
    return _abrir_faturas(request, "compra.pedido", "compra_id", rid)


@router.get("/vendas/{rid}/imprimir", response_class=HTMLResponse)
def venda_imprimir(request: Request, rid: uuid.UUID):
    return _imprimir(request, "venda.pedido", rid)


@router.get("/compras/{rid}/imprimir", response_class=HTMLResponse)
def compra_imprimir(request: Request, rid: uuid.UUID):
    return _imprimir(request, "compra.pedido", rid)


def _imprimir(request, modelo: str, rid):
    ctx = load_context(request)
    cfg = CONFIG[modelo]
    with env_of(ctx) as env:
        ped = env[modelo].browse([rid])
        if not ped:
            toast(request, "error", "Pedido não encontrado nesta empresa.")
            return RedirectResponse(cfg["base"], status_code=303)
        from ..addons.mooduo_settings.relatorio import conteudo_do_relatorio

        doc = conteudo_do_relatorio(env, modelo, ped)
        nome = ped.display_name
    return render(request, "relatorio_pagina.html", ctx, titulo=doc["titulo"], nome=nome,
                  rotulo=cfg["title"], base=cfg["base"], corpo=doc["html"], css_pagina=doc["css"],
                  pdf=f"{cfg['base']}/{rid}/pdf")


def _pdf(request, modelo: str, rid):
    ctx = load_context(request)
    cfg = CONFIG[modelo]
    with env_of(ctx) as env:
        ped = env[modelo].browse([rid])
        if not ped:
            toast(request, "error", "Pedido não encontrado nesta empresa.")
            return RedirectResponse(cfg["base"], status_code=303)
        from ..addons.mooduo_settings.relatorio import pdf_do_relatorio

        conteudo, nome = pdf_do_relatorio(env, modelo, ped)
    # A barra do número (PED/2026/00002) não entra em nome de arquivo no Windows.
    # O arquivo sai PED_2026_00002 - <id>.pdf, com o número inteiro e o id.
    arquivo = nome.replace("\\", "_").replace("/", "_").replace('"', "")
    return Response(conteudo, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"{arquivo}\"; filename*=UTF-8''{quote(arquivo)}",
    })


@router.get("/vendas/{rid}/pdf")
def venda_pdf(request: Request, rid: uuid.UUID):
    return _pdf(request, "venda.pedido", rid)


@router.get("/compras/{rid}/pdf")
def compra_pdf(request: Request, rid: uuid.UUID):
    return _pdf(request, "compra.pedido", rid)


@router.post("/vendas/{rid}/faturar")
def venda_faturar(request: Request, rid: uuid.UUID):
    return _acao(request, "venda.pedido", rid, faturar_venda, "Fatura de cliente criada em rascunho.",
                 destino=lambda mov: f"/financeiro/movimentos/{mov.id}")


@router.post("/vendas/{rid}/cancelar-promocao")
def venda_cancelar_promocao(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fatura import promocoes

    return _acao(request, "venda.pedido", rid, promocoes.cancelar_sem_faturamento,
                 "Pedido cancelado; reserva da promoção liberada.")


@router.post("/compras/{rid}/confirmar")
def compra_confirmar(request: Request, rid: uuid.UUID):
    return _acao(request, "compra.pedido", rid, confirmar_compra, "Pedido confirmado. A fatura ficou em rascunho.",
                 destino=lambda mov: f"/financeiro/movimentos/{mov.id}" if mov else None)


@router.post("/financeiro/movimentos/{rid}/lancar")
def movimento_lancar(request: Request, rid: uuid.UUID):
    def lancar_pela_interface(env, rec):
        limpar_fatura_cliente(env, {}, rec)
        return lancar(env, rec)

    return _acao(request, "fin.movimento", rid, lancar_pela_interface, "Lançamento confirmado.")


@router.post("/financeiro/movimentos/{rid}/cancelar")
async def movimento_cancelar(request: Request, rid: uuid.UUID):
    form = await request.form()
    texto = str(form.get("justificativa") or "")
    return _acao(request, "fin.movimento", rid, lambda env, rec: cancelar(env, rec, justificativa=texto),
                 "Rascunho cancelado.")


def _estornar(env, rec, justificativa: str | None = None):
    """A devolução de venda/compra desfaz também o estoque e o financeiro dela; os demais lançamentos só se invertem."""
    if rec.devolucao_de_id and not rec.estorno_de:
        from ..addons.mooduo_fatura.devolucao import estornar_devolucao

        return estornar_devolucao(env, rec.id, justificativa)
    return estornar_movimento(env, rec, **({"justificativa": justificativa} if justificativa else {}))


@router.post("/financeiro/movimentos/{rid}/estornar")
async def movimento_estornar(request: Request, rid: uuid.UUID):
    form = await request.form()
    texto = str(form.get("justificativa") or "")
    return _acao(request, "fin.movimento", rid,
                 lambda env, rec: _estornar(env, rec, texto), "Estorno lançado.",
                 destino=lambda mov: f"/financeiro/movimentos/{mov.id}" if mov else None, aviso=_aviso_sem_baixa)


def _aviso_sem_baixa(env, rec) -> str | None:
    """Depois do estorno: recebimento ou pagamento da fatura sem baixa ficou em vigor (não é estornado nem lançado)."""
    from ..addons.mooduo_fatura.conciliacao_card_razao import aviso_pagamentos_sem_baixa, pagamentos_sem_baixa

    mov = env["fin.movimento"].browse([rec.id])
    if not mov or not mov.estornado:
        return None
    return aviso_pagamentos_sem_baixa(pagamentos_sem_baixa(env, mov)) or None
