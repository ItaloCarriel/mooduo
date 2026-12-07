"""Monta cada tela da lateral: painel de controle + conteúdo, dentro de ``<main id="cd-conteudo">``. Cada área tem seu ``try``."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from markupsafe import Markup

from .. import componentes as c
from ..dados import Contexto
from ..equipe import Membro
from . import agenda, clientes, configuracoes, demos, implantacao, suporte, ui, vendas
from .areas import AREAS, abre_base_de_cliente, pode, ve_valores
from .fonte import da_fonte

log = logging.getLogger("mooduo.console")


@dataclass
class Tela:
    area: str  # chave da área
    titulo: str
    conteudo: Markup  # tudo que vai dentro do <main>
    exemplo: bool = False


def _main(cp: Markup, corpo: Markup, exemplo: bool) -> Markup:
    return c.M('{cp}<main class="cd-area" id="cd-conteudo" data-area="1">{b}{r}</main>', cp=cp, b=corpo, r=ui.RODAPE_EXEMPLO if exemplo else "")


def _erro(area: str, href: str) -> Markup:
    log.exception("console: área %s falhou", area)
    return c.M('<div class="cd-folha">{e}</div>', e=ui.erro_area(f"Não foi possível ler {AREAS[area].titulo}", href))


def _vistas(area: str, opcoes: list[str], atual: str) -> list[tuple[str, str]]:
    return [(v, f"/{area}?vista={v}") for v in opcoes]


# ---------------------------------------------------------------- listas
def tela_clientes(fonte, m: Membro, ctx: Contexto, vista: str, exemplo: bool) -> Tela:
    f = da_fonte(fonte)
    cp = ui.cp_lista("Clientes", novo="Novo", q="Buscar por nome, CNPJ ou endereço…", facetas=[("filtro", "Situação: ", "Ativo ou Em implantação")] if exemplo else [], pager="1–12 / 48" if exemplo else "", vistas=_vistas("clientes", ["lista", "kanban"], "lista"), atual=vista if vista in ("lista", "kanban") else "lista")
    try:
        dados = f.clientes(ctx)
        if dados is None:
            corpo = c.M('<div class="cd-folha">{v}</div>', v=ui.fonte_nao_ligada("A lista de clientes"))
        elif not dados:
            corpo = clientes.vazio()
        else:
            lst, rod = clientes.lista(dados, ve_valores(m))
            corpo = c.M("{l}{r}", l=lst, r=rod)
    except Exception:
        corpo = _erro("clientes", "/clientes")
    return Tela("clientes", "Clientes", _main(cp, corpo, exemplo), exemplo)


def tela_vendas(fonte, m: Membro, ctx: Contexto, vista: str, exemplo: bool) -> Tela:
    f = da_fonte(fonte)
    vista = vista if vista in ("kanban", "lista") else "kanban"  # D1: kanban
    cp = ui.cp_lista("Vendas", novo="Novo lead", q="Buscar empresa, contato ou cidade…", facetas=[("pessoa", "", "Meus e da equipe")] if exemplo else [], pager="12" if exemplo else "", vistas=_vistas("vendas", ["kanban", "lista"], vista), atual=vista)
    try:
        dados = f.funil(ctx)
        if dados is None:
            corpo = vendas.vazio_fonte()
        elif not any(col["cartoes"] for col in dados):
            corpo = vendas.vazio_funil()
        else:
            corpo = vendas.kanban(dados, ve_valores(m)) if vista == "kanban" else vendas.lista(dados, ve_valores(m))
    except Exception:
        corpo = _erro("vendas", "/vendas")
    return Tela("vendas", "Vendas", _main(cp, corpo, exemplo), exemplo)


def tela_implantacao(fonte, m: Membro, ctx: Contexto, vista: str, exemplo: bool) -> Tela:
    f = da_fonte(fonte)
    vista = vista if vista in ("lista", "kanban") else "lista"  # D1: lista
    cp = ui.cp_lista("Implantação", novo="Nova implantação", q="Buscar cliente ou responsável…", facetas=[("filtro", "Agrupar: ", "Situação")] if exemplo else [], pager="1–7 / 7" if exemplo else [], vistas=_vistas("implantacao", ["lista", "kanban"], vista), atual=vista)
    try:
        dados = f.implantacoes(ctx)
        if dados is None:
            corpo = implantacao.vazio(False)
        elif not dados:
            corpo = implantacao.vazio(True)
        else:
            corpo = implantacao.lista(dados) if vista == "lista" else implantacao.kanban(dados)
            corpo = c.M("{a}{r}", a=corpo, r=implantacao.rodape(dados)) if vista == "lista" else corpo
    except Exception:
        corpo = _erro("implantacao", "/implantacao")
    return Tela("implantacao", "Implantação", _main(cp, corpo, exemplo), exemplo)


def tela_suporte(fonte, m: Membro, ctx: Contexto, vista: str, exemplo: bool) -> Tela:
    f = da_fonte(fonte)
    vista = vista if vista in ("lista", "kanban") else "lista"  # D1: fila por SLA (lista), kanban ao lado (troca de vista)
    cp = ui.cp_lista("Suporte", novo="Novo chamado", q="Buscar nº, cliente ou assunto…", facetas=[("filtro", "", "Abertos")] if exemplo else [], pager="1–7 / 7" if exemplo else "", vistas=_vistas("suporte", ["lista", "kanban"], vista), atual=vista)
    try:
        dados = f.chamados(ctx)
        if dados is None:
            corpo = suporte.vazio(False)
        else:
            if "tecnico" in m.papeis and not (m.admin or "suporte" in m.papeis):
                dados = [x for x in dados if x.get("campo")]
            if not dados:
                corpo = suporte.vazio(True)
            else:
                corpo = suporte.lista(dados) if vista == "lista" else suporte.kanban(dados)
                corpo = c.M("{a}{r}", a=corpo, r=suporte.rodape(dados)) if vista == "lista" else corpo
    except Exception:
        corpo = _erro("suporte", "/suporte")
    return Tela("suporte", "Suporte", _main(cp, corpo, exemplo), exemplo)


def tela_agenda(fonte, m: Membro, ctx: Contexto, vista: str, exemplo: bool, agora) -> Tela:
    f = da_fonte(fonte)
    hoje = agora.date()
    segunda = hoje - timedelta(days=hoje.weekday())
    cp = agenda.controle(segunda)
    try:
        dados = f.agenda(ctx)
        if dados is None:
            corpo = agenda.vazio(False)
        elif not dados:
            corpo = agenda.vazio(True)
        else:
            corpo = agenda.semana(dados, segunda, hoje, agora.hour + agora.minute / 60)
    except Exception:
        corpo = _erro("agenda", "/agenda")
    return Tela("agenda", "Agenda", _main(cp, corpo, exemplo), exemplo)


def tela_demos(fonte, m: Membro, ctx: Contexto, vista: str, exemplo: bool) -> Tela:
    f = da_fonte(fonte)
    cp = ui.cp_lista("Demos", novo=None, q="Buscar ambiente…", agrupar=False, pager="1–3 / 3" if exemplo else "")
    try:
        dados = f.demos(ctx)
        if dados is None:
            corpo = demos.vazio(False)
        elif not dados:
            corpo = demos.vazio(True)
        else:
            corpo = demos.cartoes(dados)
    except Exception:
        corpo = _erro("demos", "/demos")
    return Tela("demos", "Demos", _main(cp, corpo, exemplo), exemplo)


def tela_configuracoes(equipe: list[Membro], exemplo: bool) -> Tela:
    return Tela("configuracoes", "Configurações", _main(configuracoes.controle(), configuracoes.pagina(equipe), exemplo), exemplo)


# ---------------------------------------------------------------- fichas
def _ficha(area: str, pai: str, href_pai: str, nome: str, corpo: Markup, exemplo: bool) -> Tela:
    return Tela(area, pai, _main(ui.cp_ficha(pai, href_pai, nome), corpo, exemplo), exemplo)


def ficha_cliente(fonte, m, ctx, cid: str, exemplo: bool) -> Tela | None:
    f = da_fonte(fonte)
    x = f.cliente(cid, ctx)
    if x is None:
        return None
    return _ficha("clientes", "Clientes", "/clientes", x["nome"], clientes.ficha(x, ve_valores(m), abre_base_de_cliente(m), f.acesso_liberado(cid, ctx)), exemplo)


def ficha_chamado(fonte, m, ctx, cid: str, exemplo: bool) -> Tela | None:
    f = da_fonte(fonte)
    x = f.chamado(cid, ctx)
    if x is None:
        return None
    return _ficha("suporte", "Suporte", "/suporte", f"#{x.get('num', x['id'])}", suporte.ficha(x, abre_base_de_cliente(m), f.acesso_liberado(x.get("cliente_id", ""), ctx)), exemplo)


def ficha_implantacao(fonte, m, ctx, iid: str, exemplo: bool) -> Tela | None:
    f = da_fonte(fonte)
    x = f.implantacao(iid, ctx) if hasattr(f, "implantacao") else None
    if x is None:
        return None
    return _ficha("implantacao", "Implantação", "/implantacao", x["cliente"], implantacao.ficha(x, abre_base_de_cliente(m), f.acesso_liberado(x.get("cliente_id", ""), ctx)), exemplo)


def ficha_negociacao(fonte, m, ctx, nid: str, exemplo: bool) -> Tela | None:
    f = da_fonte(fonte)
    x = f.negociacao(nid, ctx) if hasattr(f, "negociacao") else None
    if x is None:
        return None
    return _ficha("vendas", "Vendas", "/vendas", x["empresa"], vendas.ficha(x, ve_valores(m)), exemplo)


def ficha_demo(fonte, m, ctx, did: str, exemplo: bool) -> Tela | None:
    f = da_fonte(fonte)
    x = f.demo(did, ctx) if hasattr(f, "demo") else None
    if x is None:
        return None
    return _ficha("demos", "Demos", "/demos", x["nome"], demos.ficha(x), exemplo)


__all__ = ["Tela", "pode", "tela_agenda", "tela_clientes", "tela_configuracoes", "tela_demos", "tela_implantacao", "tela_suporte", "tela_vendas"]
