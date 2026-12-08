"""Vendas: kanban do funil (padrão, D1), lista e ficha da negociação. Fonte: mooduo_crm (ainda não existe → "Ainda sem dados")."""

from __future__ import annotations

from markupsafe import Markup

from .. import componentes as c
from . import ui


def _card(x: dict, valores: bool) -> Markup:
    tags = c.juntar(c.pil("neutro", t) for t in x.get("tags", []))
    q = c.M('<span class="{t}">{q}</span>', t=x["tom"], q=x["quando"]) if x.get("tom") in ("atras", "av") else x.get("quando", "")
    valor = c.M('<span class="pe"><span class="v">{v}/mês</span></span>', v=c.brl(x["mensal"])) if valores and x.get("mensal") is not None else ""
    corpo = c.M(
        '<span class="t">{n}</span><span class="s">{s}</span>{tg}{v}<span class="pe">{r}<span class="pp">{p} · {q}</span>{a}</span>',
        n=x["empresa"], s=x.get("ramo", ""), tg=c.M('<span class="tags">{t}</span>', t=tags) if tags else "", v=valor,
        r=c.ic("relogio"), p=x.get("passo", ""), q=q, a=ui.av(x["resp"]) if x.get("resp") else "",
    )
    return ui.kanban_card(f"/vendas/{x['id']}", corpo)


def kanban(funil: list[dict], valores: bool, cel_on: str = "Demo") -> Markup:
    cols, etapas = [], []
    total = 0
    for col in funil:
        cs = col["cartoes"]
        total += len(cs)
        soma = sum(x.get("mensal") or 0 for x in cs)
        sub = (f"{c.brl(soma)}/mês previsto" if col["etapa"] != "Fechado" else f"{c.brl(soma)}/mês · no mês") if valores and cs else ("—" if not cs else f"{len(cs)} negociações")
        cols.append(ui.kanban_coluna(col["etapa"], len(cs), sub, c.juntar(_card(x, valores) for x in cs), col.get("prog") if cs else None, col["etapa"] == cel_on))
        etapas.append((col["etapa"], f"{len(cs)}", col["etapa"] == cel_on))
    etapas.append(("Perdido", "", False))
    on = next((col for col in funil if col["etapa"] == cel_on), None)
    resumo = ""
    if on:
        soma = sum(x.get("mensal") or 0 for x in on["cartoes"])
        resumo = c.M('<div class="cd-kb-resumo"><span>{n} negociações{v}</span><span>Toque numa etapa para trocar</span></div>', n=len(on["cartoes"]),
                     v=f" · {c.brl(soma)}/mês" if valores else "")
    return c.M('{e}{r}{k}', e=ui.kanban_etapas(etapas, len(etapas)), r=resumo, k=ui.kanban(c.juntar(cols), ("Perdido", "—"), len(funil)))


def lista(funil: list[dict], valores: bool) -> Markup:
    cols = [("Empresa", "dois"), ("Etapa", ""), ("Próximo passo", ""), ("Quando", "")] + ([("Mensalidade", "dir")] if valores else []) + [("Resp.", "")]
    linhas, cel = [], []
    for col in funil:
        for x in col["cartoes"]:
            linha = [c.M("<b>{n}</b><small>{r}</small>", n=x["empresa"], r=x.get("ramo", "")), c.pil("info", col["etapa"]), x.get("passo", ""), x.get("quando", "")]
            if valores:
                linha.append(c.brl(x["mensal"]) if x.get("mensal") is not None else "—")
            linha.append(ui.av(x["resp"]) if x.get("resp") else "—")
            href = f"/vendas/{x['id']}"
            linhas.append({"celulas": linha, "href": href})
            cel.append({"html": c.M('<b>{n}</b><span class="dir">{e}</span><small>{p} · {q}</small>', n=x["empresa"], e=c.pil("info", col["etapa"]), p=x.get("passo", ""), q=x.get("quando", "")), "href": href})
    return ui.lista(cols, linhas, cel)


def vazio_funil() -> Markup:
    return c.M('<div class="cd-folha">{v}</div>', v=ui.vz("vendas", "O funil está vazio", "Cadastre o primeiro lead para acompanhar a negociação da apresentação até o fechamento.", ui.botao("Novo lead", "pri")))


def vazio_fonte() -> Markup:
    return c.M('<div class="cd-folha">{v}</div>', v=ui.fonte_nao_ligada("O funil de vendas (mooduo_crm)"))


def ficha(x: dict, valores: bool) -> Markup:
    etapa = x.get("etapa", "Lead")
    titulo = ui.titulo_sheet("Negociação", x["empresa"], c.pil("info", etapa), x.get("ramo", ""))
    smart = ui.smart([("/agenda", "agenda", "—", "Demo marcada"), ("#", "doc", "—", "Propostas")])
    grupos = [ui.grupo("Contato", [ui.campo("Empresa", x["empresa"], True), ui.campo("Contato", "—", True), ui.campo("Telefone", "—"), ui.campo("E-mail", "—"),
                                   ui.campo("Origem", ", ".join(x.get("tags", [])) or "—")])]
    op = [ui.campo("Ramo", x.get("ramo", "—"), True), ui.campo("Tamanho", "—")]
    if valores:
        op += [ui.campo("Plano proposto", "—"), ui.campo("Mensalidade prevista", c.M('<span class="cd-num">{m}</span>', m=c.brl(x["mensal"]) if x.get("mensal") is not None else "—")),
               ui.campo("Implantação (única vez)", "—")]
    grupos.append(ui.grupo("Oportunidade", op))
    grupos.append(ui.grupo("Próximo passo", [
        ui.campo("Responsável", ui.av(x["resp"]) if x.get("resp") else "—", True),
        ui.campo("Próximo passo", x.get("passo", "—"), True),
        ui.campo("Quando", x.get("quando", "—"), True),
        ui.campo("Fechamento previsto", "—"),
    ]))
    dica = c.M('<p class="dica" style="grid-column:1/-1">Toda negociação aberta tem um próximo passo com data. Sem isso ela aparece como atrasada.</p>')
    abas = ui.abas([("Notas", None), ("Demos e visitas", None), ("Proposta", None), ("Motivo da perda", None)])
    sheet = c.M('<div class="cd-sheet"><div class="cd-sheet-topo">{t}{s}</div><div class="cd-grupos">{g}{d}</div>{a}</div>', t=titulo, s=smart, g=c.juntar(grupos), d=dica, a=abas)
    botoes = c.juntar([ui.botao("Marcar como ganha", "pri"), ui.botao("Marcar como perdida", "sec"), ui.botao("Agendar demo", "sec cheio", "/agenda", nav=True)])
    etapas = ["Lead", "Demo", "Proposta", "Fechado"]
    return ui.ficha(ui.fluxo(botoes, ui.status(etapas, etapa) if etapa in etapas else ""), sheet, ui.hist([]))
