"""Projeção agregada, exclusiva do painel financeiro no laboratório.

Não expor IDs, documentos ou campos monetários pelo ORM genérico. Para uma
regra de registro parcial, o cálculo do lado com contrapartidas incompletas
pode produzir um saldo errado ou revelar informação por diferença: negar
antes da consulta, independentemente dos registros existentes.
"""
from ...orm import AccessError, Filter
from ...orm.acesso import Acesso
from ...orm.operacoes import ver_saldos_parcial_no_lab
from .servico import ZERO, _d, lado_da_partida

_MODELOS = ("fin.movimento", "fin.parcela", "fin.movimento_linha")
_NEGADO = "Operações financeiras em revisão de permissões neste laboratório."


def _autorizar(env):
    if not ver_saldos_parcial_no_lab(env):
        raise AccessError(_NEGADO + " Peça a liberação para ver saldos financeiros.")
    # Instância nova, nunca usar o contexto interno/sistema ou cache de ACL
    # do chamador. O grant operacional confere usuário/empresa reais.
    acesso = Acesso(env)
    if not acesso.e_super():
        efetivos = {r[0] for r in env.conn.execute(
            """WITH RECURSIVE g(id) AS (
                SELECT a.id FROM acesso_usuario_grupo ug JOIN acesso_grupo a ON a.id=ug.grupo_id
                 WHERE ug.user_id=%s AND a.ativo
                UNION
                SELECT a.id FROM g JOIN acesso_grupo_implica i ON i.grupo_id=g.id
                JOIN acesso_grupo a ON a.id=i.implica_id WHERE a.ativo
            ) SELECT id FROM g""", (env.user_id,))}
        # A herança legada pode atravessar grupos inativos. Não aproveitar
        # ACL obtida por esse caminho para liberar números financeiros.
        if efetivos != acesso.grupos or not acesso.app_visivel("financeiro"):
            raise AccessError(_NEGADO)
    for nome in _MODELOS:
        if nome not in env:
            raise AccessError(_NEGADO)
        modelo = env[nome]
        acesso.exigir(nome, "read")
        # Este recorte é válido somente quando a regra nativa permite todo
        # o conjunto de títulos da empresa ativa; não contornar domínios.
        if (not modelo._company_scoped or modelo._base_domain() != Filter.TRUE
                or modelo._rule_domain() != Filter.in_("company_id", list(env.company_ids))
                or acesso.dominio(modelo, "read") != Filter.TRUE):
            raise AccessError(_NEGADO + " O painel ainda não suporta regras de registro parciais.")


def saldos_painel(env):
    _autorizar(env)
    # Empresa em TODAS as relações, inclusive a linha ligada a outra
    # parcela/movimento em uma base antiga inconsistente. RLS continua ativa.
    # Mesma regra de seleção e fallback de lado do painel legado.
    rows = env.conn.execute(
        """SELECT p.saldo,m.tipo,lig.debito,lig.credito,doc.debito,doc.credito
             FROM fin_parcela p
             JOIN fin_movimento m ON m.id=p.movimento_id AND m.company_id=p.company_id
             LEFT JOIN LATERAL (
               SELECT l.debito,l.credito FROM fin_movimento_linha l
                WHERE l.company_id=p.company_id AND l.movimento_id=m.id
                  AND l.parcela_id=p.id AND l.tipo_linha='contrapartida'
                ORDER BY l.sequencia,l.id LIMIT 1
             ) lig ON true
             LEFT JOIN LATERAL (
               SELECT COALESCE(SUM(l.debito),0) debito,COALESCE(SUM(l.credito),0) credito
                 FROM fin_movimento_linha l WHERE l.company_id=p.company_id
                  AND l.movimento_id=m.id AND l.tipo_linha='contrapartida'
                  AND (l.parcela_id IS NULL OR EXISTS (
                    SELECT 1 FROM fin_parcela lp WHERE lp.id=l.parcela_id
                      AND lp.company_id=p.company_id AND lp.movimento_id=m.id))
             ) doc ON true
            WHERE p.company_id=%s AND p.situacao='aberta'
              AND m.estado='lancado' AND NOT COALESCE(m.estornado,false) AND m.estorno_de IS NULL""",
        (env.company_id,)).fetchall()
    out = {k: {"total": ZERO, "quantidade": 0} for k in ("pagar", "receber")}
    for saldo, tipo, ld, lc, dd, dc in rows:
        lado = lado_da_partida(ld, lc, tipo) if ld is not None and (_d(ld) or _d(lc)) else lado_da_partida(dd, dc, tipo)
        out[lado]["total"] += _d(saldo)
        out[lado]["quantidade"] += 1
    return out
