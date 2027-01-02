"""NFC-e do PDV varejo: sai sozinha depois da venda paga (se a empresa está habilitada) e pode ser refeita pelo cupom.

A venda já está paga e gravada quando a nota é pedida: a rejeição da SEFAZ não desfaz a venda, só aparece no cupom com o
motivo e o botão para tentar de novo. O número da nota reservado é reaproveitado na nova tentativa.
"""

from __future__ import annotations

import base64
import logging
import re
import uuid
from datetime import timedelta
from io import BytesIO

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse

from .. import clock
from ..orm import Filter
from .app import env_of, load_context, toast
from .custo_fiscal_emitidos_lab import exigir, revisao_fiscal

router = APIRouter(dependencies=[Depends(revisao_fiscal)])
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


def anotar_pendencia(ctx: dict, venda_id, texto: str | None) -> None:
    """Grava (ou limpa) por que a NFC-e da venda não saiu, numa transação própria. Aparece no cupom."""
    try:
        with env_of(ctx) as env:
            if "pendencia_fiscal" not in env["pos.venda"]._fields:
                return
            venda = env["pos.venda"].browse([venda_id])
            if venda and (venda.pendencia_fiscal or None) != (texto or None):
                venda.write({"pendencia_fiscal": (texto or None) and texto[:1000]})
    except Exception:  # noqa: BLE001 — a anotação nunca derruba a venda nem o envio
        log.exception("não consegui anotar a pendência fiscal da venda %s", venda_id)


def emitir_da_venda(ctx: dict, venda_id, *, automatico: bool, contingencia: bool = False,
                    venda_offline_em=None, relogio_divergente=None, somente_contingencia: bool = False) -> tuple[bool | None, str]:
    """Emite a NFC-e numa transação própria (a venda já está paga). Devolve (ok, mensagem); ``None`` = nada a fazer.

    ``venda_offline_em`` é a venda recuperada (o caixa vendeu sem conexão e ela chegou depois): a NFC-e sai normal,
    com a hora atual como dhEmi e a data original da venda no ``infCpl`` (nunca dhEmi retroativo: rejeição 704).
    Falha (inclusive erro inesperado) fica registrada na venda (``pendencia_fiscal``) e no log; nunca some.
    """
    try:
        ok, msg = _emitir_da_venda(ctx, venda_id, automatico=automatico, contingencia=contingencia,
                                   venda_offline_em=venda_offline_em, relogio_divergente=relogio_divergente,
                                   somente_contingencia=somente_contingencia)
    except Exception as exc:  # noqa: BLE001 — a venda já está paga: o erro vira aviso visível, não 500 nem silêncio
        log.exception("NFC-e da venda %s não emitida", venda_id)
        ok, msg = False, f"NFC-e não emitida por erro inesperado: {exc}"[:500]
    if ok is True:
        anotar_pendencia(ctx, venda_id, None)
    elif ok is False:
        log.warning("NFC-e da venda %s não emitida: %s", venda_id, msg)
        anotar_pendencia(ctx, venda_id, msg)
    return ok, msg


def contingencia_no_cupom(env, venda) -> bool:
    from ..addons.mooduo_fiscal_br import faturamento, servico as fiscal

    if not venda or venda.estado != "paga" or venda.documento_fiscal_id or not fiscal._na_janela(env.company_id):
        return False
    if getattr(venda, "pendencia_fiscal", None) or not venda.paga_em or not venda.paga_em.tzinfo:
        return False
    if not timedelta(0) <= clock.now() - venda.paga_em <= timedelta(minutes=10):
        return False
    caixa = env["fin.caixa"].browse([venda.caixa_id])
    if not caixa or not caixa.nfce_contingencia_manual or not fiscal.habilitado(env, "nfce"):
        return False
    if faturamento.venda_recuperada(env, venda.id):
        return False
    # Uma tentativa anterior exige reconciliação pelo fluxo fiscal preexistente, não um novo XML manual.
    return not bool(env["fiscal.emitido"].search(Filter.and_(
        Filter.eq("documento", "nfce"), Filter.eq("origem_modelo", "pos.venda"),
        Filter.eq("origem_id", str(venda.id))), limit=1))


def _emitir_da_venda(ctx: dict, venda_id, *, automatico: bool, contingencia: bool, venda_offline_em,
                     relogio_divergente, somente_contingencia: bool = False) -> tuple[bool | None, str]:
    from ..addons.mooduo_dfe.sefaz.certificado import ErroCertificado
    from ..addons.mooduo_fiscal_br import faturamento
    from ..addons.mooduo_fiscal_br import servico as fiscal
    from ..addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal

    with env_of(ctx) as env:
        if somente_contingencia:
            faturamento.travar_emissao_nfce(env, ("pos.venda", str(venda_id)))
        else:
            try:
                fiscal.autorizar_contingencias(env)
            except Exception:  # noqa: BLE001 — a fila não impede o cupom da venda que acabou de ser paga
                log.exception("fila de NFC-e em contingência não processada agora")
        venda = env["pos.venda"].browse([venda_id])
        if somente_contingencia and not contingencia_no_cupom(env, venda):
            return None, ("Contingência indisponível para esta venda. Confira o status da nota "
                          "e use Emitir NFC-e quando indicado no cupom.")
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
            r = faturamento.emitir_venda_pdv(env, venda_id, permitir_producao=producao, contingencia=contingencia,
                                             venda_offline_em=venda_offline_em,
                                             relogio_divergente=relogio_divergente,
                                             **({"somente_contingencia": True} if somente_contingencia else {}))
            if getattr(r, "situacao", "") == "contingencia":
                return True, "NFC-e em contingência. Será autorizada quando a SEFAZ voltar."
            return True, "NFC-e autorizada."
        except fiscal.SefazIndisponivel as exc:
            return False, ("Pendente de documento fiscal: a SEFAZ não respondeu e a venda recuperada não sai em "
                           f"contingência. A NFC-e normal sai quando a SEFAZ voltar ({exc})."[:500])
        except (ErroFiscal, ErroCertificado, NotImplementedError, ValueError) as exc:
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
    exigir(env)  # no laboratório, a projeção fiscal não autoriza atributos brutos
    doc = env["fiscal.emitido"].browse([venda.documento_fiscal_id]) if venda.documento_fiscal_id else None
    if not doc:
        ultima = env["fiscal.emitido"].search(Filter.and_(
            Filter.eq("documento", "nfce"), Filter.eq("origem_modelo", "pos.venda"), Filter.eq("origem_id", str(venda.id))),
            order="criado_em desc", limit=1)
        if ultima and ultima.situacao == "rejeitada":
            return {"estado": "rejeitada", "motivo": ultima.motivo or "Rejeitada pela SEFAZ.",
                    "contingencia_impressa": int(ultima.tp_emis or 1) == 9}
        pendencia = getattr(venda, "pendencia_fiscal", None) if "pendencia_fiscal" in venda._fields else None
        if pendencia:
            # R3-c (Fiscal, rodada 3): nada foi à SEFAZ e não há documento; não é rejeição. O cupom mantém o texto
            # "NFC-e não emitida: …" e o botão de nova tentativa.
            return {"estado": "pendente_documento", "motivo": "Pendente de documento fiscal: " + pendencia}
        return {"estado": "nenhuma", "motivo": ""}
    if doc.situacao == "rejeitada":
        # R4-c (Fiscal): a contingência (tpEmis 9) rejeitada já teve o DANFE impresso; o número existe e é reenviado
        return {"estado": "rejeitada", "motivo": doc.motivo or "Rejeitada pela SEFAZ.",
                "contingencia_impressa": int(doc.tp_emis or 1) == 9}
    xml = doc.xml_autorizado or (doc.xml_assinado if doc.situacao == "contingencia" else "")
    if doc.situacao not in ("autorizada", "cancelada", "contingencia") or not xml:
        return {"estado": "pendente", "motivo": doc.motivo or ""}

    def t(nome: str) -> str:
        m = re.search(rf"<(?:\w+:)?{nome}>([^<]*)<", xml)
        return (m.group(1).strip() if m else "")

    chave = doc.chave_acesso or doc.chave
    emissao = ""
    if t("dhEmi"):
        import datetime as _dt

        from .. import clock

        try:
            emissao = clock.local(_dt.datetime.fromisoformat(t("dhEmi")), env).strftime("%d/%m/%Y %H:%M:%S")
        except ValueError:
            emissao = ""
    return {"estado": doc.situacao, "emissao": emissao, "doc_id": str(doc.id), "numero": doc.numero, "serie": doc.serie,
            "chave": " ".join(chave[i:i + 4] for i in range(0, len(chave), 4)), "protocolo": t("nProt"),
            "homologacao": doc.ambiente == 2, "qr": _qr_png(t("qrCode").replace("&amp;", "&")) if t("qrCode") else "",
            "consulta": t("urlChave")}


@router.post("/pdv/venda/{venda_id}/emitir-nfce")
@router.post("/pdv/venda/{venda_id}/emitir-nfce-contingencia")
def emitir_nfce(request: Request, venda_id: uuid.UUID):
    ctx = load_context(request)
    try:
        manual = request.url.path.endswith("/emitir-nfce-contingencia")
        ok, msg = emitir_da_venda(ctx, venda_id, automatico=False,
                                  **({"somente_contingencia": True} if manual else {}))
    except Exception:  # noqa: BLE001 — a venda já está paga: volta ao cupom com a mensagem, nunca erro 500
        log.exception("NFC-e da venda %s: erro inesperado ao emitir pelo cupom", venda_id)
        ok, msg = False, ("NFC-e não emitida por um erro interno. A venda está paga e a nota fica pendente: "
                          "tente de novo pelo cupom ou avise o suporte.")
    if ok is not None or msg:
        toast(request, "success" if ok else "error", msg)
    return RedirectResponse(f"/pdv/venda/{venda_id}/cupom", status_code=303)
