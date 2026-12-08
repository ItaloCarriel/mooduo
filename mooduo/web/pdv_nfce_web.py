"""NFC-e do PDV varejo: sai sozinha depois da venda paga (se a empresa está habilitada) e pode ser refeita pelo cupom.

A venda já está paga e gravada quando a nota é pedida: a rejeição da SEFAZ não desfaz a venda, só aparece no cupom com o
motivo e o botão para tentar de novo. O número da nota reservado é reaproveitado na nova tentativa.
"""

from __future__ import annotations

import base64
import logging
import re
import uuid
from io import BytesIO

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from ..orm import Filter
from .app import env_of, load_context, toast

router = APIRouter()
log = logging.getLogger(__name__)


def escolha_do_caixa(env, caixa_id) -> str:
    """'sim', 'nao' ou 'empresa' (segue a configuração da empresa), do cadastro do caixa."""
    if not caixa_id:
        return "empresa"
    try:
        caixa = env["fin.caixa"].browse([caixa_id])
        valor = (caixa.emitir_nfce if caixa else None) or "empresa"
    except Exception:  # noqa: BLE001 — campo ainda não migrado: segue a empresa
        return "empresa"
    return valor if valor in ("sim", "nao") else "empresa"


def _ligada(env, caixa_id=None) -> bool:
    """A NFC-e sai sozinha ao finalizar? O caixa decide (Sim/Não); "Como na empresa" segue Configurações › PDV."""
    escolha = escolha_do_caixa(env, caixa_id)
    if escolha != "empresa":
        return escolha == "sim"
    from ..addons.mooduo_settings.models import get_values

    try:
        v = get_values(env, ["pdv.emitir_nfce"]).get("pdv.emitir_nfce")
    except Exception:  # noqa: BLE001 — configuração ainda não carregada: segue o padrão (ligado)
        return True
    return True if v is None else bool(v)


def emite_sozinha(env, caixa_id=None) -> bool:
    """A NFC-e sai sozinha logo depois de finalizar? (opção do caixa/empresa ligada e empresa habilitada). Só lê."""
    try:
        from ..addons.mooduo_fiscal_br import servico as fiscal

        return _ligada(env, caixa_id) and bool(fiscal.habilitado(env, "nfce"))
    except Exception:  # noqa: BLE001 — sem módulo fiscal ou sem configuração: a tela só diz que abre o cupom
        return False


def emitir_da_venda(ctx: dict, venda_id, *, automatico: bool, contingencia: bool = False) -> tuple[bool | None, str]:
    """Emite a NFC-e numa transação própria (a venda já está paga). Devolve (ok, mensagem); ``None`` = nada a fazer.

    ``contingencia=True`` é a venda que o caixa fez sem conexão: a NFC-e já nasce offline e, se a SEFAZ responder,
    é autorizada nesta mesma passagem.
    """
    from ..addons.mooduo_dfe.sefaz.certificado import ErroCertificado
    from ..addons.mooduo_fiscal_br import faturamento
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    with env_of(ctx) as env:
        try:
            fiscal.autorizar_contingencias(env)
        except Exception:  # noqa: BLE001 — a fila não impede o cupom da venda que acabou de ser paga
            pass
        venda = env["pos.venda"].browse([venda_id])
        if not venda or venda.estado != "paga":
            return None, ""
        if venda.documento_fiscal_id:
            doc = env["fiscal.emitido"].browse([venda.documento_fiscal_id])
            if doc and doc.situacao == "autorizada":
                return True, "NFC-e autorizada."
            if doc and doc.situacao == "contingencia":
                return True, "NFC-e em contingência. Será autorizada quando a SEFAZ voltar."
            if doc and doc.situacao != "rejeitada":
                return None, ""
        if automatico and not _ligada(env, venda.caixa_id):   # caixa com "Não": a nota fica para o botão do cupom
            return None, ""
        try:
            fiscal.exigir_habilitado(env, "nfce")
        except fiscal.EmissaoNaoHabilitada as exc:
            return (None, "") if automatico else (False, str(exc))
        try:
            producao = fiscal.ambiente_configurado(env) == 1
            r = faturamento.emitir_venda_pdv(env, venda_id, permitir_producao=producao, contingencia=contingencia)
            if getattr(r, "situacao", "") == "contingencia":
                return True, "NFC-e em contingência. Será autorizada quando a SEFAZ voltar."
            return True, "NFC-e autorizada."
        except (ErroFiscal, ErroCertificado, NotImplementedError) as exc:
            codigo = getattr(exc, "cstat", None) or getattr(exc, "codigo", None)
            return False, f"NFC-e não emitida{f' (rejeição {codigo})' if codigo and str(codigo).isdigit() else ''}: " \
                          f"{getattr(exc, 'motivo', None) or exc}"


def _qr_png(texto: str) -> str:
    import qrcode

    buf = BytesIO()
    qrcode.make(texto, box_size=4, border=1).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def dados_fiscais(env, venda) -> dict:
    """O que o cupom mostra da NFC-e: autorizada (chave, protocolo, QR Code), rejeitada (motivo) ou ainda sem nota."""
    doc = env["fiscal.emitido"].browse([venda.documento_fiscal_id]) if venda.documento_fiscal_id else None
    if not doc:
        ultima = env["fiscal.emitido"].search(Filter.and_(
            Filter.eq("documento", "nfce"), Filter.eq("origem_modelo", "pos.venda"), Filter.eq("origem_id", str(venda.id))),
            order="criado_em desc", limit=1)
        if ultima and ultima.situacao == "rejeitada":
            return {"estado": "rejeitada", "motivo": ultima.motivo or "Rejeitada pela SEFAZ."}
        return {"estado": "nenhuma", "motivo": ""}
    if doc.situacao == "rejeitada":
        return {"estado": "rejeitada", "motivo": doc.motivo or "Rejeitada pela SEFAZ."}
    xml = doc.xml_autorizado or (doc.xml_assinado if doc.situacao == "contingencia" else "")
    if doc.situacao not in ("autorizada", "cancelada", "contingencia") or not xml:
        return {"estado": "pendente", "motivo": doc.motivo or ""}

    def t(nome: str) -> str:
        m = re.search(rf"<(?:\w+:)?{nome}>([^<]*)<", xml)
        return (m.group(1).strip() if m else "")

    chave = doc.chave_acesso or doc.chave
    return {"estado": doc.situacao, "doc_id": str(doc.id), "numero": doc.numero, "serie": doc.serie,
            "chave": " ".join(chave[i:i + 4] for i in range(0, len(chave), 4)), "protocolo": t("nProt"),
            "homologacao": doc.ambiente == 2, "qr": _qr_png(t("qrCode").replace("&amp;", "&")) if t("qrCode") else "",
            "consulta": t("urlChave")}


@router.post("/pdv/venda/{venda_id}/emitir-nfce")
def emitir_nfce(request: Request, venda_id: uuid.UUID):
    ctx = load_context(request)
    try:
        ok, msg = emitir_da_venda(ctx, venda_id, automatico=False)
    except Exception:  # noqa: BLE001 — a venda já está paga: volta ao cupom com a mensagem, nunca erro 500
        log.exception("NFC-e da venda %s: erro inesperado ao emitir pelo cupom", venda_id)
        ok, msg = False, ("NFC-e não emitida por um erro interno. A venda está paga e a nota fica pendente: "
                          "tente de novo pelo cupom ou avise o suporte.")
    if ok is not None:
        toast(request, "success" if ok else "error", msg)
    return RedirectResponse(f"/pdv/venda/{venda_id}/cupom", status_code=303)
