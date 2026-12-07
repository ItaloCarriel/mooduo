"""Suporte: fila por SLA (lista padrão, D1; kanban por situação na troca de vista) e ficha do chamado."""

from __future__ import annotations

from markupsafe import Markup

from .. import componentes as c
from .exemplo_telas import EQUIPE
from . import ui
from .acesso_ui import caixa_acesso

SITS = [("Novo", "neutro"), ("Em atendimento", "info"), ("Aguardando cliente", "aviso"), ("Resolvido", "ok")]


def _resp(r: str) -> Markup:
    return c.M('<span class="resp">{a}{n}</span>', a=ui.av(r), n=EQUIPE.get(r, "")) if r else c.M('<span class="cd-muted">—</span>')


def lista(fila: list[dict], campo_apenas: bool = False) -> Markup:
    cols = [("Nº", "num"), ("Cliente", ""), ("Assunto", ""), ("Prioridade", ""), ("Prazo (SLA)", ""), ("Resp.", ""), ("Canal", "opc"), ("Aberto", "num opc"), ("Situação", "")]
    linhas, cel = [], []
    for x in fila:
        href = f"/suporte/{x['id']}"
        prio = c.pil(x.get("tom_prio") or "neutro", x["prio"]) if x.get("prio") else c.M('<span class="cd-muted">—</span>')
        sla = c.M('<span class="{t}">{s}</span>', t=x.get("tom_sla", ""), s=x.get("sla", "—"))
        linhas.append({"href": href, "celulas": [
            c.M('<span class="cd-muted">#{n}</span>', n=x.get("num", x["id"])), c.M('<b style="font-weight:600">{c}</b>', c=x["cliente"]),
            c.M('<span style="white-space:normal;max-width:300px;line-height:1.3">{a}</span>', a=x.get("assunto", "")), prio, sla, _resp(x.get("resp", "")),
            x.get("canal") or "—", x.get("aberto") or "—", c.pil(x.get("tom_sit", "neutro"), x.get("situacao", "—")),
        ]})
        cel.append({"href": href, "html": c.M('<b>{c}</b><span class="dir">{p}</span><small>#{n} · {a}</small><small class="dir {t}">{s}</small>', c=x["cliente"], p=prio,
                                              n=x.get("num", x["id"]), a=x.get("assunto", ""), t=x.get("tom_sla", ""), s=x.get("sla", ""))})
    return ui.lista(cols, linhas, cel)


def kanban(fila: list[dict]) -> Markup:
    cols, etapas = [], []
    for s, _ in SITS:
        cs = [x for x in fila if x.get("situacao") == s]
        cards = c.juntar(
            ui.kanban_card(f"/suporte/{x['id']}", c.M(
                '<span class="s">#{n}{cn}</span><span class="t">{c}</span><span class="s" style="color:var(--cd-texto)">{a}</span><span class="pe">{p}</span>'
                '<span class="pe">{r}<span class="pp {ts}">{sl}</span>{av}</span>',
                n=x.get("num", x["id"]), cn=f" · {x['canal']}" if x.get("canal") else "", c=x["cliente"], a=x.get("assunto", ""),
                p=c.pil(x.get("tom_prio") or "neutro", x["prio"]) if x.get("prio") else "", r=c.ic("relogio"), ts=x.get("tom_sla", ""), sl=x.get("sla", "—"), av=ui.av(x["resp"]) if x.get("resp") else ""),
                x.get("tom_prio") == "urgente")
            for x in cs
        )
        at = sum(1 for x in cs if x.get("tom_sla") == "atras")
        sub = c.M('{n} chamados{a}', n=len(cs), a=c.M(' · <span style="color:var(--cd-perigo);font-weight:600">{a} atrasados</span>', a=at) if at else "")
        cols.append(ui.kanban_coluna(s, len(cs), sub, cards, on=(s == "Em atendimento")))
        etapas.append((s, str(len(cs)), s == "Em atendimento"))
    return c.M("{e}{k}", e=ui.kanban_etapas(etapas, 2), k=ui.kanban(c.juntar(cols), None, 4))


def rodape(fila: list[dict]) -> Markup:
    atras = sum(1 for x in fila if x.get("tom_sla") == "atras")
    return ui.rodape_lista(f"{len(fila)} abertos · {atras} atrasados · ordenado pelo prazo", c.M("SLA cumprido em 7 dias: <b>94%</b> (meta de exemplo 95%)") if fila and fila[0].get("canal") else "")


def vazio(fonte_ligada: bool) -> Markup:
    if not fonte_ligada:
        return c.M('<div class="cd-folha">{v}</div>', v=ui.fonte_nao_ligada("A fila de suporte"))
    return c.M('<div class="cd-folha">{v}</div>', v=ui.vz("check", "Fila zerada", "Nenhum chamado aberto agora.", ui.botao("Ver resolvidos hoje", "sec"), "bom"))


def ficha(x: dict, pode_abrir: bool, liberado: str | None) -> Markup:
    titulo = ui.titulo_sheet(
        f"Chamado #{x.get('num', x['id'])}", x.get("assunto", ""),
        c.juntar([c.pil(x.get("tom_prio") or "neutro", x["prio"]) if x.get("prio") else "", c.pil("perigo", f"Prazo {x['sla']}") if x.get("tom_sla") == "atras" else ""]),
        " · ".join(p for p in (x.get("canal"), f"aberto {x['aberto']}" if x.get("aberto") else "") if p),
    )
    smart = ui.smart([("/clientes", "clientes", "Cliente", "Ficha"), ("/suporte", "chamado", "—", "Chamados dele")])
    acesso = caixa_acesso(x.get("cliente_id", ""), x.get("sub", ""), liberado, pode_abrir, x["cliente"], destaque=True)
    g = c.M('<div class="cd-grupos">{a}{b}</div>', a=ui.grupo("Chamado", [
        ui.campo("Cliente", c.M('<span class="lnk">{c}</span>', n="", c=x["cliente"]), True),
        ui.campo("Contato", "—"),
        ui.campo("Assunto", x.get("assunto", "—"), True),
        ui.campo("Categoria", "—", dica="Ajuda a ver onde os chamados se repetem."),
    ]), b=ui.grupo("Atendimento", [
        ui.campo("Prioridade", c.pil(x.get("tom_prio") or "neutro", x["prio"]) if x.get("prio") else "—", True, "Urgente: cliente parado ou vendendo sem nota."),
        ui.campo("Responsável", ui.av(x["resp"]) if x.get("resp") else "—"),
        ui.campo("1ª resposta", "—", ro=True, dica="O SLA ainda não foi definido (Configurações)."),
        ui.campo("Solução até", "—", ro=True),
    ]))
    # D5: a conversa só é registrada, sem envio por WhatsApp ou e-mail
    conversa = c.M(
        '<section class="cd-grupo largo"><h3>Conversa <em>só registro</em></h3>'
        '<div class="cd-vz neutro" style="min-height:120px;padding:20px"><b>Nenhuma conversa registrada</b>'
        '<p>A conversa feita fora (WhatsApp, telefone, e-mail) pode ser registrada aqui como nota. O console não envia mensagens ao cliente.</p></div>'
        '<div class="cd-compor"><div class="tabs" role="tablist"><a href="#" role="tab" aria-selected="true">Nota interna</a></div>'
        '<div class="txt">Registre a conversa ou uma nota…</div><div class="pe"><span>Fica só no histórico do chamado; nada é enviado ao cliente.</span>'
        '<a class="cd-bt pri peq" href="#" aria-disabled="true">Registrar</a></div></div></section>'
    )
    sheet = c.M('<div class="cd-sheet"><div class="cd-sheet-topo">{t}{s}</div>{a}{g}{cv}</div>', t=titulo, s=smart, a=acesso, g=g, cv=conversa)
    botoes = c.juntar([ui.botao("Resolver", "pri"), ui.botao("Aguardar cliente", "sec"), ui.botao("Transferir", "sec cheio")])
    sits = ["Novo", "Em atendimento", "Aguardando cliente", "Resolvido"]
    return ui.ficha(ui.fluxo(botoes, ui.status(sits, x["situacao"]) if x.get("situacao") in sits else ""), sheet, ui.hist([]))
