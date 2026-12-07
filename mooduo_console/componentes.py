"""Componentes de HTML do console (lateral, barra, KPI, blocos, tabelas, gráficos em SVG gerado no servidor).

Tudo que vem de dados passa por ``markupsafe`` (escape); só o que este módulo monta é HTML confiável.
Sem biblioteca de gráficos. Classes ``cd-*`` em static/console.css.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from datetime import date, timedelta

from markupsafe import Markup
from markupsafe import escape as E

# Ícones (traço de 1,6, 24x24)
P = {
    "painel": '<rect x="3" y="3" width="7" height="8" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="15" width="7" height="6" rx="1"/>',
    "clientes": '<path d="M4 20V8l8-4 8 4v12"/><path d="M9 20v-6h6v6M8 10h.01M12 10h.01M16 10h.01"/>',
    "vendas": '<path d="M3 5h18l-7 8v6l-4-2v-4z"/>',
    "impl": '<path d="M14.5 5.5a4 4 0 00-5 5L3 17l4 4 6.5-6.5a4 4 0 005-5l-2.5 2.5-2.5-.5-.5-2.5z"/>',
    "suporte": '<path d="M4 13v-1a8 8 0 0116 0v1"/><rect x="3" y="13" width="4" height="6" rx="1.5"/><rect x="17" y="13" width="4" height="6" rx="1.5"/><path d="M19 19c0 1.5-2 2.5-5 2.5"/>',
    "agenda": '<rect x="4" y="5" width="16" height="15" rx="1.5"/><path d="M4 10h16M9 3v4M15 3v4"/>',
    "demo": '<rect x="3" y="4" width="18" height="12" rx="1.5"/><path d="M8 20h8M12 16v4M10 8.5v3l3-1.5z"/>',
    "config": '<circle cx="12" cy="12" r="3"/><path d="M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M5.6 18.4l1.8-1.8M16.6 7.4l1.8-1.8"/>',
    "sair": '<path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10"/>',
    "busca": '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4.2-4.2"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "lead": '<circle cx="12" cy="8" r="3.5"/><path d="M5 20c.8-3.6 3.4-5.5 7-5.5s6.2 1.9 7 5.5"/>',
    "prop": '<path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5M10 13h6M10 17h4"/>',
    "chamado": '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9h8M8 12h5"/>',
    "relogio": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3 2"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "car": '<path d="M8 10l4 4 4-4"/>',
    "esq": '<path d="M14 6l-6 6 6 6"/>', "dir": '<path d="M10 6l6 6-6 6"/>',
    "lista": '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
    "kanban": '<rect x="3" y="4" width="5" height="16" rx="1"/><rect x="10" y="4" width="5" height="10" rx="1"/><rect x="17" y="4" width="4" height="13" rx="1"/>',
    "filtro": '<path d="M4 5h16l-6 7.5V19l-4-2v-4.5z"/>',
    "grupo": '<path d="M4 6h16M7 12h10M10 18h4"/>',
    "estrela": '<path d="M12 4l2.4 5 5.4.6-4 3.7 1.1 5.3L12 16l-4.9 2.6 1.1-5.3-4-3.7 5.4-.6z"/>',
    "mais": '<path d="M12 5v14M5 12h14"/>',
    "cadeado": '<rect x="5" y="11" width="14" height="9" rx="1.5"/><path d="M8 11V8a4 4 0 018 0v3"/>',
    "reiniciar": '<path d="M4 12a8 8 0 1 0 2.3-5.6"/><path d="M4 4v4h4"/>',
    "pessoa": '<circle cx="12" cy="8" r="3.5"/><path d="M5 20c.8-3.6 3.4-5.5 7-5.5s6.2 1.9 7 5.5"/>',
    "doc": '<path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5M10 13h6M10 17h4"/>',
    "alerta": '<path d="M12 4l9 16H3z"/><path d="M12 10v4M12 17h.01"/>',
    "nota": '<path d="M5 4h14v12l-4 4H5z"/><path d="M15 20v-4h4"/>',
    "pulso": '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
    "ext": '<path d="M14 4h6v6M20 4l-9 9M18 14v5H5V6h5"/>',
}
MARCA = Markup(
    '<svg viewBox="0 0 64 64" aria-hidden="true"><rect class="m1" x="7" y="18" width="24" height="24" rx="3" fill="#fff"/>'
    '<rect class="m2" x="35.5" y="19.5" width="21" height="21" rx="3" fill="none" stroke="#fff" stroke-width="3.2"/></svg>'
)


def M(modelo: str, **kw) -> Markup:
    """HTML confiável do modelo; os valores de ``kw`` são escapados (a menos que já sejam Markup)."""
    return Markup(modelo).format(**kw)


def juntar(partes: Iterable) -> Markup:
    return Markup("").join(partes)


def ic(nome: str) -> Markup:
    return Markup(f'<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">{P[nome]}</svg>')


def pil(tom: str, texto) -> Markup:
    """Pílula de situação (as únicas pílulas do console)."""
    return M('<span class="cd-tag {t}">{x}</span>', t=tom, x=texto)


def brl(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def hl(destaque: str, resto: str, tom: str = "") -> Markup:
    """Destaque colorido (up/dn/wa) seguido do texto de apoio, como no subtítulo de um KPI."""
    if not destaque:
        return M("{r}", r=resto)
    return M('<span class="{t}">{d}</span> {r}', t=tom, d=destaque, r=resto)


# ---------------------------------------------------------------- estrutura da página
def lateral(itens: Sequence[dict], nome: str, cargo: str, iniciais: str, config: str | None = "/configuracoes", config_ativo: bool = False) -> Markup:
    """``config``: link de Configurações (None = esconde, D8: só gerente/admin). Os itens de trabalho levam ``data-nav``."""
    nav = juntar(
        M(
            '<a href="{href}" data-nav title="{n}"{at}>{i}<span>{n}</span>{c}</a>',
            href=it.get("href", "#"),
            n=it["nome"],
            at=Markup(' aria-current="page"') if it.get("ativo") else "",
            i=ic(it["icone"]),
            c=M('<em class="cd-cont {cl}">{c}</em>', cl="alerta" if it.get("alerta") else "", c=it["contador"]) if it.get("contador") else "",
        )
        for it in itens
    )
    cfgl = (
        M('<a href="{cfg}" title="Configurações"{cfga}{dnav}>{ci}<span>Configurações</span></a>', cfg=config, cfga=Markup(' aria-current="page"') if config_ativo else "", dnav=Markup(" data-nav"), ci=ic("config"))
        if config
        else ""
    )
    return M(
        '<aside class="cd-lat" id="cd-lateral" aria-label="Navegação">'
        '<div class="cd-marca">{marca}<b>Mooduo</b><span class="cd-tag claro">Cloud · Equipe</span></div>'
        '<p class="cd-aviso-int">Uso interno da equipe Mooduo.</p>'
        '<nav class="cd-nav"><h6>Trabalho</h6>{nav}<hr>'
        '{cfgl}<a href="#" title="Sair">{si}<span>Sair</span></a></nav>'
        '<div class="cd-lat-rodape"><div class="cd-usuario"><span class="cd-avatar">{ini}</span><span><b>{nome}</b><small>{cargo} · Equipe Mooduo</small></span></div></div>'
        "</aside>",
        marca=MARCA,
        nav=nav,
        cfgl=cfgl,
        si=ic("sair"),
        ini=iniciais,
        nome=nome,
        cargo=cargo,
    )


def barra(titulo: str, nome: str, iniciais: str) -> Markup:
    return M(
        '<header class="cd-barra"><button class="cd-menu-bt" type="button" aria-label="Abrir menu" aria-controls="cd-lateral" aria-expanded="false">{menu}</button>'
        "<h1>{t}</h1>"
        '<label class="cd-busca">{b}<span>Buscar cliente, lead, chamado…</span><kbd>Ctrl K</kbd></label>'
        '<a class="cd-busca-ic" href="#" aria-label="Buscar">{b}</a>'
        '<span class="cd-avatar" title="{nome}">{ini}</span></header>',
        menu=ic("menu"),
        t=titulo,
        b=ic("busca"),
        nome=nome,
        ini=iniciais,
    )


def visao(atual: str, papeis: Sequence[tuple[str, str]], escopo: str, todos: bool = True) -> Markup:
    """Segmentos de papel e de escopo (Meus | Todos). ``papeis`` = [(chave, rótulo)]."""

    def a(href, texto, ativo):
        return M('<a href="{h}"{at}>{t}</a>', h=href, at=Markup(' aria-current="true"') if ativo else "", t=texto)

    pap = juntar(a(f"?visao={k}&escopo={escopo}", n, k == atual) for k, n in papeis)
    esc = ""
    if todos:
        esc = M(
            '<nav class="cd-seg cd-meus" aria-label="Escopo">{m}{t}</nav>',
            m=a(f"?visao={atual}&escopo=meus", "Meus", escopo == "meus"),
            t=a(f"?visao={atual}&escopo=todos", "Todos", escopo == "todos"),
        )
    sel = M('<span>Visão</span><nav class="cd-seg papel" aria-label="Visão por papel">{p}</nav>', p=pap) if len(papeis) > 1 else ""
    return M('<div class="cd-visao">{s}{e}</div>', s=sel, e=esc) if (sel or esc) else Markup("")


def faixa(titulo: str, texto: str, acoes: Sequence[tuple[str, str]], meta: dict | None) -> Markup:
    bts = juntar(M('<a class="cd-bt {c}" href="#">{t}</a>', c=c, t=t) for t, c in acoes)
    m = ""
    if meta:
        m = M(
            '<div class="cd-meta"><small>{r}</small><b class="cd-num">{v} <span>{d}</span></b><div class="trilha"><i style="width:{p}%"></i></div><em>{n}</em></div>',
            r=meta["rotulo"],
            v=meta["valor"],
            d=meta["de"],
            p=max(0, min(100, int(meta["pct"]))),
            n=meta["nota"],
        )
    return M(
        '<section class="cd-faixa v2"><div><h2>{t}</h2><p>{x}</p><div class="cd-acoes">{b}</div></div>{m}</section>',
        t=titulo,
        x=texto,
        b=bts,
        m=m,
    )


def kpi(tom: str, icone: str, rotulo: str, valor, sub) -> Markup:
    return M(
        '<a class="cd-kpi {tom}" href="#"><span class="cd-ico">{i}</span><span>{r}</span><b class="cd-num">{v}</b><small>{s}</small></a>',
        tom=tom,
        i=ic(icone),
        r=rotulo,
        v=valor,
        s=sub,
    )


def bloco(bid: str, cls: str, titulo: str, sub, corpo, link: str = "", ocupado: bool = False) -> Markup:
    return M(
        '<section class="cd-bloco {cls}" id="b-{bid}" data-bloco="{bid}"{oc}><header><div><h4>{t}</h4><p>{s}</p></div>{l}</header>{c}</section>',
        cls=cls,
        bid=bid,
        oc=Markup(' aria-busy="true"') if ocupado else "",
        t=titulo,
        s=sub,
        l=M('<a href="#">{x}</a>', x=link) if link else "",
        c=corpo,
    )


# ---------------------------------------------------------------- estados
def vazio(titulo: str, texto: str, acao: tuple[str, str] | None = None, icone: str | None = None) -> Markup:
    """Estado vazio: ícone de traço (32px) acima do título, uma frase e, se houver, uma ação (padrão do _vazio do ERP)."""
    bt = M('<a class="cd-bt {c}" href="#">{t}</a>', t=acao[0], c=acao[1]) if acao else ""
    return M('<div class="cd-vazio">{i}<b>{t}</b><p>{p}</p>{a}</div>', i=ic(icone) if icone else "", t=titulo, p=texto, a=bt)


def erro(titulo: str, texto: str, bid: str) -> Markup:
    return M(
        '<div class="cd-erro" role="alert"><b>{t}</b><p>{p}</p><a class="cd-bt sec" href="?parte={b}" data-tentar="{b}">Tentar de novo</a></div>',
        t=titulo,
        p=texto,
        b=bid,
    )


def esqueleto(largura: str = "100%", altura: int = 200) -> Markup:
    return M('<div class="cd-esq" style="width:{w};height:{h}px"></div>', w=largura, h=altura)


def kpi_esqueleto() -> Markup:
    return Markup(
        '<div class="cd-kpi" aria-busy="true"><span class="cd-ico" style="background:#EDEDF0"></span>'
        '<div class="cd-esq" style="width:50%;height:12px"></div><div class="cd-esq" style="width:70%;height:22px"></div>'
        '<div class="cd-esq" style="width:40%;height:10px"></div></div>'
    )


# ---------------------------------------------------------------- conteúdo dos blocos
_FUNIL_CORES = [("#C9E3DA", "#0B6B57"), ("#86C2B2", "#063F31"), ("#3D8C78", "#fff"), ("#0B6B57", "#fff")]


def funil(etapas: Sequence[tuple[str, int, str]], conversoes: Sequence[tuple[str, str]]) -> Markup:
    topo = max((q for _, q, _ in etapas), default=1) or 1
    linhas = juntar(
        M(
            '<div class="et"><span>{n}</span><div class="barra"><i style="width:{w:.0f}%;background:{c};color:{tx}">{q}</i></div>'
            '<small><b class="cd-num">{v}</b>mensalidade prevista</small></div>',
            n=n,
            w=max(q / topo * 100, 14),
            c=_FUNIL_CORES[i % 4][0],
            tx=_FUNIL_CORES[i % 4][1],
            q=q,
            v=v,
        )
        for i, (n, q, v) in enumerate(etapas)
    )
    conv = juntar(M('<div><b class="cd-num">{p}</b>{r}</div>', p=p, r=r) for p, r in conversoes)
    return M('<div class="cd-funil">{l}</div><div class="cd-conv">{c}</div>', l=linhas, c=conv)


def agenda_lista(itens: Sequence[dict]) -> Markup:
    h = juntar(
        M(
            '<li class="{hj}"><span class="dia"><b>{d}</b><small>{m}</small></span><span><b>{t}</b><small>{s}</small></span>{tag}</li>',
            hj="hoje" if i.get("hoje") else "",
            d=i["dia"],
            m=i["mes"],
            t=i["titulo"],
            s=i["apoio"],
            tag=pil(i["tom"], i["tag"]),
        )
        for i in itens
    )
    return M('<ul class="cd-agenda">{h}</ul>', h=h)


def passos(cliente: str, sub: str, linhas: Sequence[tuple[str, str, str, str, str]]) -> tuple[Markup, int, int]:
    h = []
    for i, (t, s, quem, ini, st) in enumerate(linhas):
        n = "✓" if st == "feito" else i + 1
        fim = pil("ok", "Feito") if st == "feito" else (pil("info", "Em andamento") if st == "atual" else pil("neutro", "A fazer"))
        h.append(
            M(
                '<li class="{st}"><span class="n">{n}</span><span><b>{t}</b><small>{s}</small><small class="resp"><i>{ini}</i>{q}</small></span>{f}</li>',
                st=st,
                n=n,
                t=t,
                s=s,
                ini=ini,
                q=quem,
                f=fim,
            )
        )
    feitos = sum(1 for linha in linhas if linha[4] == "feito")
    return (
        M(
            '<div class="cd-cabeca-cli"><span><b>{c}</b><br><small>{s}</small></span><a href="#">Abrir</a></div>'
            '<div class="cd-barra-prog"><i style="width:{p:.0f}%"></i></div><ol class="cd-passos">{h}</ol>',
            c=cliente,
            s=sub,
            p=feitos / max(len(linhas), 1) * 100,
            h=juntar(h),
        ),
        feitos,
        len(linhas),
    )


def tabela(colunas: Sequence[tuple[str, str]], linhas: Sequence[Sequence], celular: Sequence) -> Markup:
    """Tabela larga (rola só no próprio bloco) e, no celular, lista de 2 linhas. ``celular`` = HTML de cada item."""
    th = juntar(M('<th class="{c}">{n}</th>', c=c, n=n) for n, c in colunas)
    tr = juntar(M("<tr>{t}</tr>", t=juntar(M('<td class="{c}">{v}</td>', c=c[1], v=v) for c, v in zip(colunas, r, strict=False))) for r in linhas)
    ce = juntar(M("<li>{c}</li>", c=c) for c in celular)
    return M(
        '<div class="cd-tab-rola"><table class="cd-tab"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div><ul class="cd-tab-cel">{ce}</ul>',
        th=th,
        tr=tr,
        ce=ce,
    )


def ambientes(itens: Sequence[dict]) -> Markup:
    """Demos e bases de clientes. Os botões só apontam para o **/login do cliente** (``login``), nunca entram na base."""
    h = juntar(
        M(
            '<li><b>{n} {hom}</b><small>{s} · {st}</small><a class="cd-bt sec" href="{href}" target="_blank" rel="noopener noreferrer">Abrir o login {ext}</a></li>',
            n=a["nome"],
            hom=pil("neutro", "Homologação") if a.get("homologacao", True) else "",
            s=a["descricao"],
            st=pil(a["tom"], a["situacao"]),
            href=a.get("login") or "#",
            ext=ic("ext"),
        )
        for a in itens
    )
    return M(
        '<div class="cd-abrir"><label class="cd-busca">{b}<span>Cliente para abrir o login…</span></label><a class="cd-bt pri" href="#">Abrir o login</a></div>'
        '<ul class="cd-amb">{h}</ul><p class="cd-nota">O botão abre só a tela de login do cliente. Entrar na base depende do acesso de suporte que o cliente libera.</p>',
        b=ic("busca"),
        h=h,
    )


# ---------------------------------------------------------------- gráficos (SVG do servidor)
def _rotulo_dia(d: date) -> str:
    return f"{d.day:02d}/{d.month:02d}"


def linha14(abertos: Sequence[int], resolvidos: Sequence[int], hoje: date, w: int, h: int, esq: int = 34) -> Markup:
    top, bot, dr = 10, 24, 8
    maximo = max([*abertos, *resolvidos, 4])
    teto = int(math.ceil(maximo / 4) * 4)
    iw, ih = w - esq - dr, h - top - bot
    n = len(abertos)

    def X(i):
        return esq + iw * i / max(n - 1, 1)

    def Y(v):
        return top + ih * (1 - v / teto)

    g = []
    for k in range(0, teto + 1, max(teto // 4, 1)):
        g.append(f'<line class="grade" x1="{esq}" x2="{w - dr}" y1="{Y(k):.1f}" y2="{Y(k):.1f}"/><text x="{esq - 8}" y="{Y(k) + 4:.1f}" text-anchor="end">{k}</text>')
    for i in range(n):
        if (n - 1 - i) % 3 == 0:
            d = hoje - timedelta(days=n - 1 - i)
            g.append(f'<text x="{X(i):.1f}" y="{h - 7}" text-anchor="{"end" if i == n - 1 else "middle"}">{_rotulo_dia(d)}</text>')
    pa = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(abertos))
    pr = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(resolvidos))
    return Markup(
        f'<svg class="cd-graf" viewBox="0 0 {w} {h}" role="img" aria-label="Chamados abertos e resolvidos por dia, {n} dias">{"".join(g)}'
        f'<polyline points="{pr}" fill="none" stroke="#8A8A8E" stroke-width="1.5" stroke-dasharray="4 4"/>'
        f'<polyline points="{pa}" fill="none" stroke="#0B6B57" stroke-width="2.2" stroke-linejoin="round"/>'
        f'<circle cx="{X(n - 1):.1f}" cy="{Y(abertos[-1]):.1f}" r="4" fill="#fff" stroke="#0B6B57" stroke-width="2"/></svg>'
    )


def chamados_por_dia(abertos: Sequence[int], resolvidos: Sequence[int], hoje: date) -> Markup:
    return M(
        '<div class="cd-legenda" style="margin-bottom:8px"><span><i></i>Abertos</span><span><i class="ant"></i>Resolvidos</span></div>'
        '<div class="so-desk">{a}</div><div class="so-cel">{b}</div>',
        a=linha14(abertos, resolvidos, hoje, 760, 210),
        b=linha14(abertos, resolvidos, hoje, 340, 170),
    )


def rosca(fatias: Sequence[tuple[str, int, str]], centro: str, rotulo: str) -> Markup:
    r = 52
    c = 2 * math.pi * r
    total = sum(f[1] for f in fatias) or 1
    off = 0.0
    s = []
    for _, q, cor in fatias:
        ln = c * q / total
        s.append(
            f'<circle r="{r}" cx="74" cy="74" fill="none" stroke="{cor}" stroke-width="20" stroke-dasharray="{ln - 1.5:.2f} {c - ln + 1.5:.2f}" '
            f'stroke-dashoffset="{-off:.2f}" transform="rotate(-90 74 74)"/>'
        )
        off += ln
    svg = Markup(
        f'<svg viewBox="0 0 148 148" role="img" aria-label="Chamados por situação">{"".join(s)}'
        f'<text x="74" y="70" text-anchor="middle" style="font:600 15px var(--cd-fonte);fill:#1D1D1F">{E(centro)}</text>'
        f'<text x="74" y="88" text-anchor="middle" style="font:400 11px var(--cd-fonte);fill:#636366">{E(rotulo)}</text></svg>'
    )
    leg = juntar(
        M(
            '<li><i style="background:{c}"></i><span>{n}</span><em>{p}%</em><b class="cd-num">{q}</b></li>',
            c=cor,
            n=n,
            p=round(q / total * 100),
            q=q,
        )
        for n, q, cor in fatias
    )
    return M('<div class="cd-rosca">{s}<ul>{l}</ul></div>', s=svg, l=leg)
