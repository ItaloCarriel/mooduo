"""Agenda: semana (seg a sáb, 08:00–18:00) no computador; lista por dia no celular. Fonte: svc.agendamento."""

from __future__ import annotations

from datetime import date, timedelta

from markupsafe import Markup

from .. import componentes as c
from . import ui

DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb"]
NOME_TIPO = {"visita": "Visita", "demo": "Demo", "trein": "Treinamento"}
TOM_TIPO = {"visita": "info", "demo": "ok", "trein": "aviso"}


def hhmm(h: float) -> str:
    return f"{int(h):02d}:{int(round((h % 1) * 60)):02d}"


def semana(eventos: list[dict], segunda: date, hoje: date, agora_h: float | None) -> Markup:
    cab = c.M('<div class="cd-sem-cab"><div></div>{d}</div>', d=c.juntar(
        c.M('<div class="{h}"><small>{d}</small><b>{n}</b></div>', h="hoje" if segunda + timedelta(days=i) == hoje else "", d=DIAS[i], n=f"{(segunda + timedelta(days=i)).day:02d}") for i in range(6)))
    hrs = c.juntar(c.M('<div class="hr" style="grid-row:{r}">{h:02d}:00</div>', r=(h - 8) * 2 + 1, h=h) for h in range(8, 18))
    cols = c.juntar(c.M('<div class="col{h}" style="grid-column:{c}"></div>', h=" hoje" if segunda + timedelta(days=i) == hoje else "", c=i + 2) for i in range(6))
    evs = []
    for e in eventos:
        d = e["dia"]
        if not 0 <= d <= 5:
            continue
        a, b = max(e["ini"], 8), min(e["fim"], 18)
        if b <= a:
            continue
        evs.append(c.M(
            '<a href="#" class="cd-ag {t}" style="grid-column:{c};grid-row:{r1}/{r2}"><b>{ti}</b><span>{a}–{b} · {s}</span></a>',
            t=e.get("tipo", "visita"), c=d + 2, r1=int((a - 8) * 2) + 1, r2=int((b - 8) * 2) + 1, ti=e["titulo"], a=hhmm(e["ini"]), b=hhmm(e["fim"]), s=e.get("sub", ""),
        ))
    agora = ""
    if agora_h is not None and 8 <= agora_h <= 18 and segunda <= hoje <= segunda + timedelta(days=5):
        agora = c.M('<div class="cd-agora" style="grid-row:{r};grid-column:{c}/{c2}" aria-label="Agora {h}"></div>', r=int((agora_h - 8) * 2) + 1, c=(hoje - segunda).days + 2, c2=(hoje - segunda).days + 3, h=hhmm(agora_h))
    sem = c.M('<div class="cd-sem-wrap" style="position:relative">{c}<div class="cd-sem">{h}{k}{e}{a}</div></div>', c=cab, h=hrs, k=cols, e=c.juntar(evs), a=agora)
    # celular: lista por dia
    cel = []
    for i in range(6):
        for e in [x for x in eventos if x["dia"] == i]:
            d = segunda + timedelta(days=i)
            cel.append(c.M('<li class="{h}"><div class="dia"><b>{n}</b><small>{d}</small></div><span><b>{t}</b><small>{a}–{b} · {s}</small></span>{p}</li>',
                           h="hoje" if d == hoje else "", n=f"{d.day:02d}", d=DIAS[i], t=e["titulo"].split(" · ")[-1], a=hhmm(e["ini"]), b=hhmm(e["fim"]), s=e.get("sub", ""),
                           p=c.pil(TOM_TIPO.get(e.get("tipo"), "info"), NOME_TIPO.get(e.get("tipo"), "Visita"))))
    lista_cel = c.M('<div class="cd-ag-cel cd-bloco"><ul class="cd-agenda">{c}</ul></div>', c=c.juntar(cel)) if cel else ""
    leg = c.M('<div class="cd-ag-leg"><span><i style="background:var(--cd-link)"></i>Visita</span><span><i style="background:var(--cd-verde)"></i>Demo</span>'
              '<span><i style="background:#B87A14"></i>Treinamento</span>{a}</div>',
              a=c.M('<span style="margin-left:auto">Agora: <b class="cd-num" style="color:var(--cd-perigo)">{h}</b></span>', h=hhmm(agora_h)) if agora else "")
    return c.M("{l}{s}{c}", l=leg, s=sem, c=lista_cel)


def controle(segunda: date) -> Markup:
    sab = segunda + timedelta(days=5)
    return c.M(
        '<div class="cd-cp"><div class="cd-cp-esq"><a class="cd-bt pri" href="#">Agendar</a><nav class="cd-mig"><b>Agenda</b></nav></div>'
        '<div class="cd-cp-busca" role="search">{b}<span class="q">Buscar cliente ou pessoa…</span><a class="tg" href="#">{c}</a>'
        '<a class="cd-cp-filtro-cel" href="#" aria-label="Filtros">{f}</a></div>'
        '<div class="cd-cp-dir"><a class="cd-bt sec peq" href="#">Hoje</a><span class="cd-pager cel"><a href="#" aria-label="Semana anterior">{e}</a>'
        '<b class="cd-num">{i}–{f2} {m}</b><a href="#" aria-label="Próxima semana">{d}</a></span>'
        '<nav class="cd-seg" aria-label="Período"><a href="#">Dia</a><a href="#" aria-current="true">Semana</a><a href="#">Mês</a></nav></div></div>',
        b=c.ic("busca"), c=c.ic("car"), f=c.ic("filtro"), e=c.ic("esq"), d=c.ic("dir"), i=segunda.day, f2=sab.day, m=["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"][sab.month - 1] + f" {sab.year}",
    )


def vazio(fonte_ligada: bool) -> Markup:
    if not fonte_ligada:
        return c.M('<div class="cd-folha">{v}</div>', v=ui.fonte_nao_ligada("A agenda"))
    return c.M('<div class="cd-folha">{v}</div>', v=ui.vz("agenda", "Semana livre", "Nenhuma visita, demo ou treinamento nesta semana.", ui.botao("Agendar", "pri")))
