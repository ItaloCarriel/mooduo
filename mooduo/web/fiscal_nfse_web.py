"""NFS-e Nacional pela fatura: emite as linhas de serviço da fatura de cliente.

Toda emissão fiscal sai da fatura. A NF-e e a NFC-e têm tela de conferência própria (``fiscal_web``); a NFS-e emite direto,
depois da confirmação do botão, e o erro é capturado DENTRO da transação para a rejeição ficar gravada.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from ..orm import Filter
from .app import env_of, load_context, toast

router = APIRouter()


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
