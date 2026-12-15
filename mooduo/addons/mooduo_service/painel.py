"""Painel do salão e da barbearia: os números do dia e do mês, lidos do que já existe (agenda, OS, itens e faturas).

Não há tabela nova de resumo. O dia vai da meia-noite do relógio local do servidor até agora, como no resto do sistema.

* **Faturamento** vem da fatura que o fechamento da OS lança (``svc_ordem.movimento_id`` → ``fin_movimento``, só as lançadas),
  na data da fatura. A OS não guarda o total no banco (é calculado na hora), por isso não se soma pela OS.
* **Comissão** é a soma de ``subtotal × comissão %`` dos itens das OS fechadas, por profissional (funcionário da OS).
* **Papel** (``acesso.papel_do_usuario``): o gerente vê tudo; o atendente (recepção) vê a agenda e os serviços, sem valores;
  o técnico vê só o que é dele.
"""

from __future__ import annotations

import datetime as dt
from urllib.parse import urlencode
from uuid import UUID
from decimal import Decimal

from ...orm import Filter
from ...orm.domain import Raw, compile_domain
from .acesso import papel_do_usuario

ZERO = Decimal("0")
ESTADOS = ("agendado", "chegou", "concluido", "cancelado", "faltou")
ROTULO_ESTADO = {"agendado": "Agendado", "chegou": "Chegou", "concluido": "Concluído", "cancelado": "Cancelado",
                 "faltou": "Faltou"}
SERIE_DIAS = 7
DIAS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")


def limites(periodo: str, agora: dt.datetime | None = None) -> dict:
    """Meia-noite local de hoje, de amanhã, início e fim do período (``hoje`` ou ``mes``)."""
    agora = agora or dt.datetime.now().astimezone()
    hoje = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    amanha = hoje + dt.timedelta(days=1)
    inicio_mes = hoje.replace(day=1)
    proximo_mes = (inicio_mes + dt.timedelta(days=32)).replace(day=1)
    if periodo == "mes":
        return {"agora": agora, "hoje": hoje, "amanha": amanha, "inicio": inicio_mes, "fim": proximo_mes}
    return {"agora": agora, "hoje": hoje, "amanha": amanha, "inicio": hoje, "fim": amanha}


def _pct(valor, maximo) -> int:
    if not maximo or valor <= 0:
        return 0
    return max(3, int(round(100 * float(valor) / float(maximo))))


def _barras(linhas: list[dict], campo: str = "valor") -> list[dict]:
    maximo = max((l[campo] for l in linhas), default=ZERO)
    for l in linhas:
        l["pct"] = _pct(l[campo], maximo)
    return linhas


PARAMS = ("dp_svc", "dp_svc_de", "dp_svc_ate", "dp_svc_tipo", "dp_svc_prof", "dp_svc_metrica")


def link(app, *, modelo="ordem", de, ate, estado="", tipo="", prof="", metrica=""):
    base = "/servicos" if modelo == "ordem" else "/servicos/agendamentos"
    params = {"view": "list", "pd": "1", "dp_svc": "1", "app": app,
              "dp_svc_de": de.isoformat(), "dp_svc_ate": ate.isoformat()}
    params.update({k: str(v) for k, v in {
        "dp_svc_tipo": tipo, "dp_svc_prof": prof, "dp_svc_metrica": metrica, "f": estado,
    }.items() if v})
    return base + "?" + urlencode(params)


def filtro_lista(env, model, p):
    """Mesmo período e recorte do painel, sem acessar registros fora das regras da lista."""
    if model not in ("svc.ordem", "svc.agendamento") or p.get("dp_svc") != "1":
        return Filter.TRUE
    try:
        de = dt.date.fromisoformat(p.get("dp_svc_de", ""))
        ate = dt.date.fromisoformat(p.get("dp_svc_ate", ""))
        if ate < de or (ate - de).days > 31 or ate == dt.date.max:
            raise ValueError("período inválido")
    except (ValueError, TypeError):
        return Filter.in_("id", [])
    papel, tecnico = papel_do_usuario(env.conn, env.user_id, env.company_id, env.acesso.e_super())
    dom = [Filter.eq("company_id", env.company_id)]
    campo_prof = "funcionario_id" if model == "svc.ordem" else "tecnico_id"
    if papel == "tecnico":
        dom.append(Filter.eq(campo_prof, tecnico) if tecnico else Filter.in_("id", []))
    if model == "svc.agendamento":
        dom.extend((Filter.ge("inicio", dt.datetime.combine(de, dt.time.min).astimezone()),
                    Filter.lt("inicio", dt.datetime.combine(ate + dt.timedelta(days=1), dt.time.min).astimezone())))
    else:
        dom.extend((
            Filter.eq("estado", "fechada"),
            Raw("EXISTS (SELECT 1 FROM fin_movimento m WHERE m.id = t.movimento_id "
                "AND m.company_id = t.company_id AND m.estado = 'lancado' AND m.data BETWEEN %s AND %s)", (de, ate)),
        ))
        for key, field in (("dp_svc_tipo", "tipo_id"), ("dp_svc_prof", campo_prof)):
            value = p.get(key)
            if value == "sem":
                dom.append(Filter.is_null(field))
            elif value:
                try:
                    dom.append(Filter.eq(field, UUID(value)))
                except (ValueError, TypeError):
                    return Filter.in_("id", [])
        metrica = p.get("dp_svc_metrica", "")
        if metrica == "cliente":
            if papel != "gerente":
                return Filter.in_("id", [])
            dom.append(Filter.not_null("parceiro_id"))
        elif metrica == "comissao":
            if papel not in ("gerente", "tecnico"):
                return Filter.in_("id", [])
            dom.append(Raw("EXISTS (SELECT 1 FROM svc_item i WHERE i.ordem_id = t.id "
                           "AND i.comissao_percentual > 0)"))
        elif metrica:
            return Filter.in_("id", [])
    return Filter.and_(*dom)


def painel(env, *, periodo: str = "hoje", papel: str = "gerente", tecnico_id=None, agora: dt.datetime | None = None) -> dict:
    """Todos os números do painel da empresa ativa para o período e o papel de quem olha."""
    periodo = "mes" if periodo == "mes" else "hoje"
    lim = limites(periodo, agora)
    cid = env.company_id
    gerente = papel == "gerente"
    so_dele = papel == "tecnico"
    conn = env.conn

    def tec(col: str):
        """Mesmo recorte do perfil e do ORM; aliases são fixos, não vêm da requisição."""
        alias = col.split(".", 1)[0]
        chave = "svc.agendamento" if alias == "a" else "svc.ordem"
        if not env.acesso.pode(chave, "read") or (so_dele and not tecnico_id):
            return " AND false", []
        modelo = env[chave]
        dominio = Filter.and_(modelo._regra_final("read"), modelo._base_domain())
        sql, pars = compile_domain(dominio, modelo._column_types(), alias=alias)
        extra = f" AND ({sql})"
        if so_dele:
            extra += f" AND {col} = %s"
            pars.append(tecnico_id)
        return extra, pars

    # ----------------------------------------------------------------- agenda do período
    t_sql, t_par = tec("a.tecnico_id")
    contagem = dict(conn.execute(
        "SELECT a.estado, count(*) FROM svc_agendamento a WHERE a.company_id = %s AND a.inicio >= %s AND a.inicio < %s"
        + t_sql + " GROUP BY a.estado", [cid, lim["inicio"], lim["fim"]] + t_par).fetchall())
    por_estado = {e: int(contagem.get(e, 0)) for e in ESTADOS}
    realizados = por_estado["concluido"] + por_estado["faltou"]
    agenda = {"total": sum(por_estado.values()), "por_estado": por_estado,
              "faltas": por_estado["faltou"],
              "taxa_falta": round(100 * por_estado["faltou"] / realizados) if realizados else None}

    # ----------------------------------------------------------------- agenda de hoje, por profissional
    t_sql, t_par = tec("a.tecnico_id")
    linhas = conn.execute(
        """SELECT a.id, a.inicio, a.fim, a.estado, coalesce(p.nome, 'Sem profissional'), coalesce(c.nome, a.titulo, ''),
                  coalesce(t.nome, '')
             FROM svc_agendamento a
             LEFT JOIN core_parceiro p ON p.id = a.tecnico_id
             LEFT JOIN core_parceiro c ON c.id = a.cliente_id
             LEFT JOIN svc_tipo t ON t.id = a.tipo_id
            WHERE a.company_id = %s AND a.inicio >= %s AND a.inicio < %s AND a.estado <> 'cancelado'""" + t_sql +
        " ORDER BY 5, a.inicio", [cid, lim["hoje"], lim["amanha"]] + t_par).fetchall()
    por_prof: dict[str, list] = {}
    for aid, ini, fim, estado, prof, cliente, servico in linhas:
        por_prof.setdefault(prof, []).append({
            "id": aid, "hora": ini.astimezone().strftime("%H:%M"), "fim": fim.astimezone().strftime("%H:%M"),
            "estado": estado, "rotulo": ROTULO_ESTADO.get(estado, estado), "cliente": cliente, "servico": servico})
    agenda_hoje = [{"profissional": p, "itens": i} for p, i in por_prof.items()]

    t_sql, t_par = tec("a.tecnico_id")
    proximos = [{
        "id": aid, "quando": ini.astimezone(), "estado": estado, "profissional": prof, "cliente": cliente, "servico": servico,
    } for aid, ini, estado, prof, cliente, servico in conn.execute(
        """SELECT a.id, a.inicio, a.estado, coalesce(p.nome, 'Sem profissional'), coalesce(c.nome, a.titulo, ''), coalesce(t.nome, '')
             FROM svc_agendamento a
             LEFT JOIN core_parceiro p ON p.id = a.tecnico_id
             LEFT JOIN core_parceiro c ON c.id = a.cliente_id
             LEFT JOIN svc_tipo t ON t.id = a.tipo_id
            WHERE a.company_id = %s AND a.inicio >= %s AND a.estado IN ('agendado', 'chegou')""" + t_sql +
        " ORDER BY a.inicio LIMIT 6", [cid, lim["agora"]] + t_par).fetchall()]

    # ----------------------------------------------------------------- serviços (OS fechadas no período)
    d_ini, d_fim = lim["inicio"].date(), lim["hoje"].date()
    t_sql, t_par = tec("o.funcionario_id")
    base_fechadas = (" FROM svc_ordem o JOIN fin_movimento m ON m.id = o.movimento_id AND m.company_id = o.company_id"
                     " WHERE o.company_id = %s AND o.estado = 'fechada' AND m.estado = 'lancado'"
                     " AND m.data >= %s AND m.data <= %s" + t_sql)
    servicos = [{"tipo_id": tipo_id, "nome": nome, "qtd": int(qtd), "valor": Decimal(str(valor)) if gerente else None}
                for tipo_id, nome, qtd, valor in conn.execute(
                    "SELECT o.tipo_id, coalesce(t.nome, 'Sem tipo de atendimento'), count(*), coalesce(sum(m.valor_total), 0)"
                    + base_fechadas.replace("FROM svc_ordem o", "FROM svc_ordem o LEFT JOIN svc_tipo t ON t.id = o.tipo_id", 1)
                    + " GROUP BY 1, 2 ORDER BY 3 DESC, 4 DESC, 1 LIMIT 6", [cid, d_ini, d_fim] + t_par).fetchall()]
    maximo = max((s["qtd"] for s in servicos), default=0)
    for s in servicos:
        s["pct"] = _pct(s["qtd"], maximo)

    # ----------------------------------------------------------------- financeiro (gerente)
    financeiro = None
    if gerente:
        n_os, faturamento = conn.execute("SELECT count(*), coalesce(sum(m.valor_total), 0)" + base_fechadas,
                                         [cid, d_ini, d_fim] + t_par).fetchone()
        faturamento = Decimal(str(faturamento))
        clientes = conn.execute("SELECT count(DISTINCT o.parceiro_id)" + base_fechadas + " AND o.parceiro_id IS NOT NULL",
                                [cid, d_ini, d_fim] + t_par).fetchone()[0]
        novos = conn.execute(
            """SELECT count(*) FROM (SELECT o.parceiro_id FROM svc_ordem o
                                      WHERE o.company_id = %s AND o.parceiro_id IS NOT NULL AND o.estado <> 'cancelada'
                                      GROUP BY o.parceiro_id HAVING min(o.data_entrada) >= %s) x""", [cid, d_ini]).fetchone()[0]
        serie_ini = d_fim - dt.timedelta(days=SERIE_DIAS - 1)
        por_dia = {d: Decimal(str(v)) for d, v in conn.execute(
            "SELECT m.data, coalesce(sum(m.valor_total), 0)" + base_fechadas + " GROUP BY m.data", [cid, serie_ini, d_fim] + t_par).fetchall()}
        serie = [{"dia": serie_ini + dt.timedelta(days=i), "rotulo": DIAS[(serie_ini + dt.timedelta(days=i)).weekday()],
                  "valor": por_dia.get(serie_ini + dt.timedelta(days=i), ZERO)} for i in range(SERIE_DIAS)]
        _barras(serie)
        financeiro = {"faturamento": faturamento, "os": int(n_os), "clientes": int(clientes), "novos": int(novos),
                      "ticket": (faturamento / n_os).quantize(Decimal("0.01")) if n_os else ZERO, "serie": serie}

    # ----------------------------------------------------------------- comissão (gerente: todos; técnico: a dele)
    comissao = None
    if gerente or so_dele:
        t_sql, t_par = tec("o.funcionario_id")
        comissao = [{"prof_id": prof_id, "nome": nome, "valor": Decimal(str(valor))} for prof_id, nome, valor in conn.execute(
            """SELECT o.funcionario_id, coalesce(p.nome, 'Sem profissional'), sum(i.subtotal * i.comissao_percentual / 100)
                 FROM svc_item i
                 JOIN svc_ordem o ON o.id = i.ordem_id
                 JOIN fin_movimento m ON m.id = o.movimento_id AND m.company_id = o.company_id
                 LEFT JOIN core_parceiro p ON p.id = o.funcionario_id
                WHERE o.company_id = %s AND o.estado = 'fechada' AND m.estado = 'lancado'
                  AND m.data >= %s AND m.data <= %s AND i.comissao_percentual > 0""" + t_sql +
            " GROUP BY 1, 2 HAVING sum(i.subtotal * i.comissao_percentual / 100) > 0 ORDER BY 3 DESC, 1 LIMIT 8",
            [cid, d_ini, d_fim] + t_par).fetchall()]
        _barras(comissao)

    return {"de": d_ini, "ate": d_fim, "agenda_ate": (lim["fim"] - dt.timedelta(days=1)).date(), "periodo": periodo, "papel": papel, "gerente": gerente, "tecnico": so_dele, "agora": lim["agora"],
            "agenda": agenda, "agenda_hoje": agenda_hoje, "proximos": proximos, "servicos": servicos,
            "financeiro": financeiro, "comissao": comissao}
