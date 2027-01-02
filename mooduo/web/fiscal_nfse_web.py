"""NFS-e Nacional pela fatura: emite as linhas de serviço da fatura de cliente, cancela a nota autorizada e mostra a
rejeição na comanda e na fatura.

Toda emissão fiscal sai da fatura. A NF-e e a NFC-e têm tela de conferência própria (``fiscal_web``); a NFS-e emite direto,
depois da confirmação do botão, e o erro é capturado DENTRO da transação para a rejeição ficar gravada.
"""

from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..orm import Filter
from .app import env_of, load_context, toast
from .custo_fiscal_emitidos_lab import revisao_fiscal

router = APIRouter(dependencies=[Depends(revisao_fiscal)])


@router.post("/fiscal/fatura/{rid}/emitir-nfse")
def emitir_nfse_da_fatura(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_dfe.sefaz.certificado import ErroCertificado
    from ..addons.mooduo_fiscal_br import faturamento
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    ctx = load_context(request)
    resultado = erro = None
    with env_of(ctx) as env:
        if not env["fin.movimento"].browse([rid]):
            erro = "Fatura não encontrada nesta empresa."
        else:
            try:
                producao = fiscal.ambiente_configurado(env) == 1
                resultado = faturamento.emitir_fatura(env, rid, documento="nfse_nacional", permitir_producao=producao)
            except (ErroFiscal, ErroCertificado, NotImplementedError) as exc:
                codigo = getattr(exc, "cstat", None)
                erro = f"NFS-e não emitida{f' ({codigo})' if codigo else ''}: {getattr(exc, 'motivo', None) or exc}"
    if erro:
        toast(request, "error", erro)
        return RedirectResponse(f"/financeiro/movimentos/{rid}", status_code=303)
    with env_of(ctx) as env:
        doc = env["fiscal.emitido"].search(Filter.and_(Filter.eq("documento", "nfse_nacional"),
                                                       Filter.eq("origem_id", str(rid))), limit=1)
        destino = f"/fiscal/{doc.id}" if doc else "/fiscal"
    toast(request, "success", "NFS-e autorizada." if resultado.situacao == "autorizada" else f"NFS-e {resultado.situacao}.")
    return RedirectResponse(destino, status_code=303)


# --------------------------------------------------------------------------- NFS-e da comanda e da fatura: botões e aviso
# Valem em todo ramo, mas só aparecem quando a fatura tem NFS-e (ou linha de serviço, para emitir). Quem cancela:
# administrador, papel "gerente" em Acesso aos serviços ou um destes grupos.
GRUPOS_CANCELA_NFSE = tuple((cat, nome) for cat in ("barbearia", "salao", "refrigeracao", "oficina", "petshop", "servicos",
                                                     "financeiro", "fiscal")
                            for nome in ("Gerente", "Administrador"))
_CODIGO = re.compile(r"^\s*([A-Z]\d{3,4})\s*:\s*(.*)$", re.S)


def pode_cancelar_nfse(env) -> bool:
    """Gerente ou administrador (o cancelamento é irreversível e vai ao Portal Nacional)."""
    if not getattr(env, "user_id", None):
        return False                                         # rotina interna sem usuário: não é gente cancelando
    try:
        linha = env.conn.execute("SELECT is_admin FROM core_user WHERE id = %s", (env.user_id,)).fetchone()
        if linha and linha[0]:
            return True
        from ..addons.mooduo_service.acesso import papel_do_usuario

        if papel_do_usuario(env.conn, env.user_id, env.company_id, False)[0] == "gerente":
            return True
        import types

        from ..orm.acesso import Acesso

        ac = Acesso(types.SimpleNamespace(conn=env.conn, user_id=env.user_id))
        return any(ac.tem_grupo(cat, nome) for cat, nome in GRUPOS_CANCELA_NFSE)
    except Exception:  # noqa: BLE001 — sem como conferir: não libera
        return False


def nfse_da_fatura(env, movimento_id):
    """(autorizada, última) NFS-e Nacional da fatura. Sem o módulo fiscal: (None, None)."""
    if not movimento_id:
        return None, None
    try:
        base = Filter.and_(Filter.eq("origem_modelo", "fin.movimento"), Filter.eq("origem_id", str(movimento_id)),
                           Filter.eq("documento", "nfse_nacional"))
        aut = env["fiscal.emitido"].search(Filter.and_(base, Filter.eq("situacao", "autorizada")), limit=1)
        ultima = env["fiscal.emitido"].search(base, order="criado_em desc", limit=1)
    except Exception:  # noqa: BLE001 — módulo fiscal fora: a tela segue como antes
        return None, None
    return (aut or None), (ultima or None)


def codigo_e_descricao(motivo: str | None) -> tuple[str, str]:
    """``"E0123: texto"`` (como o transmissor grava a rejeição do ADN) → ("E0123", "texto"). Sem código: ("", motivo)."""
    m = _CODIGO.match(motivo or "")
    return (m.group(1), m.group(2).strip()) if m else ("", (motivo or "").strip())


def _texto_ambiente(env) -> str:
    from ..addons.mooduo_fiscal_br import servico as fiscal

    return ("PRODUÇÃO, com valor fiscal" if fiscal.ambiente_configurado(env) == 1
            else "HOMOLOGAÇÃO, sem valor fiscal")


def botoes_nfse(env, movimento_id, emitir: dict | None) -> list[dict]:
    """Botões da NFS-e na comanda e na fatura.

    Com NFS-e autorizada: "Ver NFS-e" (e "Cancelar NFS-e" para gerente ou administrador), no lugar de "Emitir NFS-e".
    Última tentativa rejeitada: "Tentar de novo" (a mesma emissão manual). Senão, o ``emitir`` de quem chamou."""
    aut, ultima = nfse_da_fatura(env, movimento_id)
    if aut:
        out = [{"url": f"/fiscal/{aut.id}", "label": "Ver NFS-e", "method": "get"}]
        if pode_cancelar_nfse(env):
            out.append({"url": f"/fiscal/nfse/{aut.id}/cancelar", "label": "Cancelar NFS-e", "method": "get"})
        return out
    if emitir is None:
        return []
    if ultima and ultima.situacao == "rejeitada":
        codigo, descricao = codigo_e_descricao(ultima.motivo)
        return [{**emitir, "label": "Tentar de novo a NFS-e", "confirm_title": "Tentar de novo a NFS-e?",
                 "confirm": (f"A última tentativa foi rejeitada{f' ({codigo})' if codigo else ''}: {descricao} "
                             f"Corrija o que foi apontado antes. A nova tentativa vai em {_texto_ambiente(env)}.")}]
    return [emitir]


def aviso_nfse(env, movimento_id, ordem_id=None) -> list[dict]:
    """Aviso no topo da comanda e da fatura quando a última NFS-e foi rejeitada (código e descrição do ADN, sem texto
    inventado) ou, na comanda, quando a emissão automática não saiu (linha do tempo, evento ``nfse``)."""
    aut, ultima = nfse_da_fatura(env, movimento_id)
    if aut:
        return []
    if ultima and ultima.situacao == "rejeitada":
        codigo, descricao = codigo_e_descricao(ultima.motivo)
        texto = f"{codigo} — {descricao}" if codigo else descricao
        return [{"titulo": "NFS-e rejeitada no Portal Nacional.",
                 "texto": f"{texto}. Corrija e use «Tentar de novo a NFS-e».", "url": f"/fiscal/{ultima.id}"}]
    if ordem_id:
        try:
            eventos = env["svc.evento"].search(Filter.and_(Filter.eq("ordem_id", ordem_id), Filter.eq("tipo", "nfse")))
        except Exception:  # noqa: BLE001
            return []
        ultimo = None
        for ev in eventos:
            ultimo = ev
        if ultimo and "não emitida" in (ultimo.descricao or ""):
            return [{"titulo": "A NFS-e não saiu.", "texto": f"{ultimo.descricao}. Corrija e use «Emitir NFS-e»."}]
    return []


def _avisos_da_ordem(rec) -> list[dict]:
    if rec.estado != "fechada" or not rec.movimento_id:
        return []
    return aviso_nfse(rec.env, rec.movimento_id, rec.id)


def _avisos_da_fatura(rec) -> list[dict]:
    return aviso_nfse(rec.env, rec.id)


def _ligar_avisos() -> None:
    from .records import CONFIG

    if "svc.ordem" in CONFIG:
        CONFIG["svc.ordem"]["flow_avisos"] = _avisos_da_ordem
    if "fin.movimento" in CONFIG:
        CONFIG["fin.movimento"]["flow_avisos"] = _avisos_da_fatura


_ligar_avisos()


# --------------------------------------------------------------------------- cancelamento da NFS-e (evento 101101)
def _doc_para_cancelar(env, rid):
    doc = env["fiscal.emitido"].browse([rid])
    if not doc or doc.documento != "nfse_nacional":
        return None, "NFS-e não encontrada nesta empresa."
    if doc.situacao != "autorizada":
        return None, "Só uma NFS-e autorizada pode ser cancelada."
    if not pode_cancelar_nfse(env):
        return None, "Só o gerente ou o administrador cancela uma NFS-e."
    return doc, None


@router.get("/fiscal/nfse/{rid}/cancelar", response_class=HTMLResponse)
def cancelar_nfse_pagina(request: Request, rid: uuid.UUID):
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from .app import render

    ctx = load_context(request)
    with env_of(ctx) as env:
        doc, erro = _doc_para_cancelar(env, rid)
        if doc:
            d = {"id": doc.id, "numero": doc.numero, "serie": doc.serie, "chave": doc.chave_acesso or doc.chave,
                 "origem_id": doc.origem_id if doc.origem_modelo == "fin.movimento" else None}
            ambiente = _texto_ambiente(env)
            producao = fiscal.ambiente_configurado(env) == 1
    if erro:
        toast(request, "error", erro)
        return RedirectResponse(f"/fiscal/{rid}", status_code=303)
    return render(request, "fiscal_nfse_cancelar.html", ctx, d=d, ambiente=ambiente, producao=producao,
                  motivos=list(fiscal.MOTIVOS_CANCELAMENTO_NFSE.items()))


@router.post("/fiscal/nfse/{rid}/cancelar")
def cancelar_nfse(request: Request, rid: uuid.UUID, cod_motivo: str = Form(""), justificativa: str = Form(""),
                  confirmar: str = Form("")):
    from ..addons.mooduo_dfe.sefaz.certificado import ErroCertificado
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    ctx = load_context(request)
    erro, volta_ao_formulario = None, False
    texto = (justificativa or "").strip()
    with env_of(ctx) as env:
        doc, erro = _doc_para_cancelar(env, rid)
        if doc:
            volta_ao_formulario = True
            if cod_motivo not in fiscal.MOTIVOS_CANCELAMENTO_NFSE:
                erro = "Escolha o motivo: 1 Erro na emissão, 2 Serviço não prestado ou 9 Outros."
            elif not 15 <= len(texto) <= 255:
                erro = "A justificativa precisa ter entre 15 e 255 caracteres."
            elif confirmar != "1":
                erro = "Marque a confirmação: o cancelamento não tem volta."
            else:
                volta_ao_formulario = False
                try:
                    # o usuário viu e confirmou o ambiente na tela; em produção a confirmação é esta
                    fiscal.cancelar_documento(env, doc, texto, cod_motivo=cod_motivo,
                                              permitir_producao=fiscal.ambiente_configurado(env) == 1)
                except (ErroFiscal, ErroCertificado, NotImplementedError) as exc:
                    codigo = getattr(exc, "cstat", None)
                    motivo = getattr(exc, "motivo", None) or str(exc)
                    erro = f"Cancelamento recusado{f' ({codigo})' if codigo else ''}: {motivo}"
                    if codigo == "E0822":
                        erro += (" Se a recusa for pelo prazo de cancelamento, o caminho é a substituição da NFS-e ou a "
                                 "análise fiscal no Portal Nacional. A substituição não está nesta versão do Mooduo.")
    if erro:
        toast(request, "error", erro)
        destino = f"/fiscal/nfse/{rid}/cancelar" if volta_ao_formulario else f"/fiscal/{rid}"
        return RedirectResponse(destino, status_code=303)
    toast(request, "success", "NFS-e cancelada (evento 101101). Agora dá para estornar a comanda ou a fatura.")
    return RedirectResponse(f"/fiscal/{rid}", status_code=303)


# --------------------------------------------------------------------------- "Pronto para emitir?" (sem rede)
@router.get("/fiscal/nfse/conferencia", response_class=HTMLResponse)
def conferencia_nfse(request: Request):
    from ..addons.mooduo_fiscal_br import prontidao as P
    from .app import render

    ctx = load_context(request)
    with env_of(ctx) as env:
        itens = P.prontidao_nfse(env)
        tipos = [{"nome": t.nome, "codigo": t.codigo, "ligada": bool(t.emite_nfse_automatica), "ativo": bool(t.ativo)}
                 for t in P.servicos_barbearia(env)]
        gerente = pode_cancelar_nfse(env)
    return render(request, "fiscal_nfse_conferencia.html", ctx, itens=itens, pronto=P.pronto(itens), tipos=tipos,
                  gerente=gerente)


@router.post("/fiscal/nfse/conferencia/automatica")
def conferencia_automatica(request: Request, ligar: str = Form("")):
    """Liga ou desliga a NFS-e automática só nos serviços da barbearia (``barbearia_*``). Opcional: nada liga sozinho."""
    from ..addons.mooduo_fiscal_br import prontidao as P

    ctx = load_context(request)
    with env_of(ctx) as env:
        if not pode_cancelar_nfse(env):
            msg, tom = "Só o gerente ou o administrador liga a NFS-e automática.", "error"
        else:
            n = P.ligar_automatica(env, ligar == "1")
            estado = "ligada" if ligar == "1" else "desligada"
            msg, tom = f"NFS-e automática {estado} em {n} serviço(s) da barbearia.", "success"
    toast(request, tom, msg)
    return RedirectResponse("/fiscal/nfse/conferencia", status_code=303)
