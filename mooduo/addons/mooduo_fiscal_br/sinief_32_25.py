"""Ajuste SINIEF 32/25, cláusula 3ª, §9º: o que a NF-e não pode mais trazer (vigente desde 14/12/2026).

Desde 14/12/2026 a NF-e (modelo 55) não pode:

(a) ser de **saída** (``tpNF=1``) e referenciar uma **NFC-e** (``refNFe`` com chave de modelo 65), exceto a
    **complementar** (``finNFe=2``). Era a "NF-e sobre cupom" (venda na NFC-e e NF-e depois para o mesmo fato);
(b) usar o CFOP **5929** ou **6929** (lançamento em decorrência de documento fiscal já emitido em ECF/NFC-e).

A devolução de venda (``tpNF=0``, entrada) que referencia a NFC-e de origem continua permitida.

A trava roda ANTES de transmitir a nota, no Mooduo, e não depende das rejeições da SEFAZ (679/375 não
confirmadas). Ela é chamada na porta única da emissão (``servico.emitir_nfe``, inclusive a contingência), no rascunho
da NF-e de devolução (``nfe_devolucao.preparar_rascunho``) e na tela de conferência da nota (``/fiscal/fatura/<id>``),
como aviso. O builder não muda.
"""

from __future__ import annotations

import datetime as dt

from .emissor.nucleo.erros import ErroFiscal

VIGENCIA = dt.date(2026, 12, 14)
CFOPS_VEDADOS = frozenset({"5929", "6929"})
FIN_COMPLEMENTAR = 2
BASE_LEGAL = "Ajuste SINIEF 32/25, cláusula 3ª, §9º, em vigor desde 14/12/2026"


class NotaVedadaSinief3225(ErroFiscal):
    """A NF-e cai numa das vedações do Ajuste SINIEF 32/25 (cl. 3ª §9º). Não vai à SEFAZ."""
    codigo = "sinief_32_25"


def _digitos(valor) -> str:
    return "".join(c for c in str(valor or "") if c.isdigit())


def modelo_da_chave(chave) -> int | None:
    """Modelo do documento pela chave de acesso de 44 dígitos (posições 21-22); ``None`` se a chave não tiver 44."""
    ch = _digitos(chave)
    if len(ch) != 44:
        return None
    return int(ch[20:22])


def _vigente(em) -> bool:
    if em is None:
        return True
    dia = em.date() if isinstance(em, dt.datetime) else em
    return dia >= VIGENCIA


def violacoes(nf, em=None) -> list[str]:
    """Mensagens (em português, uma por vedação) do que esta NF-e infringe. Lista vazia: pode seguir.

    ``em`` é o momento da transmissão; antes de 14/12/2026 a regra não se aplica. Sem ``em``, aplica.
    Só vale para a NF-e (modelo 55): a NFC-e não é objeto do §9º."""
    if int(getattr(nf, "modelo", 55) or 55) != 55 or not _vigente(em):
        return []
    out: list[str] = []
    tp_nf = getattr(nf, "tp_nf", 1)
    tp_nf = 1 if tp_nf is None else int(tp_nf)
    fin = int(getattr(nf, "fin_nfe", 1) or 1)
    if tp_nf == 1 and fin != FIN_COMPLEMENTAR:
        nfces = [ch for ch in (getattr(nf, "chaves_referenciadas", None) or []) if modelo_da_chave(ch) == 65]
        if nfces:
            lista = ", ".join(_digitos(ch) for ch in nfces)
            out.append(
                "NF-e de saída não pode referenciar NFC-e (modelo 65) "
                f"({BASE_LEGAL}). Chave referenciada: {lista}. "
                "Se a venda já saiu na NFC-e, não emita NF-e para o mesmo fato; "
                "só a NF-e complementar (finalidade 2) pode referenciar a NFC-e. "
                "A devolução do cliente (NF-e de entrada) continua permitida.")
    cfops = sorted({_digitos(getattr(it, "cfop", "")) for it in (getattr(nf, "itens", None) or [])} & CFOPS_VEDADOS)
    if cfops:
        out.append(
            f"CFOP {' e '.join(cfops)} não pode mais ser usado na NF-e ({BASE_LEGAL}). "
            "Esse CFOP era da NF-e emitida sobre cupom/NFC-e; troque o CFOP do item antes de emitir.")
    return out


def exigir_permitida(nf, em=None) -> None:
    """Levanta :class:`NotaVedadaSinief3225` se a NF-e cai em alguma vedação (antes de qualquer contato com a SEFAZ)."""
    msgs = violacoes(nf, em)
    if msgs:
        raise NotaVedadaSinief3225("NF-e bloqueada antes da transmissão: " + " ".join(msgs))
