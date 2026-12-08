"""Relatórios do salão e da barbearia para o menu Imprimir das listas (registrados em ``relatorios_listas``)."""

from __future__ import annotations

from decimal import Decimal

from ..addons.mooduo_service import relatorio_profissional as RP


def comissao_por_profissional(env, ids):
    """(tabela HTML, quantidade de comandas) da comissão e do faturamento por profissional."""
    from .relatorios_listas import _brl, _data, _e, _registros, _tabela

    ordens = _registros(env, "svc.ordem", ids, "data_entrada, nome")
    linhas = RP.por_profissional(env, ordens)
    ini, fim = RP.periodo(ordens)
    de_ate = f"Período das comandas: {_data(ini)} a {_data(fim)}" if ini else "Sem comandas no período"
    corpo = [[g["profissional"], g["pagas"], _brl(g["faturamento"]), _brl(g["ticket"]), _brl(g["comissao"]),
              _brl(g["liquido"]), g["abertas"], _brl(g["em_aberto"])] for g in linhas]
    z = Decimal("0")
    tot = ["Total", sum(g["pagas"] for g in linhas), _brl(sum((g["faturamento"] for g in linhas), z)), "",
           _brl(sum((g["comissao"] for g in linhas), z)), _brl(sum((g["liquido"] for g in linhas), z)),
           sum(g["abertas"] for g in linhas), _brl(sum((g["em_aberto"] for g in linhas), z))]
    cab = ["Profissional", "Comandas pagas", "Faturamento", "Ticket médio", "Comissão", "Fica para a casa",
           "Comandas abertas", "A receber (abertas)"]
    nota = ('<p class="rel-resumo">' + _e(de_ate) + ". Faturamento e comissão contam só as comandas pagas; "
            "comanda cancelada fica de fora.</p>")
    return nota + _tabela(cab, corpo, tot, {1, 2, 3, 4, 5, 6, 7}), len(ordens)
