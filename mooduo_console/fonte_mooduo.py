"""Fonte de dados do console = **o próprio Mooduo** (decisões 8.23/8.24 do plano do cloud): os clientes são o cadastro
(``core_parceiro``), os chamados são O.S. do ``mooduo_service`` (``svc_ordem``) e as visitas e demos estão na agenda
(``svc_agendamento``), na empresa Mooduo da base central.

Só leitura: papel de banco próprio com ``default_transaction_read_only`` e a empresa liberada pela variável de sessão
``mooduo.allowed_company_ids`` (a mesma que a RLS do ERP usa). Sem ``MOODUO_CONSOLE_DB_URL`` e ``MOODUO_CONSOLE_EMPRESA_ID`` a fonte
não lê nada e o console mostra os estados vazios. A URL é segredo: nunca vai para log.

Fora desta fonte (vazio por enquanto, de propósito):
* funil, negociações, implantação: não existem no ERP (viram campo/módulo no ERP depois; decisão do Italo, plano 5.10.4);
* saúde dos clientes: depende da telemetria (etapa C4) e da tabela ``telemetria_instancia``;
* acesso rápido: depende de ``cliente ↔ subdomínio`` (etapa C3);
* prioridade e SLA da O.S.: não existem em ``svc_ordem``; a fila mostra "Normal" e "—" até lá;
* "chamado de campo" (visão Técnico): ``svc_ordem`` não tem campo que diga se a O.S. é de campo, então os itens saem sem
  ``campo`` e a fila do técnico fica vazia; a agenda também não distingue demo de visita (falta tipo). Decidir o campo no ERP.
"""

from __future__ import annotations

import os
import re
from datetime import timedelta

from .dados import Contexto, KpiValor
from .painel import agora
from .telas.fonte_mooduo_telas import FonteMooduoTelas

_UUID = re.compile(r"^[0-9a-fA-F-]{36}$")



class FonteMooduo(FonteMooduoTelas):
    def __init__(self, url: str | None = None, empresa_id: str | None = None):
        FonteMooduoTelas.__init__(self, self)
        self._url = url if url is not None else os.getenv("MOODUO_CONSOLE_DB_URL", "")
        self._empresa = (empresa_id if empresa_id is not None else os.getenv("MOODUO_CONSOLE_EMPRESA_ID", "")).strip()
        if self._empresa and not _UUID.match(self._empresa):
            raise RuntimeError("MOODUO_CONSOLE_EMPRESA_ID inválido (esperado um UUID)")

    @property
    def ligada(self) -> bool:
        return bool(self._url and self._empresa)

    def _consultar(self, sql: str, params: tuple = ()) -> list[tuple]:
        import psycopg

        with psycopg.connect(self._url, options="-c default_transaction_read_only=on -c statement_timeout=5000", connect_timeout=5) as con:
            with con.transaction():
                con.execute("SELECT set_config('mooduo.allowed_company_ids', %s, true)", ("{" + self._empresa + "}",))
                return con.execute(sql, (self._empresa, *params)).fetchall()

    # -- contrato FonteDados
    def faixa(self, ctx: Contexto):
        return None

    def kpis(self, ctx: Contexto):
        if not self.ligada:
            return {}
        out: dict[str, KpiValor] = {}
        if ctx.papel == "suporte":
            n = self._consultar("SELECT count(*) FROM svc_ordem WHERE company_id = %s AND estado = 'aberta'")[0][0]
            out["abertos"] = KpiValor(str(n), "ordens de serviço abertas")
        return out

    def contadores(self, ctx: Contexto):
        if not self.ligada:
            return {}
        n = self._consultar("SELECT count(*) FROM svc_ordem WHERE company_id = %s AND estado = 'aberta'")[0][0]
        return {"suporte": str(n)} if n else {}

    def bloco(self, nome: str, ctx: Contexto):
        if not self.ligada:
            return None
        if nome == "agenda":
            return self._agenda()
        if nome == "fila":
            return self._fila()
        if nome == "situacao":
            return self._situacao()
        return None  # funil, negociações, implantação, saúde, chamados por dia e acesso: ver o cabeçalho do módulo

    # -- blocos
    def _agenda(self):
        hoje = agora().replace(hour=0, minute=0, second=0, microsecond=0)
        linhas = self._consultar(
            """SELECT a.inicio, coalesce(nullif(a.titulo, ''), p.nome, 'Atendimento'), t.nome, a.estado
                 FROM svc_agendamento a
                 LEFT JOIN core_parceiro p ON p.id = a.cliente_id
                 LEFT JOIN core_parceiro t ON t.id = a.tecnico_id
                WHERE a.company_id = %s AND a.estado IN ('agendado', 'chegou') AND a.inicio >= %s AND a.inicio < %s
                ORDER BY a.inicio LIMIT 6""",
            (hoje, hoje + timedelta(days=7)),
        )
        meses = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
        itens = []
        for ini, titulo, tecnico, estado in linhas:
            ini = ini.astimezone(hoje.tzinfo)
            itens.append(
                dict(dia=f"{ini.day:02d}", mes=meses[ini.month - 1], hoje=ini.date() == hoje.date(), titulo=titulo,
                     apoio=f"{ini:%H:%M}" + (f" · {tecnico}" if tecnico else ""), tom="info" if estado == "agendado" else "ok", tag="Agendado" if estado == "agendado" else "Chegou")
            )
        return itens

    def _fila(self):
        linhas = self._consultar(
            """SELECT o.nome, coalesce(o.cliente_nome, p.nome, '—'), s.nome, o.data_entrada
                 FROM svc_ordem o
                 LEFT JOIN core_parceiro p ON p.id = o.parceiro_id
                 LEFT JOIN svc_situacao s ON s.id = o.situacao_id
                WHERE o.company_id = %s AND o.estado = 'aberta'
                ORDER BY o.data_entrada NULLS LAST, o.nome LIMIT 6"""
        )
        total = self._consultar("SELECT count(*) FROM svc_ordem WHERE company_id = %s AND estado = 'aberta'")[0][0]
        itens = [
            dict(num=f"#{nome or '—'}", cliente=cliente, assunto=f"O.S. {nome or 'sem número'}" + (f" · entrada em {ent:%d/%m/%Y}" if ent else ""), prio="Normal", prio_tom="neutro",
                 sla="—", atrasado=False, resp="", sit=sit or "Aberta", sit_tom="info")
            for nome, cliente, sit, ent in linhas
        ]
        return dict(total=total, itens=itens) if itens else None

    def _situacao(self):
        linhas = self._consultar(
            """SELECT coalesce(s.nome, 'Sem situação'), count(*) FROM svc_ordem o
                 LEFT JOIN svc_situacao s ON s.id = o.situacao_id
                WHERE o.company_id = %s AND o.estado = 'aberta' GROUP BY 1 ORDER BY 2 DESC LIMIT 5"""
        )
        if not linhas:
            return None
        cores = ["#0B6B57", "#86C2B2", "#3D8C78", "#C9E3DA", "#8A8A8E"]
        return dict(fatias=[(n, q, cores[i % 5]) for i, (n, q) in enumerate(linhas)], centro=str(sum(q for _, q in linhas)), rotulo="abertos")
