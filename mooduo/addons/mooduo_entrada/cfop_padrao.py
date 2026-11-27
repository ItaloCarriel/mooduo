"""Padronização de CFOP: uma tabela (entrada.cfop_regra) para entrada e para devolução.

A regra cadastrada manda. Sem ela, vale o de-para usual (5→1, 6→2, 7→3 na entrada; na devolução, 5102→1202,
1102→5202, e os de ST/bonificação). Interna e interestadual acompanham o primeiro dígito (5/1 e 6/2).
"""
from __future__ import annotations

from mooduo.orm import Filter

ST_SAIDA = {"5401", "5402", "5403", "5405", "6401", "6402", "6403", "6404", "6405"}
ST_ENTRADA = {"1401", "1403", "1404", "2401", "2403", "2404"}
BONIFICACAO_SAIDA = {"5910", "6910"}
USO_ENTRADA = "entrada"
USO_DEV_VENDA = "devolucao_venda"
USO_DEV_COMPRA = "devolucao_compra"


def cfop4(v) -> str | None:
    d = "".join(c for c in str(v or "") if c.isdigit())
    return d if len(d) == 4 else None


def _da_tabela(env, origem: str, uso: str) -> str | None:
    if "entrada.cfop_regra" not in env:
        return None
    if uso == USO_ENTRADA:
        campo, chave = "cfop_entrada", "cfop_saida"
    elif uso == USO_DEV_VENDA:
        campo, chave = "cfop_devolucao_venda", "cfop_saida"
    else:
        campo, chave = "cfop_devolucao_compra", "cfop_entrada"
    regras = [r for r in env["entrada.cfop_regra"].search(Filter.and_(
        Filter.eq(chave, origem), Filter.eq("ativo", True))) if getattr(r, campo, None)]
    propria = next((r for r in regras if r.company_id == env.company_id), None)
    compartilhada = next((r for r in regras if r.company_id is None), None)
    escolha = propria or compartilhada
    return cfop4(getattr(escolha, campo)) if escolha else None


def _fallback(origem: str, uso: str) -> str | None:
    p, resto = origem[0], origem[1:]
    if uso == USO_ENTRADA:
        troca = {"5": "1", "6": "2", "7": "3"}
        return (troca[p] + resto) if p in troca else None
    if uso == USO_DEV_VENDA:
        if origem in BONIFICACAO_SAIDA or origem in {"5949", "6949"}:
            return ("1" if p in "15" else "2") + "949"
        if origem in ST_SAIDA:
            return ("1" if p == "5" else "2") + "411"
        troca = {"5": "1", "6": "2", "7": "3"}
        if p not in troca:
            return None
        # 51xx → 12xx (venda de mercadoria vira devolução de venda)
        if resto.startswith("1"):
            return troca[p] + "2" + resto[1:]
        return troca[p] + resto
    if uso == USO_DEV_COMPRA:
        if origem in ST_ENTRADA:
            return ("5" if p == "1" else "6") + "411"
        troca = {"1": "5", "2": "6", "3": "7"}
        if p not in troca:
            return None
        if resto.startswith("1"):
            return troca[p] + "2" + resto[1:]
        return troca[p] + resto
    return None


def cfop_destino(env, cfop_origem, uso: str) -> str | None:
    """CFOP de destino para o uso pedido (entrada, devolucao_venda ou devolucao_compra)."""
    origem = cfop4(cfop_origem)
    if not origem or uso not in (USO_ENTRADA, USO_DEV_VENDA, USO_DEV_COMPRA):
        return None
    return _da_tabela(env, origem, uso) or _fallback(origem, uso)
