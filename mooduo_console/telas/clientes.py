"""Clientes: lista (padrão) e ficha."""

from __future__ import annotations

from markupsafe import Markup

from .. import componentes as c
from . import ui
from .acesso_ui import caixa_acesso

TOM_SAUDE = {"Saudável": "ok", "Atenção": "aviso", "Crítico": "perigo", "Sem sincronização": "neutro"}
TOM_SIT = {"Ativo": "ok", "Em implantação": "info", "Suspenso": "aviso", "Cancelado": "neutro"}


def _resp(ini: str) -> Markup:
    return c.M('<span class="resp">{a}</span>', a=ui.av(ini)) if ini else c.M('<span class="cd-muted">—</span>')


def _endereco(sub: str) -> Markup:
    return c.M('<a href="#">{s}</a><span class="cd-muted">.mooduo.com.br</span>', s=sub) if sub else c.M('<span class="cd-muted">—</span>')


def _mensal(v) -> str:
    return c.brl(v) if isinstance(v, int | float) else "—"


def _ou(v, padrao="—"):
    return v if v not in (None, "") else padrao


def lista(clientes: list[dict], valores: bool) -> tuple[Markup, Markup]:
    cols = [("Cliente", "dois"), ("Endereço", "opc")] + ([("Plano", ""), ("Mensalidade", "dir")] if valores else []) + [
        ("Saúde", ""), ("Última sinc.", "opc"), ("Resp.", ""), ("Situação", ""),
    ]
    linhas, cel = [], []
    for x in clientes:
        cl = c.M('<b>{n}</b><small>{r}</small>', n=x["nome"], r=" · ".join(p for p in (x.get("ramo"), x.get("cidade")) if p) or _ou(x.get("cnpj"), ""))
        saude = c.pil(TOM_SAUDE.get(x.get("saude"), "neutro"), x.get("saude") or "Sem sincronização")
        sit = c.pil(TOM_SIT.get(x.get("situacao"), "neutro"), x["situacao"]) if x.get("situacao") else c.M('<span class="cd-muted">—</span>')
        linha = [cl, _endereco(x.get("sub", ""))]
        if valores:
            linha += [_ou(x.get("plano")), c.M('<span class="cd-num">{m}</span>', m=_mensal(x.get("mensal")))]
        linha += [saude, c.M('<span class="num{m}">{s}</span>', m=" cd-muted" if x.get("sinc") == "nunca" else "", s=_ou(x.get("sinc"))), _resp(x.get("sup", "")), sit]
        href = f"/clientes/{x['id']}"
        linhas.append({"celulas": linha, "href": href})
        apoio = " · ".join(p for p in (x.get("ramo"), x.get("plano") if valores else "", _mensal(x.get("mensal")) if valores and x.get("mensal") is not None else "") if p)
        cel.append({"html": c.M('<b>{n}</b><span class="dir">{s}</span><small>{a}</small><small class="dir">{y}</small>', n=x["nome"], s=saude, a=apoio, y=_ou(x.get("sinc"), "")), "href": href})
    corpo = ui.lista(cols, linhas, cel)
    total = sum(x["mensal"] for x in clientes if isinstance(x.get("mensal"), int | float) and x.get("situacao") != "Suspenso")
    rod = ui.rodape_lista(f"{len(clientes)} clientes", c.M('Mensalidade somada: <b class="cd-num">{m}</b>', m=c.brl(total)) if valores and total else "")
    return corpo, rod


def vazio() -> Markup:
    return c.M(
        '<div class="cd-folha">{v}</div>',
        v=ui.vz("clientes", "Nenhum cliente ainda", "Os clientes aparecem aqui quando uma negociação é marcada como ganha em Vendas, ou quando você cadastra um.",
                c.juntar([ui.botao("Novo cliente", "pri"), ui.botao("Ir para Vendas", "sec", "/vendas", nav=True)])),
    )


def ficha(x: dict, valores: bool, pode_abrir: bool, liberado: str | None) -> Markup:
    saude = x.get("saude") or "Sem sincronização"
    smart = ui.smart([("/suporte", "chamado", "—", "Chamados"), ("/implantacao", "impl", "—", "Implantação"), ("#aba-acessos", "cadeado", "—", "Acessos à base")])
    titulo = ui.titulo_sheet("Cliente", x["nome"], c.juntar([c.pil(TOM_SIT.get(x.get("situacao"), "neutro"), x["situacao"]) if x.get("situacao") else "", c.pil(TOM_SAUDE.get(saude), f"Saúde: {saude}")]), x.get("ramo", ""))
    saude_faixa = c.M(
        '<div class="cd-saude" aria-label="Saúde da base">'
        '<div><small>Versão</small><b>{v}</b></div><div><small>Última sincronização</small><b>{s}</b></div>'
        '<div><small>Certificado A1</small><b>{a}</b></div><div><small>NF-e/NFC-e rejeitadas (7 dias)</small><b>{r}</b></div></div>',
        v=_ou(x.get("versao")), s=_ou(x.get("sinc"), "nunca"), a=_ou(x.get("a1")), r=_ou(x.get("rej")),
    )
    acesso = caixa_acesso(x["id"], x.get("sub", ""), liberado, pode_abrir, x["nome"])
    grupos = [ui.grupo("Empresa", [
        ui.campo("Razão social", _ou(x.get("razao"), x["nome"]), True),
        ui.campo("Nome fantasia", x["nome"], True),
        ui.campo("CNPJ", c.M('<span class="cd-num">{d}</span>', d=_ou(x.get("cnpj"))), True),
        ui.campo("Ramo", _ou(x.get("ramo")), True),
        ui.campo("Cidade", _ou(x.get("cidade"))),
    ])]
    if valores:
        grupos.append(ui.grupo("Contrato", [
            ui.campo("Plano", _ou(x.get("plano")), True),
            ui.campo("Mensalidade", c.M('<span class="cd-num">{m}</span>', m=_mensal(x.get("mensal")))),
            ui.campo("Vencimento", "—"),
            ui.campo("Cliente desde", "—"),
            ui.campo("Situação", c.pil(TOM_SIT.get(x.get("situacao"), "neutro"), x["situacao"]) if x.get("situacao") else "—", True),
        ]))
    grupos.append(ui.grupo("Endereço Mooduo", [
        ui.campo("Endereço", c.M('<span><span class="lnk">{s}</span><span class="suf">.mooduo.com.br</span></span>', s=x["sub"]) if x.get("sub") else "—", True,
                 "Ligação cliente ↔ endereço ainda não existe (fonte não ligada)."),
        ui.campo("Servidor", "—", ro=True),
        ui.campo("Lojas e caixas", "—"),
    ]))
    grupos.append(ui.grupo("Responsáveis", [
        ui.campo("Vendedor", c.M("{a} {n}", a=ui.av(x["vend"]), n="") if x.get("vend") else "—"),
        ui.campo("Implantação", "—"),
        ui.campo("Suporte", c.M("{a}", a=ui.av(x["sup"])) if x.get("sup") else "—", True),
    ]))
    abas = ui.abas([("Contatos", None), ("Chamados", None), ("Implantação", None), ("Acessos à base", None)])
    sem_abas = c.M('<div class="cd-vz neutro" style="min-height:120px;padding:20px"><b>Ainda sem dados</b><p>Contatos, chamados do cliente e acessos à base aparecem quando a fonte for ligada.</p></div>')
    sheet = c.M('<div class="cd-sheet"><div class="cd-sheet-topo">{t}{s}</div>{sf}{a}<div class="cd-grupos">{g}</div>{ab}{sa}</div>',
                t=titulo, s=smart, sf=saude_faixa, a=acesso, g=c.juntar(grupos), ab=abas, sa=sem_abas)
    botoes = c.juntar([ui.botao("Novo chamado", "pri", "/suporte", nav=True), ui.botao("Agendar visita", "sec", "/agenda", nav=True)])
    fl = ui.fluxo(botoes, ui.status(["Em implantação", "Ativo", "Suspenso", "Cancelado"], x["situacao"]) if x.get("situacao") in ("Em implantação", "Ativo", "Suspenso", "Cancelado") else "")
    return ui.ficha(fl, sheet, ui.hist([]))
