"""Apuração mensal dos impostos e guias a recolher (backend, sem tela).

Para cada imposto da empresa no mês:

1. **Compensação** (regime normal): o crédito a recuperar (ICMS, PIS e COFINS das compras) abate o imposto a recolher,
   pelas regras ``apuracao_icms``/``apuracao_pis``/``apuracao_cofins`` (ref ``auto:apuracao_<imposto>:<AAAA-MM>``).
   O crédito que sobra fica para o mês seguinte na própria conta a recuperar.
2. **Guia**: o saldo devedor vira um título a pagar (lançamento com parcela em aberto, ref
   ``auto:guia_<imposto>:<AAAA-MM>``). O pagamento da guia usa a baixa de sempre (banco contra o imposto a recolher),
   que é a regra ``pagamento_<imposto>``.

O saldo a recolher é o da conta no último dia do mês menos as guias já emitidas e ainda não pagas naquela data, então
um mês não gera guia do que outro já cobrou. Simples Nacional: DAS (com acerto opcional pelo valor real do PGDAS) e
DIFAL. Tudo é idempotente: rodar de novo no mesmo mês não duplica.

Uso: ``python -m mooduo apurar-impostos --mes 2026-11`` (todas as empresas) ou ``apurar_mes(env, 2026, 11)``.
"""
from __future__ import annotations

import calendar
import datetime as dt
import logging
from decimal import Decimal

from . import lancamentos_auto as L
from . import regras_contabeis as regras

log = logging.getLogger(__name__)
ZERO = Decimal("0")

# imposto: (regra que credita o "a recolher", regra de compensação, dia do vencimento no mês seguinte, regimes)
IMPOSTOS = {
    "icms": ("icms_venda", "apuracao_icms", 10, ("normal",)),
    "pis": ("pis_venda", "apuracao_pis", 25, ("normal",)),
    "cofins": ("cofins_venda", "apuracao_cofins", 25, ("normal",)),
    "ipi": ("ipi_venda", None, 25, ("normal",)),
    "icms_st": ("icms_st_venda", None, 10, ("normal", "simples")),
    "issqn": ("issqn_venda", None, 10, ("normal",)),
    "difal": ("difal_venda", None, 10, ("normal", "simples")),
    "das": ("das_venda", None, 20, ("simples",)),
}
NOMES = {"icms": "ICMS", "pis": "PIS", "cofins": "COFINS", "ipi": "IPI", "icms_st": "ICMS-ST", "issqn": "ISSQN",
         "difal": "DIFAL", "das": "DAS"}


def competencia(ano: int, mes: int) -> str:
    return f"{ano:04d}-{mes:02d}"


def _fim_do_mes(ano: int, mes: int) -> dt.date:
    return dt.date(ano, mes, calendar.monthrange(ano, mes)[1])


def _vencimento(ano: int, mes: int, dia: int) -> dt.date:
    a, m = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return dt.date(a, m, min(dia, calendar.monthrange(a, m)[1]))


def saldo_conta(env, conta, ate: dt.date) -> Decimal:
    """Débito menos crédito da conta na empresa, lançamentos confirmados até ``ate``."""
    row = env.conn.execute(
        """SELECT COALESCE(SUM(l.debito - l.credito), 0) FROM fin_movimento_linha l
             JOIN fin_movimento m ON m.id = l.movimento_id
            WHERE m.company_id = %s AND m.estado = 'lancado' AND l.conta_id = %s AND m.data <= %s""",
        (env.company_id, conta.id, ate)).fetchone()
    return L._d(row[0] if row else 0)


def _tem_tabela(env, nome: str) -> bool:
    return bool(env.conn.execute("SELECT to_regclass(%s)", (nome,)).fetchone()[0])


def guias_em_aberto(env, imposto: str, ate: dt.date) -> Decimal:
    """Guias do imposto emitidas até ``ate`` e ainda não pagas naquela data."""
    prefixo = f"auto:guia_{imposto}:%"
    emitido = env.conn.execute(
        """SELECT COALESCE(SUM(p.valor), 0) FROM fin_parcela p JOIN fin_movimento m ON m.id = p.movimento_id
            WHERE m.company_id = %s AND m.estado = 'lancado' AND NOT COALESCE(m.estornado, false)
              AND m.ref LIKE %s AND m.data <= %s AND p.situacao <> 'cancelada'""",
        (env.company_id, prefixo, ate)).fetchone()[0]
    if _tem_tabela(env, "fin_parcela_baixa"):
        pago = env.conn.execute(
            """SELECT COALESCE(SUM(b.valor), 0) FROM fin_parcela_baixa b
                 JOIN fin_parcela p ON p.id = b.parcela_id JOIN fin_movimento m ON m.id = p.movimento_id
                 JOIN fin_movimento pg ON pg.id = b.pagamento_id
                WHERE m.company_id = %s AND m.ref LIKE %s AND NOT b.estornada AND pg.data <= %s""",
            (env.company_id, prefixo, ate)).fetchone()[0]
    else:
        pago = env.conn.execute(
            """SELECT COALESCE(SUM(p.pago), 0) FROM fin_parcela p JOIN fin_movimento m ON m.id = p.movimento_id
                WHERE m.company_id = %s AND m.ref LIKE %s AND m.data <= %s""",
            (env.company_id, prefixo, ate)).fetchone()[0]
    return max(L._d(emitido) - L._d(pago), ZERO)


def ajustar_das(env, ano: int, mes: int, valor_real) -> object | None:
    """Acerta o DAS estimado nas notas pelo valor real do PGDAS (diferença para mais ou para menos), uma vez por mês."""
    valor_real = L._d(valor_real)
    d, c = L.contas(env, "das_venda")
    if valor_real <= 0 or d is None or c is None:
        return None
    ref = L.referencia("ajuste_das", competencia(ano, mes))
    if L._existente(env, ref) is not None:
        return L._existente(env, ref)
    fim = _fim_do_mes(ano, mes)
    estimado = -saldo_conta(env, c, fim) - guias_em_aberto(env, "das", fim)
    dif = valor_real - estimado
    if dif == 0:
        return None
    rotulo = f"Acerto do DAS {competencia(ano, mes)} pelo PGDAS"
    partidas = [(d, dif, ZERO, rotulo), (c, ZERO, dif, rotulo)] if dif > 0 else [(c, -dif, ZERO, rotulo), (d, ZERO, -dif, rotulo)]
    return L.lancar_partidas(env, ref, partidas, data=fim, narracao=rotulo)


def apurar_imposto(env, imposto: str, ano: int, mes: int) -> dict:
    """Compensa e emite a guia de um imposto no mês. Devolve {compensado, guia, movimento da guia}."""
    regra_recolher, regra_apuracao, dia, regimes = IMPOSTOS[imposto]
    out = {"imposto": imposto, "compensado": ZERO, "guia": ZERO, "guia_movimento": None}
    if regras.classe_regime(env) not in regimes:
        return out
    _deb, recolher = L.contas(env, regra_recolher)
    if recolher is None:
        return out
    comp = competencia(ano, mes)
    ref_guia = L.referencia(f"guia_{imposto}", comp)
    ja = L._existente(env, ref_guia)
    if ja is not None:
        out["guia_movimento"] = ja
        return out
    fim = _fim_do_mes(ano, mes)
    devido = -saldo_conta(env, recolher, fim) - guias_em_aberto(env, imposto, fim)
    if regra_apuracao and devido > 0:
        a_recolher, a_recuperar = regras.contas_da_regra(env, regra_apuracao)
        if a_recolher is not None and a_recuperar is not None and a_recolher.id == recolher.id:
            credito = saldo_conta(env, a_recuperar, fim)
            compensa = min(devido, credito) if credito > 0 else ZERO
            if compensa > 0:
                rotulo = f"Apuração {NOMES[imposto]} {comp}: crédito compensado"
                L.lancar_partidas(env, L.referencia(f"apuracao_{imposto}", comp),
                                  [(a_recolher, compensa, ZERO, rotulo), (a_recuperar, ZERO, compensa, rotulo)],
                                  data=fim, narracao=rotulo)
                out["compensado"] = compensa
                devido -= compensa
    if devido > 0:
        rotulo = f"Guia {NOMES[imposto]} {comp}"
        mov = L.lancar_partidas(env, ref_guia, [(recolher, devido, ZERO, rotulo), (recolher, ZERO, devido, rotulo)],
                                data=fim, narracao=rotulo, titulo={"indice": 1, "vencimento": _vencimento(ano, mes, dia)})
        out["guia"], out["guia_movimento"] = devido, mov
    return out


def apurar_mes(env, ano: int, mes: int, *, das_real=None) -> list[dict]:
    """Apura todos os impostos da empresa do ``env`` no mês. ``das_real``: valor do PGDAS para acertar o estimado."""
    if regras.classe_regime(env) == "simples" and das_real not in (None, ""):
        ajustar_das(env, ano, mes, das_real)
    resultado = []
    for imposto in IMPOSTOS:
        try:
            with env.conn.transaction():
                resultado.append(apurar_imposto(env, imposto, ano, mes))
        except Exception:  # noqa: BLE001 — um imposto com problema não impede os outros
            log.warning("apuração de %s %s não feita", imposto, competencia(ano, mes), exc_info=True)
    return resultado
