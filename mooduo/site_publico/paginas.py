"""Monta as páginas do site público como HTML estático (o snapshot que o servidor do site serve).

Função pura: recebe os dados já lidos do banco (``DadosSite``) e devolve ``{nome_do_arquivo: conteudo}``. Nada aqui
fala com o banco nem com a rede. Texto vindo do cadastro é sempre escapado; o texto legal tem formatação restrita
(``## `` abre título, linhas em branco separam parágrafos), sem HTML livre.

Bloco sem dado some (nunca "A DEFINIR" em página publicada): a publicação já bloqueia o que falta (servico.py).
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import date

from mooduo.addons.mooduo_core import documentos as DOC

ESTATICOS = {"site.css": "estatico/site.css"}
PAGINAS = {
    "home.html": "/",
    "planos.html": "/planos",
    "contato.html": "/contato",
    "privacidade.html": "/privacidade",
    "termos.html": "/termos",
}


@dataclass
class DadosSite:
    """Os dados do site, já lidos: empresa (core.company), dados públicos, ramos, planos e documentos vigentes."""
    empresa: dict
    dados: dict
    ramos: list[dict] = field(default_factory=list)          # rotulo, ja_vem, (visível)
    planos: list[dict] = field(default_factory=list)         # nome, resumo, preco_mensal_txt, preco_anual_txt
    documentos: dict = field(default_factory=dict)            # tipo -> {"numero", "texto", "vigente_de"}


def _e(valor) -> str:
    return html.escape(str(valor or ""), quote=True)


def _cnpj_formatado(cnpj: str) -> str:
    d = DOC.so_digitos(cnpj)
    if len(d) != 14:
        return _e(cnpj)
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


def _whatsapp_link(numero: str) -> str:
    d = DOC.so_digitos(numero)
    if not d:
        return ""
    if not d.startswith("55") and len(d) in (10, 11):
        d = "55" + d
    return f"https://wa.me/{d}"


def _texto_legal(texto: str) -> str:
    """Formatação restrita: '## ' vira título, linhas em branco separam parágrafos, o resto é texto escapado."""
    blocos = []
    for bloco in re.split(r"\n\s*\n", (texto or "").strip()):
        linhas = [ln.strip() for ln in bloco.splitlines() if ln.strip()]
        if not linhas:
            continue
        if len(linhas) == 1 and linhas[0].startswith("## "):
            blocos.append(f"<h2>{_e(linhas[0][3:])}</h2>")
        else:
            blocos.append("<p>" + "<br>".join(_e(ln) for ln in linhas) + "</p>")
    return "\n".join(blocos)


def _cabecalho(dados: DadosSite, pagina: str) -> str:
    nome = dados.empresa.get("nome_fantasia") or dados.empresa.get("razao_social") or ""
    links = [("/#solucoes", "Soluções"), ("/planos", "Planos"), ("/contato", "Contato")]
    atual = ' aria-current="page"'
    nav = "".join('<a href="{}"{}>{}</a>'.format(href, atual if href == pagina else "", _e(rotulo))
                  for href, rotulo in links)
    entrar = (f'<a class="botao-ghost" href="{_e(dados.dados.get("link_entrar"))}">Entrar</a>'
              if dados.dados.get("link_entrar") else "")
    return (f'<header class="topo"><a class="marca" href="/">{_e(nome)}</a>'
            f'<nav aria-label="Principal">{nav}</nav>{entrar}</header>')


def _rodape(dados: DadosSite) -> str:
    emp, d = dados.empresa, dados.dados
    contato = []
    if d.get("whatsapp"):
        contato.append(f'<a href="{_e(_whatsapp_link(d["whatsapp"]))}">WhatsApp {_e(d["whatsapp"])}</a>')
    if d.get("email_publico"):
        contato.append(f'<a href="mailto:{_e(d["email_publico"])}">{_e(d["email_publico"])}</a>')
    cidade = f'{_e(emp.get("municipio"))}/{_e(emp.get("uf"))}' if emp.get("municipio") else ""
    if cidade:
        contato.append(cidade)
    enc = ""
    if d.get("encarregado_nome") and d.get("encarregado_email"):
        enc = (f'<p>Encarregado de dados: {_e(d["encarregado_nome"])} · '
               f'<a href="mailto:{_e(d["encarregado_email"])}">{_e(d["encarregado_email"])}</a></p>')
    links = [("/planos", "Planos")]
    if dados.documentos.get("termos"):
        links.append(("/termos", "Termos de uso"))
    if dados.documentos.get("privacidade"):
        links.append(("/privacidade", "Política de privacidade"))
    if d.get("link_entrar"):
        links.append((d["link_entrar"], "Entrar"))
    ligs = " · ".join(f'<a href="{_e(h)}">{_e(r)}</a>' for h, r in links)
    ano = date.today().year
    razao = _e(emp.get("razao_social"))
    return (f'<footer class="rodape"><div><p class="slogan">{_e(emp.get("report_slogan"))}</p>'
            f'<p>{" · ".join(contato)}</p>{enc}<p>{ligs}</p></div>'
            f'<p class="legal">© {ano} {razao} · CNPJ {_cnpj_formatado(emp.get("cnpj"))}</p></footer>')


def _pagina(dados: DadosSite, titulo: str, pagina: str, corpo: str) -> str:
    return (
        "<!DOCTYPE html>\n<html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{_e(titulo)}</title>"
        "<link rel=\"stylesheet\" href=\"/site.css\"></head><body>"
        f"{_cabecalho(dados, pagina)}<main>{corpo}</main>{_rodape(dados)}</body></html>\n"
    )


def _planos_cards(planos: list[dict]) -> str:
    cards = []
    for p in planos:
        preco = f'<p class="preco">{_e(p.get("preco_mensal_txt"))}<span> por mês</span></p>'
        anual = (f'<p class="anual">ou {_e(p.get("preco_anual_txt"))} por ano</p>'
                 if p.get("preco_anual_txt") else "")
        cards.append(f'<article class="plano"><h3>{_e(p["nome"])}</h3><p>{_e(p.get("resumo"))}</p>'
                     f'{preco}{anual}</article>')
    return "".join(cards)


def _home(dados: DadosSite) -> str:
    emp = dados.empresa
    slogan = emp.get("report_slogan") or ""
    secoes = [f'<section class="ini"><h1>{_e(emp.get("nome_fantasia") or emp.get("razao_social"))}</h1>'
              f'<p class="lead">{_e(slogan)}</p>'
              + (f'<p><a class="botao" href="{_e(dados.dados.get("link_demo"))}">Ver demonstração</a></p>'
                 if dados.dados.get("link_demo") else "")
              + "</section>"]
    if dados.ramos:
        itens = []
        for r in dados.ramos:
            ja = [ln.strip() for ln in (r.get("ja_vem") or "").splitlines() if ln.strip()][:3]
            lista = "".join(f"<li>{_e(x)}</li>" for x in ja)
            itens.append(f'<article class="ramo"><h3>{_e(r["rotulo"])}</h3>'
                         + (f"<ul>{lista}</ul>" if lista else "") + "</article>")
        secoes.append('<section id="solucoes"><h2>Soluções por ramo</h2>'
                      f'<div class="grade">{"".join(itens)}</div></section>')
    if dados.planos:
        secoes.append('<section id="planos"><h2>Planos</h2>'
                      f'<div class="grade">{_planos_cards(dados.planos)}</div>'
                      '<p><a href="/planos">Ver todos os planos</a></p></section>')
    secoes.append(_bloco_contato(dados, "contato"))
    return _pagina(dados, emp.get("nome_fantasia") or emp.get("razao_social") or "", "/", "".join(secoes))


def _bloco_contato(dados: DadosSite, id_: str) -> str:
    d = dados.dados
    linhas = []
    if d.get("whatsapp"):
        linhas.append(f'<li>WhatsApp: <a href="{_e(_whatsapp_link(d["whatsapp"]))}">{_e(d["whatsapp"])}</a></li>')
    if d.get("telefone_publico"):
        linhas.append(f"<li>Telefone: {_e(d['telefone_publico'])}</li>")
    if d.get("email_publico"):
        linhas.append(f'<li>E-mail: <a href="mailto:{_e(d["email_publico"])}">{_e(d["email_publico"])}</a></li>')
    emp = dados.empresa
    if d.get("mostrar_endereco") and emp.get("logradouro"):
        numero = f', {_e(emp.get("numero"))}' if emp.get("numero") else ""
        linhas.append(f"<li>Endereço: {_e(emp.get('logradouro'))}{numero} · {_e(emp.get('bairro'))} · "
                      f"{_e(emp.get('municipio'))}/{_e(emp.get('uf'))} · CEP {_e(emp.get('cep'))}</li>")
    if not linhas:
        return ""
    return (f'<section id="{id_}" class="contato"><h2>Fale com a Mooduo</h2>'
            f'<ul>{"".join(linhas)}</ul></section>')


def _contato(dados: DadosSite) -> str:
    corpo = ('<section class="ini"><h1>Contato</h1>'
             '<p class="lead">Fale com a gente pelos canais abaixo.</p></section>' + _bloco_contato(dados, "fale"))
    return _pagina(dados, f"Contato · {dados.empresa.get('nome_fantasia') or dados.empresa.get('razao_social')}",
                   "/contato", corpo)


def _planos(dados: DadosSite) -> str:
    corpo = ('<section class="ini"><h1>Planos e preços</h1>'
             '<p class="lead">Escolha o plano do seu negócio. Preços em reais.</p></section>'
             f'<section><div class="grade">{_planos_cards(dados.planos)}</div></section>')
    return _pagina(dados, f"Planos · {dados.empresa.get('nome_fantasia') or dados.empresa.get('razao_social')}",
                   "/planos", corpo)


def _legal(dados: DadosSite, tipo: str, titulo: str) -> str:
    doc = dados.documentos[tipo]
    vigente = doc["vigente_de"]
    vigente_txt = vigente.strftime("%d/%m/%Y") if hasattr(vigente, "strftime") else str(vigente)
    corpo = ('<article class="legal-texto"><h1>{}</h1><p class="vigencia">Versão {}, vigente desde {}.</p>{}'
             '</article>').format(_e(titulo), int(doc["numero"]), _e(vigente_txt), _texto_legal(doc["texto"]))
    return _pagina(dados, f"{titulo} · {dados.empresa.get('razao_social')}", "/" + tipo, corpo)


def _404(dados: DadosSite) -> str:
    corpo = ('<section class="ini"><h1>Página não encontrada.</h1>'
             '<p class="lead">O endereço pode estar errado ou a página mudou de lugar.</p>'
             '<p><a href="/">Início</a> · <a href="/planos">Planos</a> · <a href="/contato">Contato</a></p></section>')
    return _pagina(dados, "Página não encontrada", "", corpo)


def renderizar(dados: DadosSite, *, url_base: str) -> dict[str, str]:
    """Todas as páginas e arquivos do snapshot. ``url_base`` (ex.: https://mooduo.com.br) só vai ao sitemap e ao robots."""
    base = url_base.rstrip("/")
    paginas = {"home.html": _home(dados), "planos.html": _planos(dados), "contato.html": _contato(dados),
               "404.html": _404(dados)}
    if "privacidade" in dados.documentos:
        paginas["privacidade.html"] = _legal(dados, "privacidade", "Política de privacidade")
    if "termos" in dados.documentos:
        paginas["termos.html"] = _legal(dados, "termos", "Termos de uso")
    rotas = [r for arq, r in PAGINAS.items() if arq in paginas]
    urls = "".join(f"<url><loc>{_e(base + r)}</loc></url>" for r in rotas)
    paginas["sitemap.xml"] = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                              f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n')
    paginas["robots.txt"] = f"User-agent: *\nAllow: /\n\nSitemap: {base}/sitemap.xml\n"
    return paginas
