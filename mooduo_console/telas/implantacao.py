"""Implantação: lista agrupada por situação (padrão, D1), kanban por etapa e ficha. Etapas (D6): A1, Importação, Homologação, Treinamento, Produção."""

from __future__ import annotations

from markupsafe import Markup

from .. import componentes as c
from .exemplo_telas import EQUIPE
from . import ui
from .acesso_ui import caixa_acesso

ETAPAS = ["Certificado A1", "Importação", "Homologação", "Treinamento", "Produção"]


def _prog(e: int, sit: str) -> Markup:
    p = 100 if sit == "Concluída" else (e - 0.5) / 5 * 100
    return c.M('<span class="cd-prog"><i style="--p:{p:.0f}%"></i><span class="cd-num">{e}/5</span></span>', p=p, e=e)


def _resp(r: str) -> Markup:
    return c.M('<span class="resp">{a}{n}</span>', a=ui.av(r), n=EQUIPE.get(r, "")) if r else c.M('<span class="cd-muted">—</span>')


def lista(todas: list[dict]) -> Markup:
    cols = [("Cliente", "dois"), ("Etapa atual", ""), ("Progresso", ""), ("Responsável", ""), ("Início", "num opc"), ("Produção prevista", "num opc"), ("Prazo", ""), ("Situação", "")]
    andamento = [x for x in todas if x["situacao"] != "Concluída"]
    feitas = [x for x in todas if x["situacao"] == "Concluída"]
    linhas, cel, grupos, gcel = [], [], {}, {}
    grupos[0] = ("Em andamento", str(len(andamento)))
    for x in andamento:
        href = f"/implantacao/{x['id']}"
        e = x["etapa"]
        linhas.append({"href": href, "celulas": [
            c.M("<b>{n}</b><small>{r}</small>", n=x["cliente"], r=x.get("ramo", "")),
            f"{e}. {ETAPAS[e - 1]}", _prog(e, x["situacao"]), _resp(x.get("resp", "")), x.get("inicio", "—"), x.get("previsao", "—"),
            c.M('<span class="{t}">{p}</span>', t=x.get("tom", ""), p=x.get("prazo", "—")), c.pil(x.get("tom_sit", "neutro"), x["situacao"]),
        ]})
        cel.append({"href": href, "html": c.M('<b>{n}</b><span class="dir">{s}</span><small>{e}/5 · {et}</small><small class="dir {t}">{p}</small>', n=x["cliente"], s=c.pil(x.get("tom_sit", "neutro"), x["situacao"]),
                                              e=e, et=ETAPAS[e - 1], t=x.get("tom", ""), p=x.get("prazo", ""))})
    del gcel
    html = ui.lista(cols, linhas, cel, grupos)
    if feitas:  # grupo "Concluídas" recolhido, como no protótipo
        html = c.M('{h}<div class="cd-folha cd-grupo-rec"><table class="cd-lst"><tbody><tr class="grupo"><td>▸ Concluídas <small>{n} nos últimos 30 dias</small></td></tr></tbody></table></div>', h=html, n=len(feitas))
    return html


def kanban(todas: list[dict]) -> Markup:
    cols, etapas = [], []
    for i, e in enumerate(ETAPAS, 1):
        cs = [x for x in todas if x["etapa"] == i and x["situacao"] != "Concluída"]
        cards = c.juntar(
            ui.kanban_card(f"/implantacao/{x['id']}", c.M(
                '<span class="t">{n}</span><span class="s">{r}</span><span class="pe">{s}</span><span class="pe">{ic}<span class="pp">produção {p} · <span class="{t}">{z}</span></span>{a}</span>',
                n=x["cliente"], r=x.get("ramo", ""), s=c.pil(x.get("tom_sit", "neutro"), x["situacao"]), ic=c.ic("relogio"), p=x.get("previsao", "—"), t=x.get("tom", ""), z=x.get("prazo", ""),
                a=ui.av(x["resp"]) if x.get("resp") else ""), x.get("tom") == "atras")
            for x in cs
        ) if cs else c.M('<div class="cd-kb-add">Nenhum cliente nesta etapa</div>')
        cols.append(ui.kanban_coluna(f"{i}. {e}", len(cs), "", cards, on=(i == 1), mais=False))
        etapas.append((f"{i}. {e}", str(len(cs)), i == 1))
    return c.M("{e}{k}", e=ui.kanban_etapas(etapas, 3), k=ui.kanban(c.juntar(cols), None, 5))


def vazio(fonte: bool) -> Markup:
    if not fonte:
        return c.M('<div class="cd-folha">{v}</div>', v=ui.fonte_nao_ligada("A implantação"))
    return c.M('<div class="cd-folha">{v}</div>', v=ui.vz("impl", "Nenhuma implantação em andamento", "Quando uma venda é ganha, a implantação começa aqui com as 5 etapas.", ui.botao("Ver concluídas", "sec"), "neutro"))


def rodape(todas: list[dict]) -> Markup:
    atras = sum(1 for x in todas if x.get("tom") == "atras")
    return ui.rodape_lista(f"Agrupado por situação · {atras} atrasada{'s' if atras != 1 else ''}", "Etapas e prazos de exemplo (Configurações › Implantação)")


def ficha(x: dict, pode_abrir: bool, liberado: str | None) -> Markup:
    e = x["etapa"]
    titulo = ui.titulo_sheet("Implantação", x["cliente"], c.pil(x.get("tom_sit", "neutro"), x["situacao"]), f"Etapa {e} de 5 · produção prevista {x.get('previsao', '—')}")
    smart = ui.smart([("/clientes", "clientes", "Cliente", "Ficha"), ("/agenda", "agenda", "—", "Na agenda")])
    g = c.M('<div class="cd-grupos">{a}{b}</div>', a=ui.grupo("Implantação", [
        ui.campo("Cliente", c.M('<span class="lnk">{n}</span>', n=x["cliente"]), True),
        ui.campo("Plano", "—"),
        ui.campo("Endereço", "—"),
    ]), b=ui.grupo("Pessoas e prazos", [
        ui.campo("Responsável", ui.av(x["resp"]) if x.get("resp") else "—", True),
        ui.campo("Início", c.M('<span class="cd-num">{d}</span>', d=x.get("inicio", "—")), True),
        ui.campo("Produção prevista", c.M('<span class="cd-num">{d}</span>', d=x.get("previsao", "—")), True),
    ]))
    lis = [c.M('<li class="cab"><span></span><span>Etapa e checklist</span><span>Responsável</span><span class="prev">Previsão</span><span>Situação</span></li>')]
    for i, nome in enumerate(ETAPAS, 1):
        cls, st = ("feito", c.pil("ok", "Feito")) if i < e else (("atual", c.pil("info", "Em andamento")) if i == e else ("", c.pil("neutro", "A fazer")))
        lis.append(c.M('<li class="{c}"><span class="n">{n}</span><div><b>{t}</b></div><span class="resp-col">—</span><span class="prev cd-num">—</span><span class="st">{s}</span></li>',
                       c=cls, n="✓" if cls == "feito" else i, t=nome, s=st))
    etapas = c.M('<section class="cd-grupo largo" style="margin-bottom:8px"><h3>Etapas <em>{e} de 5</em></h3><div class="cd-barra-prog" style="margin:8px 0 4px"><i style="width:{p:.0f}%"></i></div><ul class="cd-check">{l}</ul></section>',
                 e=e - 1 if x["situacao"] != "Concluída" else 5, p=(e - 1) / 5 * 100 if x["situacao"] != "Concluída" else 100, l=c.juntar(lis))
    acesso = caixa_acesso(x.get("cliente_id", ""), x.get("sub", ""), liberado, pode_abrir, x["cliente"])
    sheet = c.M('<div class="cd-sheet"><div class="cd-sheet-topo">{t}{s}</div>{a}{g}{e}</div>', t=titulo, s=smart, a=acesso, g=g, e=etapas)
    botoes = c.juntar([ui.botao(f"Concluir etapa {e}", "pri"), ui.botao("Agendar treinamento", "sec", "/agenda", nav=True), ui.botao("Aguardar cliente", "sec cheio")])
    return ui.ficha(ui.fluxo(botoes, ui.status(ETAPAS, ETAPAS[e - 1])), sheet, ui.hist([]))
