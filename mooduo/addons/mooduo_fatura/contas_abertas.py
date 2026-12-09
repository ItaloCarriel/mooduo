"""Títulos em aberto para as telas Contas a pagar e Contas a receber (``/contas/pagar`` e ``/contas/receber``).

A regra de "em aberto" e de lado (a pagar ou a receber) não é repetida aqui: vem de ``servico.titulos_em_aberto``, a
mesma que alimenta os cards e os filtros do Financeiro. Este módulo só acrescenta o que a tela mostra (vencimento,
parceiro, documento, pago) e os filtros próprios da tela (vencimento, situação, parceiro e busca). Não grava nada.
Painéis e relatórios das próximas etapas partem de ``titulos`` e ``consultar``.
"""

from __future__ import annotations

import datetime as dt
import unicodedata
from decimal import Decimal

from .servico import _d, titulos_em_aberto

PAGINA = 50
JANELA_DIAS = 7                       # "próximos 7 dias": do dia seguinte até hoje + 7
VENCIMENTOS = (("vencidas", "Vencidas"), ("hoje", "Vence hoje"), ("7dias", "Próximos 7 dias"))
SITUACOES = (("sem_baixa", "Sem pagamento"), ("com_baixa", "Com pagamento parcial"))
ESTADOS = {"vencida": ("Vencida", "o-badge-err"), "hoje": ("Vence hoje", "o-badge-wait"),
           "proximos": ("Vence em até 7 dias", "o-badge-info"), "a_vencer": ("A vencer", "o-badge-muted")}


def estado_do_vencimento(vencimento: dt.date, hoje: dt.date) -> str:
    """Vencida (antes de hoje), vence hoje, próximos 7 dias (amanhã a hoje + 7) ou a vencer depois disso."""
    if vencimento < hoje:
        return "vencida"
    if vencimento == hoje:
        return "hoje"
    if vencimento <= hoje + dt.timedelta(days=JANELA_DIAS):
        return "proximos"
    return "a_vencer"


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().casefold()


def titulos(env, papel: str, hoje: dt.date) -> list[dict]:
    """Parcelas em aberto do lado pedido, por vencimento. Cada linha traz o que a tela mostra; o saldo vem de
    ``titulos_em_aberto`` (a regra única), e o resto é lido das mesmas parcelas."""
    do_lado = [t for t in titulos_em_aberto(env) if t["lado"] == papel]
    if not do_lado:
        return []
    saldos = {t["parcela_id"]: t["saldo"] for t in do_lado}
    rows = env.conn.execute(
        """SELECT p.id, p.movimento_id, p.numero, p.vencimento, p.valor, p.pago, p.parceiro_id,
                  COALESCE(pa.nome, ''), COALESCE(m.nome, m.ref, '')
             FROM fin_parcela p
             JOIN fin_movimento m ON m.id = p.movimento_id
             LEFT JOIN core_parceiro pa ON pa.id = p.parceiro_id
            WHERE p.id = ANY(%s)""", (list(saldos),)).fetchall()
    out = []
    for pid, mid, numero, venc, valor, pago, parceiro_id, parceiro, documento in rows:
        out.append({"parcela_id": str(pid), "movimento_id": str(mid), "numero": numero, "vencimento": venc,
                    "valor": _d(valor), "pago": _d(pago), "saldo": saldos[pid],
                    "parceiro_id": str(parceiro_id) if parceiro_id else "", "parceiro": parceiro,
                    "documento": documento, "estado": estado_do_vencimento(venc, hoje)})
    out.sort(key=lambda r: (r["vencimento"], r["documento"], r["numero"]))
    return out


def _casa(r: dict, venc: str, parceiro: str, sit: str, termo: str) -> bool:
    if venc == "vencidas" and r["estado"] != "vencida":
        return False
    if venc == "hoje" and r["estado"] != "hoje":
        return False
    if venc == "7dias" and r["estado"] != "proximos":
        return False
    if parceiro and r["parceiro_id"] != parceiro:
        return False
    com_baixa = r["pago"] > 0
    if sit == "sem_baixa" and com_baixa:
        return False
    if sit == "com_baixa" and not com_baixa:
        return False
    return not termo or termo in _sem_acento(f"{r['parceiro']} {r['documento']}")


def consultar(env, papel: str, *, hoje: dt.date, venc: str = "", parceiro: str = "", sit: str = "", q: str = "",
              offset: int = 0, limite: int = PAGINA) -> dict:
    """Uma página da lista de contas em aberto com os filtros da tela. ``total`` e ``saldo`` valem para o filtrado."""
    base = titulos(env, papel, hoje)
    parceiros = sorted({(r["parceiro_id"], r["parceiro"]) for r in base if r["parceiro_id"]},
                       key=lambda p: _sem_acento(p[1]))
    termo = _sem_acento(q.strip())
    filtrados = [r for r in base if _casa(r, venc, parceiro, sit, termo)]
    return {"linhas": filtrados[offset:offset + limite], "total": len(filtrados),
            "saldo": sum((r["saldo"] for r in filtrados), Decimal("0")), "parceiros": parceiros,
            "em_aberto": len(base)}
