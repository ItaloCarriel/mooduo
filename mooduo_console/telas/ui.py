"""Componentes das telas da lateral (painel de controle, lista, kanban, ficha, histórico, estados vazios v3).

Só HTML montado aqui é confiável; dados passam por escape (``M``). Classes ``cd-*`` no fim de static/console.css.
"""

from __future__ import annotations

from collections.abc import Sequence

from markupsafe import Markup

from ..componentes import M, ic, juntar, pil

NAV = Markup(" data-nav")


def av(ini: str, nome: str = "", cls: str = "") -> Markup:
    return M('<span class="cd-av {c}" title="{n}">{i}</span>', c=cls, n=nome or ini, i=ini)


def botao(texto, classe="sec", href="#", nova_aba=False, desabilitado=False, icone: str | None = None, nav=False, extra="") -> Markup:
    return M(
        '<a class="cd-bt {c}" href="{h}"{t}{d}{n}{x}>{i}{b}</a>',
        c=classe,
        h=href,
        t=Markup(' target="_blank" rel="noopener noreferrer"') if nova_aba else "",
        d=Markup(' aria-disabled="true"') if desabilitado else "",
        n=NAV if nav else "",
        x=Markup(extra),
        i=ic(icone) if icone else "",
        b=texto,
    )


# ---------------------------------------------------------------- painel de controle
def cp_lista(
    titulo: str,
    novo: str | None = "Novo",
    facetas: Sequence[tuple[str, str, str]] = (),
    q: str = "Buscar…",
    pager: str = "",
    vistas: Sequence[tuple[str, str]] = (),
    atual: str = "lista",
    agrupar: bool = True,
    novo_href: str = "#",
) -> Markup:
    """``vistas`` = [(chave, href)]; ``facetas`` = [(ícone, rótulo, valor)]."""
    fac = juntar(
        M('<span class="cd-faceta">{i}<span class="lbl">{l}</span>{v}<x aria-label="Remover filtro">×</x></span>', i=ic(k), l=rot, v=val)
        for k, rot, val in facetas
    )
    vs = juntar(
        M('<a href="{h}" data-nav aria-label="Vista {v}"{at}>{i}</a>', h=href, v=v, at=Markup(' aria-current="true"') if v == atual else "", i=ic(v))
        for v, href in vistas
    )
    bt = botao(novo, "pri", novo_href) if novo else ""
    ag = M('<a class="lk" href="#">{g}Agrupar por {c}</a>', g=ic("grupo"), c=ic("car")) if agrupar else ""
    pg = (
        M(
            '<span class="cd-pager"><b class="cd-num">{p}</b><a href="#" aria-label="Anterior">{e}</a><a href="#" aria-label="Próxima">{d}</a></span>',
            p=pager, e=ic("esq"), d=ic("dir"),
        )
        if pager
        else ""
    )
    return M(
        '<div class="cd-cp" style="position:sticky"><div class="cd-cp-esq">{bt}<nav class="cd-mig" aria-label="Migalhas"><b>{t}</b></nav></div>'
        '<div class="cd-cp-busca" role="search">{b}{f}<span class="q">{q}</span><a class="tg" href="#" aria-label="Abrir filtros">{c}</a>'
        '<a class="cd-cp-filtro-cel" href="#" aria-label="Filtros e agrupar">{fi}</a></div>'
        '<div class="cd-cp-dir"><a class="lk" href="#">{fi}Filtros {c}</a>{ag}{pg}{vs}</div></div>',
        bt=bt, t=titulo, b=ic("busca"), f=fac, q=q, c=ic("car"), fi=ic("filtro"), ag=ag, pg=pg,
        vs=M('<nav class="cd-vistas" aria-label="Vista">{v}</nav>', v=vs) if vistas else "",
    )


def cp_ficha(pai: str, href: str, nome: str, pager: str = "") -> Markup:
    return M(
        '<div class="cd-cp cp-ficha"><div class="cd-cp-esq"><a class="cd-voltar" href="{h}" data-nav aria-label="Voltar para {p}">{e}</a>'
        '<nav class="cd-mig" aria-label="Migalhas"><a href="{h}" data-nav>{p}</a><span class="sep">/</span><b>{n}</b></nav></div><div></div>'
        '<div class="cd-cp-dir"><a class="lk" href="#">Ações {c}</a>{pg}</div></div>',
        h=href, p=pai, e=ic("esq"), n=nome, c=ic("car"),
        pg=M('<span class="cd-pager cel"><b class="cd-num">{p}</b><a href="#" aria-label="Anterior">{e}</a><a href="#" aria-label="Próximo">{d}</a></span>', p=pager, e=ic("esq"), d=ic("dir")) if pager else "",
    )


def cp_simples(titulo: str, dir_: Markup | str = "") -> Markup:
    return M('<div class="cd-cp cp-ficha"><div class="cd-cp-esq"><nav class="cd-mig"><b>{t}</b></nav></div><div></div><div class="cd-cp-dir">{d}</div></div>', t=titulo, d=dir_)


# ---------------------------------------------------------------- estados
def vz(icone: str, titulo: str, texto: str, bts: Markup | str = "", cls: str = "") -> Markup:
    return M(
        '<div class="cd-vz {c}"><span class="ico">{i}</span><b>{t}</b><p>{p}</p>{b}</div>',
        c=cls, i=ic(icone), t=titulo, p=texto, b=M('<div class="bts">{b}</div>', b=bts) if bts else "",
    )


def fonte_nao_ligada(o_que: str = "Esta área") -> Markup:
    return vz("pulso", "Ainda sem dados", f"{o_que} passa a mostrar dados quando a fonte for ligada.", "", "neutro")


def erro_area(titulo: str, href: str) -> Markup:
    return M(
        '<div class="cd-erro" role="alert"><b>{t}</b><p>A fonte de dados não respondeu. As outras áreas continuam valendo.</p>'
        '<a class="cd-bt sec" href="{h}" data-nav>Tentar de novo</a></div>',
        t=titulo, h=href,
    )


# ---------------------------------------------------------------- lista
def lista(colunas: Sequence[tuple[str, str]], linhas: Sequence[dict], celular: Sequence, grupos: dict[int, tuple[str, str]] | None = None) -> Markup:
    """``colunas`` = [(título, classe)]; ``linhas`` = [{'celulas': [...], 'href': ...}]; ``celular`` = HTML de cada <li>.
    ``grupos`` = {índice da linha antes do qual entra o grupo: (rótulo, contagem)}."""
    th = M('<tr><th class="ck"><i></i></th>{c}</tr>', c=juntar(M('<th class="{c}">{t}</th>', c=c, t=t) for t, c in colunas))
    corpo = []
    for i, ln in enumerate(linhas):
        if grupos and i in grupos:
            rot, cont = grupos[i]
            corpo.append(M('<tr class="grupo"><td colspan="{n}">▾ {r} <small>{c}</small></td></tr>', n=len(colunas) + 1, r=rot, c=cont))
        tds = juntar(M('<td class="{c}">{v}</td>', c=col[1], v=v) for col, v in zip(colunas, ln["celulas"], strict=False))
        corpo.append(M('<tr{d}><td class="ck"><i></i></td>{t}</tr>', d=M(' data-href="{h}"', h=ln["href"]) if ln.get("href") else "", t=tds))
    cel = juntar(M("<li{d}>{c}</li>", d=M(' data-href="{h}"', h=c["href"]) if isinstance(c, dict) and c.get("href") else "", c=c["html"] if isinstance(c, dict) else c) for c in celular)
    return M(
        '<div class="cd-folha tem-cel"><table class="cd-lst"><thead>{th}</thead><tbody>{tr}</tbody></table><ul class="cd-lst-cel">{ce}</ul></div>',
        th=th, tr=juntar(corpo), ce=cel,
    )


def rodape_lista(esq, dir_: Markup | str = "") -> Markup:
    return M('<div class="cd-lst-rodape"><span>{a}</span><span>{b}</span></div>', a=esq, b=dir_)


# ---------------------------------------------------------------- kanban
def kanban_coluna(nome: str, n, sub: Markup | str, cards: Markup, prog: tuple[int, int, int] | None = None, on: bool = False, mais: bool = True) -> Markup:
    p = ""
    if prog and sum(prog):
        tot = sum(prog)
        p = M(
            '<div class="cd-kb-prog" title="Em dia, hoje, atrasado"><i class="ok" style="width:{a:.0f}%"></i><i class="av" style="width:{b:.0f}%"></i><i class="pe" style="width:{c:.0f}%"></i></div>',
            a=prog[0] / tot * 100, b=prog[1] / tot * 100, c=prog[2] / tot * 100,
        )
    return M(
        '<section class="cd-kb-col{on}" aria-label="{n}"><div class="cd-kb-cab"><div class="l1"><b>{n}</b><span class="n">{q}</span>{m}</div>'
        '<small class="cd-num">{s}</small>{p}</div>{c}</section>',
        on=" cel-on" if on else "", n=nome, q=n, m=M('<a class="mais" href="#" aria-label="Novo em {n}">{i}</a>', n=nome, i=ic("mais")) if mais else "", s=sub, p=p, c=cards,
    )


def kanban_card(href: str, corpo: Markup, urgente: bool = False) -> Markup:
    return M('<a class="cd-kb-card{u}" href="{h}" data-nav>{c}</a>', u=" urg" if urgente else "", h=href, c=corpo)


def kanban_etapas(itens: Sequence[tuple[str, str, bool]], cols_cel: int) -> Markup:
    return M(
        '<nav class="cd-kb-etapas" style="--cols-cel:{c}" aria-label="Etapas">{i}</nav>',
        c=cols_cel, i=juntar(M('<a href="#"{at}>{n}<small>{s}</small></a>', at=Markup(' aria-current="true"') if on else "", n=n, s=s) for n, s, on in itens),
    )


def kanban(colunas: Markup, dobrada: tuple[str, str] | None, cols: int) -> Markup:
    d = M('<div class="cd-kb-dobra" title="{n} (dobrada)"><b class="cd-num">{q}</b><span>{n}</span></div>', n=dobrada[0], q=dobrada[1]) if dobrada else ""
    return M('<div class="cd-kb{s}" style="--cols:{c}">{k}{d}</div>', s="" if dobrada else " sem-dobra", c=cols, k=colunas, d=d)


# ---------------------------------------------------------------- ficha
def status(etapas: Sequence[str], atual: str) -> Markup:
    i = etapas.index(atual)
    sp = juntar(
        M('<span class="{c}"{a}>{e}</span>', c="feito" if k < i else "atual" if k == i else "", a=Markup(' aria-current="step"') if k == i else "", e=e)
        for k, e in enumerate(etapas)
    )
    return M(
        '<span class="cd-status-cx"><nav class="cd-status" aria-label="Situação">{s}</nav><div class="cd-status-cel"><span><small>Etapa {i} de {n}</small> · <b>{a}</b></span>{c}</div></span>',
        s=sp, i=i + 1, n=len(etapas), a=atual, c=ic("car"),
    )


def campo(rot, val, req=False, dica="", vazio=False, ro=False) -> Markup:
    return M(
        '<div class="cd-campo"><label>{r}{q}</label><div class="{c}">{v}</div>{d}</div>',
        r=rot, q=Markup('<span class="cd-req" aria-label="obrigatório">*</span>') if req else "",
        c="v" + (" vazio" if vazio else "") + (" ro" if ro else ""), v=val, d=M('<p class="dica">{d}</p>', d=dica) if dica else "",
    )


def grupo(titulo, campos: Sequence, largo=False, extra="") -> Markup:
    return M('<section class="cd-grupo{l}"><h3>{t}{e}</h3>{c}</section>', l=" largo" if largo else "", t=titulo, e=extra, c=juntar(campos))


def smart(itens: Sequence[tuple[str, str, str, str]]) -> Markup:
    """[(href, ícone, valor, rótulo)]."""
    return M('<div class="cd-smart" style="--sm:{n}">{i}</div>', n=len(itens), i=juntar(M('<a href="{h}" data-nav>{i}<b>{v}</b><small>{r}</small></a>', h=h, i=ic(k), v=v, r=r) for h, k, v, r in itens))


def titulo_sheet(rotulo: str, nome: str, tags: Markup, extra: str = "") -> Markup:
    return M('<div class="cd-sheet-titulo"><small>{r}</small><h2>{n}</h2><div class="tags">{t}{e}</div></div>', r=rotulo, n=nome, t=tags, e=M('<span class="cd-rotulo-ex">{x}</span>', x=extra) if extra else "")


def abas(itens: Sequence[tuple[str, str | None]], ativa: int = 0) -> Markup:
    return M(
        '<nav class="cd-abas" role="tablist">{a}</nav>',
        a=juntar(M('<a href="#" role="tab" aria-selected="{s}">{n}{c}</a>', s="true" if k == ativa else "false", n=n, c=M('<span class="n">{c}</span>', c=cnt) if cnt else "") for k, (n, cnt) in enumerate(itens)),
    )


def ev(ini: str, nome: str, quando: str, corpo: Markup | str, cls: str = "", sis: str | None = None) -> Markup:
    a = M('<span class="sis">{i}</span>', i=ic(sis)) if sis else av(ini, nome, "g")
    return M('<div class="cd-ev {c}">{a}<div><header><b>{n}</b><small>{q}</small></header><p>{b}</p></div></div>', c=cls, a=a, n=nome, q=quando, b=corpo)


def dia(rotulo: str) -> Markup:
    return M('<div class="dia">{r}</div>', r=rotulo)


def hist(eventos: Sequence, extra_bt: bool = True) -> Markup:
    bts = M('<div class="bts"><a class="cd-bt sec peq" href="#">{n}Nota</a><a class="cd-bt sec peq" href="#">{r}Atividade</a></div>', n=ic("nota"), r=ic("relogio")) if extra_bt else ""
    if not eventos:
        eventos = [M('<p class="cd-muted" style="padding:12px 16px;margin:0">Sem histórico ainda.</p>')]
    return M('<aside class="cd-hist" aria-label="Histórico"><header><h4>Histórico</h4>{b}</header>{e}</aside>', b=bts, e=juntar(eventos))


def ficha(fluxo: Markup, sheet: Markup, historico: Markup) -> Markup:
    return M('<div class="cd-ficha"><div class="cd-ficha-princ">{f}{s}</div>{h}</div>', f=fluxo, s=sheet, h=historico)


def fluxo(botoes: Markup, st: Markup | str = "") -> Markup:
    return M('<div class="cd-fluxo"><div class="bts">{b}</div>{s}</div>', b=botoes, s=st)


def nota_proposta(texto: Markup | str) -> Markup:
    return M('<div class="cd-nota-proposta">{i}<span>{t}</span></div>', i=ic("alerta"), t=texto)


RODAPE_EXEMPLO = Markup('<p class="cd-rodape">Dados de exemplo. Empresas, pessoas e CNPJs são fictícios.</p>')

__all__ = ["pil"]
