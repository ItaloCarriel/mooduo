"""Telas da lateral sobre a base do próprio Mooduo (8.23/8.24): clientes = ``core_parceiro``; chamados = ``svc_ordem``;
agenda = ``svc_agendamento``. Só leitura (mesma conexão só-leitura da fonte do painel).

Sem fonte, sempre ``None`` ("Ainda sem dados"): funil (``mooduo_crm``), implantação, planos (``mooduo_planos``), demos,
vínculo cliente↔subdomínio e "acesso de suporte liberado" (D2). Por isso ``destino_login`` também é ``None`` para clientes:
sem o vínculo não há como saber o endereço do login do cliente.
"""

from __future__ import annotations

from datetime import timedelta

from ..dados import Contexto
from ..painel import agora


class FonteMooduoTelas:
    def __init__(self, base):
        self._b = base

    @property
    def ligada(self) -> bool:
        return self._b.ligada

    def clientes(self, ctx: Contexto):
        if not self.ligada:
            return None
        linhas = self._b._consultar(
            """SELECT p.id::text, p.nome, p.cpf_cnpj, p.email, p.telefone FROM core_parceiro p
                WHERE (p.company_id = %s OR p.company_id IS NULL) AND p.deleted_at IS NULL
                ORDER BY p.nome LIMIT 200"""
        )
        return [
            dict(id=i, nome=n, ramo="", sub="", cnpj=doc or "", cidade="", plano="", mensal=None, situacao="", saude="Sem sincronização", versao="—", sinc="", a1="—", rej=None, vend="", sup="", email=em or "", telefone=tel or "")
            for i, n, doc, em, tel in linhas
        ]

    def cliente(self, cid, ctx):
        return next((c for c in (self.clientes(ctx) or []) if c["id"] == cid), None)

    def chamados(self, ctx: Contexto):
        if not self.ligada:
            return None
        linhas = self._b._consultar(
            """SELECT o.id::text, o.nome, coalesce(o.cliente_nome, p.nome, '—'), s.nome, o.data_entrada
                 FROM svc_ordem o
                 LEFT JOIN core_parceiro p ON p.id = o.parceiro_id
                 LEFT JOIN svc_situacao s ON s.id = o.situacao_id
                WHERE o.company_id = %s AND o.estado = 'aberta'
                ORDER BY o.data_entrada NULLS LAST, o.nome LIMIT 200"""
        )
        return [
            dict(id=i, num=nome or "—", cliente=cli, assunto=f"O.S. {nome or 'sem número'}", prio="", tom_prio="neutro", sla="—", tom_sla="", resp="", canal="",
                 situacao=sit or "Aberta", tom_sit="info", aberto=f"{ent:%d/%m/%Y}" if ent else "", campo=False)
            for i, nome, cli, sit, ent in linhas
        ]

    def chamado(self, cid, ctx):
        return next((c for c in (self.chamados(ctx) or []) if c["id"] == cid), None)

    def agenda(self, ctx: Contexto):
        if not self.ligada:
            return None
        hoje = agora().replace(hour=0, minute=0, second=0, microsecond=0)
        seg = hoje - timedelta(days=hoje.weekday())
        linhas = self._b._consultar(
            """SELECT a.inicio, a.fim, coalesce(nullif(a.titulo, ''), p.nome, 'Atendimento'), t.nome
                 FROM svc_agendamento a
                 LEFT JOIN core_parceiro p ON p.id = a.cliente_id
                 LEFT JOIN core_parceiro t ON t.id = a.tecnico_id
                WHERE a.company_id = %s AND a.estado IN ('agendado', 'chegou') AND a.inicio >= %s AND a.inicio < %s
                ORDER BY a.inicio LIMIT 200""",
            (seg, seg + timedelta(days=6)),
        )
        evs = []
        for ini, fim, titulo, tec in linhas:
            ini = ini.astimezone(seg.tzinfo)
            fim = fim.astimezone(seg.tzinfo) if fim else ini + timedelta(hours=1)
            evs.append(dict(dia=ini.weekday(), ini=ini.hour + ini.minute / 60, fim=max(fim.hour + fim.minute / 60, ini.hour + ini.minute / 60 + 0.5), tipo="visita",
                            titulo=titulo, sub=tec or "", data=ini.date()))
        return evs

    def funil(self, ctx):
        return None

    def implantacoes(self, ctx):
        return None

    def demos(self, ctx):
        return None

    def acesso_liberado(self, alvo, ctx):
        return None

    def destino_login(self, alvo):
        return None
