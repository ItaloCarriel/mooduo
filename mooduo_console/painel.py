"""Monta o painel por papel: faixa, Visão, KPIs e a grade de blocos. Cada bloco tem seu ``try``: o erro fica só nele."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from markupsafe import Markup

from . import componentes as c
from .dados import ESCOPOS, PAPEIS, Contexto, FonteDados, KpiValor

log = logging.getLogger("mooduo.console")
TZ = ZoneInfo("America/Manaus")
_SEMANA = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
_MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]

# KPIs por papel: (id, ícone, rótulo, tom quando há dado). O valor vem da fonte; sem valor = "—".
KPIS = {
    "vendedor": [("leads", "lead", "Leads novos (7 dias)", ""), ("demos", "demo", "Demos agendadas", ""), ("propostas", "prop", "Propostas abertas", "aviso"), ("fechados", "vendas", "Fechados no mês", "")],
    "suporte": [("abertos", "chamado", "Chamados abertos", ""), ("atrasados", "relogio", "Atrasados (SLA)", "perigo"), ("atencao", "clientes", "Clientes em atenção", "aviso"), ("demos_hoje", "demo", "Demos e visitas hoje", "")],
    "implantador": [("impl_andamento", "impl", "Implantações em andamento", ""), ("etapas_atrasadas", "relogio", "Etapas atrasadas", "perigo"), ("treinamentos", "agenda", "Treinamentos da semana", ""), ("sem_sincronizar", "clientes", "Clientes sem sincronizar", "aviso")],
    "tecnico": [("visitas_hoje", "agenda", "Visitas hoje", ""), ("chamados_campo", "chamado", "Chamados de campo", "perigo"), ("equipamentos", "config", "Equipamentos a configurar", ""), ("retornos", "relogio", "Retornos pendentes", "aviso")],
}
# Blocos por papel: (id, classe da grade)
BLOCOS = {
    "vendedor": [("funil", "cd-g2"), ("agenda", ""), ("negociacoes", "cd-g2"), ("implantacao", ""), ("acesso", "cd-g3")],
    "suporte": [("fila", "cd-g2"), ("situacao", ""), ("saude", "cd-g2"), ("agenda", ""), ("chamados_dia", "cd-g2"), ("implantacao", ""), ("acesso", "cd-g3")],
    "implantador": [("implantacao", "cd-g2"), ("agenda", ""), ("saude", "cd-g2"), ("acesso", "")],
    "tecnico": [("fila", "cd-g2"), ("agenda", ""), ("saude", "cd-g2"), ("acesso", "")],
}
_VAZIO_SUB = {"funil": "Sem negócios", "agenda": "Próximos dias", "negociacoes": "Nenhuma", "implantacao": "Nenhuma", "fila": "Nenhum chamado", "situacao": "Abertos agora", "saude": "Versão, sincronização e certificado A1", "chamados_dia": "Últimos 14 dias", "acesso": "Demos e bases de clientes"}
_TITULO = {"funil": "Funil de vendas", "agenda": "Demos e visitas", "negociacoes": "Negociações em andamento", "implantacao": "Implantação em andamento", "fila": "Fila de suporte", "situacao": "Chamados por situação", "saude": "Saúde dos clientes", "chamados_dia": "Chamados por dia", "acesso": "Acesso rápido"}
_LINK = {"funil": "Abrir Vendas", "agenda": "Abrir agenda", "negociacoes": "Ver todas", "implantacao": "Todas", "fila": "Abrir Suporte", "situacao": "Ver filas", "saude": "Abrir Clientes", "chamados_dia": "", "acesso": ""}
_VAZIO = {
    "funil": ("Nenhum lead neste mês", "O funil aparece quando o ERP tiver oportunidades de venda.", ("Novo lead", "pri")),
    "agenda": ("Agenda livre nos próximos 7 dias", "Marque uma demo com um lead ou uma visita técnica.", ("Agendar", "sec")),
    "negociacoes": ("Nenhuma negociação em andamento", "Quando houver propostas, o próximo passo de cada uma aparece aqui.", ("Novo lead", "sec")),
    "implantacao": ("Nenhuma implantação em andamento", "Quando um negócio for fechado, as etapas aparecem aqui, com o responsável de cada uma.", None),
    "fila": ("Nenhum chamado na fila", "As ordens de serviço abertas da Mooduo aparecem aqui como chamados.", ("Novo chamado", "sec")),
    "situacao": ("Nenhum chamado aberto", "A fila está vazia.", None),
    "saude": ("Sem sincronização dos clientes ainda", "Versão, certificado A1 e NF-e rejeitadas chegam quando as lojas enviarem o batimento.", None),
    "chamados_dia": ("Nenhum chamado nos últimos 14 dias", "Os chamados abertos e resolvidos por dia aparecem aqui.", None),
    "acesso": ("Nenhum cliente com login cadastrado", "Cada cliente aparece aqui com o endereço do login dele, quando o cadastro de clientes e subdomínios existir.", None),
}

_ICONE_VAZIO = {"funil": "vendas", "agenda": "agenda", "negociacoes": "prop", "implantacao": "impl", "fila": "chamado", "situacao": "chamado", "saude": "clientes", "chamados_dia": "chamado", "acesso": "clientes"}
# Botões da faixa que continuam mesmo sem dados (a ação não depende da fonte)
ACOES_PADRAO = {
    "vendedor": [("Novo lead", "branco"), ("Agendar demo", "contorno")],
    "suporte": [("Pegar o próximo da fila", "branco"), ("Novo chamado", "contorno")],
    "tecnico": [("Ver visitas de hoje", "branco"), ("Registrar visita", "contorno")],
    "implantador": [("Abrir implantações", "branco"), ("Agendar treinamento", "contorno")],
}
# Fila do técnico sem chamados de campo (hoje a O.S. não tem como ser marcada "de campo")
_VAZIO_CAMPO = (
    "Chamados de campo",
    "Nenhum chamado de campo",
    "Nenhum chamado de campo por enquanto",
    "Os chamados que pedem visita ao cliente vão aparecer aqui quando a ordem de serviço puder ser marcada como “de campo”. "
    "Até lá, veja todos os chamados em Suporte.",
    ("Abrir Suporte", "sec"),
)


@dataclass
class Pagina:
    papel: str
    escopo: str
    usuario: str
    iniciais: str
    cargo: str
    papeis: list[tuple[str, str]]  # papéis que a pessoa pode ver (seletor Visão)
    todos: bool  # pode ver "Todos"
    fonte: FonteDados
    hoje: datetime
    exemplo: bool = False


# ---------------------------------------------------------------- desenho de cada bloco (dados -> (subtítulo, corpo))
def _funil(d, pg):
    return d.get("sub", "Mensalidade prevista por etapa"), c.funil(d["etapas"], d.get("conversoes", []))


def _agenda(d, pg):
    return "Hoje e próximos dias", c.agenda_lista(d)


def _negociacoes(d, pg):
    def quando(n):
        return c.M('<span class="atras">{q}</span>', q=n["quando"]) if n.get("atrasado") else n["quando"]

    linhas = [(c.M("<b>{a}</b><small>{r}</small>", a=n["cliente"], r=n["ramo"]), c.pil(n["tom"], n["etapa"]), c.brl(n["mensalidade"]), n["proximo"], quando(n)) for n in d]
    cel = [
        c.M(
            '<b>{a}</b><b class="dir cd-num">{m}</b><small>{r} · {p} {q}</small><span class="dir">{e}</span>',
            a=n["cliente"], m=c.brl(n["mensalidade"]), r=n["ramo"], p=n["proximo"].lower(), q=n["quando"].lower(), e=c.pil(n["tom"], n["etapa"]),
        )
        for n in d[:4]
    ]
    cols = [("Cliente", "cli"), ("Etapa", ""), ("Mensalidade", "dir"), ("Próximo passo", "quebra"), ("Quando", "")]
    return "Ordenadas pelo próximo passo", c.tabela(cols, linhas, cel)


def _implantacao(d, pg):
    corpo, feitos, total = c.passos(d["cliente"], d["sub"], d["linhas"])
    return f"{feitos} de {total} etapas concluídas", corpo


def _fila(d, pg):
    itens = d["itens"]
    linhas = [
        (
            c.M("<b>{cl}</b><small>{n}</small>", cl=i["cliente"], n=i["num"]),
            i["assunto"],
            c.pil(i["prio_tom"], i["prio"]),
            c.M('<span class="atras">{s}</span>', s=i["sla"]) if i.get("atrasado") else i["sla"],
            i.get("resp") or "—",
            c.pil(i["sit_tom"], i["sit"]),
        )
        for i in itens
    ]
    cel = [
        c.M('<b>{n} · {cl}</b><span class="dir">{sit}</span><small>{a}</small><span class="dir">{s}</span>', n=i["num"], cl=i["cliente"], sit=c.pil(i["sit_tom"], i["sit"]), a=i["assunto"],
            s=c.M('<span class="atras">{s}</span>', s=i["sla"]) if i.get("atrasado") else i["sla"])
        for i in itens[:5]
    ]
    cols = [("Cliente", "cli"), ("Assunto", "suj"), ("Prior.", ""), ("SLA", ""), ("Resp.", ""), ("Situação", "")]
    if d.get("campo"):
        return f"Chamados de campo · {len(itens)}", c.tabela(cols, linhas, cel)
    return f"Mais urgentes primeiro · {len(itens)} de {d.get('total', len(itens))}", c.tabela(cols, linhas, cel)


def so_campo(d: dict) -> dict | None:
    """Técnico: só chamados de campo (``campo=True``). Fonte sem esse campo = nenhum chamado de campo."""
    itens = [i for i in d.get("itens", []) if i.get("campo")]
    return dict(d, itens=itens, total=len(itens), campo=True) if itens else None


def _situacao(d, pg):
    return "Abertos agora", c.rosca(d["fatias"], d["centro"], d["rotulo"])


def _saude(d, pg):
    def a1(i):
        return c.M('<span class="{t}">{x}</span>', t=i["a1_tom"], x=i["a1"])

    linhas = [(i["cliente"], i["versao"], i["sincronizou"], a1(i), i["nfe"], c.pil(i["tom"], i["sit"])) for i in d]
    cel = [
        c.M('<b>{a}</b><span class="dir">{p}</span><small>{v}sincronizou {s} · A1 {x}</small>{n}',
            a=i["cliente"], p=c.pil(i["tom"], i["sit"]), v=("v" + i["versao"] + " · ") if i["versao"] != "—" else "", s=i["sincronizou"], x=i["a1"],
            n=c.M('<span class="dir"><small>{n} NF-e rejeitadas (7 d)</small></span>', n=i["nfe"]) if _positivo(i["nfe"]) else "")
        for i in d[:5]
    ]
    cols = [("Cliente", ""), ("Versão", ""), ("Sincronizou", ""), ("Certificado A1", ""), ("NF-e rej. 7 d", "dir"), ("Saúde", "")]
    return "Versão, sincronização, certificado A1 e NF-e rejeitadas", c.tabela(cols, linhas, cel)


def _positivo(n) -> bool:
    try:
        return int(str(n)) > 0
    except ValueError:
        return False


def _chamados_dia(d, pg):
    return "Últimos 14 dias", c.chamados_por_dia(d["abertos"], d["resolvidos"], pg.hoje.date())


def _acesso(d, pg):
    return "Demos e bases de clientes", c.ambientes(d)


_DESENHO = {"funil": _funil, "agenda": _agenda, "negociacoes": _negociacoes, "implantacao": _implantacao, "fila": _fila, "situacao": _situacao, "saude": _saude, "chamados_dia": _chamados_dia, "acesso": _acesso}


def desenhar_bloco(bid: str, cls: str, pg: Pagina, ctx: Contexto) -> Markup:
    """Um bloco completo; qualquer falha da fonte vira o estado de erro só deste bloco."""
    titulo, link = _TITULO[bid], _LINK[bid]
    try:
        dados = pg.fonte.bloco(bid, ctx)
        if bid == "fila" and pg.papel == "tecnico":
            dados = so_campo(dados) if dados else None
            if not dados:
                ct, cs, vt, vp, va = _VAZIO_CAMPO
                return c.bloco(bid, cls, ct, cs, c.vazio(vt, vp, va, _ICONE_VAZIO[bid]), link)
        if not dados:
            vt, vp, va = _VAZIO[bid]
            return c.bloco(bid, cls, titulo, _VAZIO_SUB[bid], c.vazio(vt, vp, va, _ICONE_VAZIO[bid]), link)
        sub, corpo = _DESENHO[bid](dados, pg)
        return c.bloco(bid, cls, titulo, sub, corpo, link)
    except Exception:
        log.exception("console: bloco %s falhou", bid)
        return c.bloco(bid, cls, titulo, "Indisponível", c.erro(f"Não foi possível ler “{titulo}”", "A fonte de dados não respondeu. Os outros blocos continuam valendo.", bid), link)


def _kpis(pg: Pagina, ctx: Contexto) -> Markup:
    try:
        valores = pg.fonte.kpis(ctx)
    except Exception:
        log.exception("console: kpis falharam")
        valores = {}
    mes = _MESES[pg.hoje.month - 1]
    out = []
    for kid, icone, rotulo, tom in KPIS[pg.papel]:
        rotulo = rotulo.replace("no mês", f"em {mes}")
        kv: KpiValor | None = valores.get(kid)
        if kv is None:
            out.append(c.kpi("", icone, rotulo, "—", "Sem dados ainda"))
        else:
            out.append(c.kpi(kv.tom if kv.tom is not None else tom, icone, rotulo, kv.valor, kv.sub))
    return c.M('<section class="cd-kpis">{k}</section>', k=c.juntar(out))


def _saudacao(pg: Pagina) -> str:
    h = pg.hoje.hour
    return "Bom dia" if h < 12 else ("Boa tarde" if h < 18 else "Boa noite")


def _faixa(pg: Pagina, ctx: Contexto) -> Markup:
    try:
        f = pg.fonte.faixa(ctx)
    except Exception:
        log.exception("console: faixa falhou")
        f = None
    d = pg.hoje
    quando = f"{_SEMANA[d.weekday()]}, {d:%d/%m/%Y}."
    primeiro = pg.usuario.split()[0] if pg.usuario else ""
    if not f:
        return c.faixa(f"{_saudacao(pg)}, {primeiro}", f"{quando} Ainda não há dados para este painel.", ACOES_PADRAO.get(pg.papel, []), None)
    return c.faixa(f"{_saudacao(pg)}, {primeiro}", f"{quando} {f['texto']}", f.get("acoes", []), f.get("meta"))


def contexto(pg: Pagina, email: str = "") -> Contexto:
    return Contexto(papel=pg.papel, escopo=pg.escopo, usuario=pg.usuario, email=email)


def lateral_itens(pg: Pagina, ctx: Contexto, ativo: str = "painel") -> list[dict]:
    try:
        cont = pg.fonte.contadores(ctx)
    except Exception:
        log.exception("console: contadores falharam")
        cont = {}
    base = [("painel", "Painel", "/"), ("clientes", "Clientes", "/clientes"), ("vendas", "Vendas", "/vendas"), ("impl", "Implantação", "/implantacao"), ("suporte", "Suporte", "/suporte"), ("agenda", "Agenda", "/agenda"), ("demo", "Demos", "/demos")]
    return [
        dict(icone=k, nome=n, href=h, ativo=(k == ativo), contador=cont.get(k, ""), alerta=(k == "suporte" and pg.papel == "suporte" and bool(cont.get(k))))
        for k, n, h in base
    ]


def miolo(pg: Pagina, ctx: Contexto) -> Markup:
    """Conteúdo do ``<main>``: faixa, Visão, KPIs, grade e rodapé."""
    blocos = c.juntar(desenhar_bloco(b, cls, pg, ctx) for b, cls in BLOCOS[pg.papel])
    rodape = "Dados de exemplo. Empresas e pessoas são fictícias." if pg.exemplo else ""
    return c.M(
        '{f}{v}{k}<div class="cd-grade v-{p}">{b}</div>{r}',
        p=pg.papel,
        f=_faixa(pg, ctx),
        v=c.visao(pg.papel, pg.papeis, pg.escopo, pg.todos),
        k=_kpis(pg, ctx),
        b=blocos,
        r=c.M('<p class="cd-rodape">{x}</p>', x=rodape) if rodape else "",
    )


def papel_valido(p: str | None) -> bool:
    return p in dict(PAPEIS)


def escopo_valido(e: str | None) -> bool:
    return e in ESCOPOS


def agora() -> datetime:
    return datetime.now(TZ)


__all__ = ["BLOCOS", "KPIS", "Pagina", "desenhar_bloco", "miolo", "contexto", "lateral_itens", "agora"]
