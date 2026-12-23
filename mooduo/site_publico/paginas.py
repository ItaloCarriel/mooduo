"""HTML do site público, a partir do snapshot. Função pura: não fala com banco nem com a rede.

Todo texto que vem do cadastro é escapado. O preço na tela é sempre o marcador, nunca um número.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from . import textos as T

AQUI = Path(__file__).resolve().parent
_SLUG = re.compile(r"^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$")


def e(valor) -> str:
    return html.escape(str(valor if valor is not None else ""), quote=True)


def slug_valido(nome: str) -> bool:
    return bool(_SLUG.match(nome or "")) and nome not in T.RESERVADOS


def mascarar_email(email: str) -> str:
    local, _, dom = (email or "").partition("@")
    if not local or not dom:
        return ""
    nome, ponto, resto = dom.partition(".")
    miolo_l = "*" * max(len(local) - 2, 1)
    miolo_d = "*" * max(len(nome) - 2, 1)
    return f"{local[0]}{miolo_l}{local[-1]}@{nome[0]}{miolo_d}{nome[-1]}{ponto}{resto}"


def _marca() -> str:
    return (
        '<svg class="mo-simbolo" viewBox="0 0 22 22" aria-hidden="true">'
        '<rect x="1" y="1" width="9" height="9" rx="1.5" fill="#0B6B57"/>'
        '<rect x="12" y="12" width="9" height="9" rx="1.5" fill="none" stroke="#0B6B57" stroke-width="1.6"/>'
        "</svg>"
    )


def _topo(dados: dict, *, enxuto: bool = False) -> str:
    dias = int(dados.get("teste_dias") or 3)
    ativo = dados.get("teste_ativo", True)
    cta = f"Testar grátis por {dias} dias" if ativo else "Fale com a Mooduo"
    destino = "/teste" if ativo else (_whats(dados) or "/contato")
    entrar = dados.get("mostrar_entrar", True)
    if enxuto:
        return (
            f'<header class="mo-topo"><div class="mo-miolo mo-topo-linha">'
            f'<a class="mo-marca" href="/">{_marca()} Mooduo</a>'
            f'<a class="mo-link-entrar" href="/entrar">Já tem conta? Entrar</a></div></header>'
        )
    links = (("Soluções", "/#solucoes"), ("Diferenciais", "/#diferenciais"),
             ("Planos", "/#planos"), ("Contato", "/#contato"))
    if not dados.get("planos"):
        links = tuple(x for x in links if x[0] != "Planos")
    nav = "".join(f'<a href="{e(h)}">{e(n)}</a>' for n, h in links)
    entrar_html = '<a class="mo-link-entrar" href="/entrar">Entrar</a>' if entrar else ""
    gaveta_entrar = '<a class="mo-link" href="/entrar">Entrar no sistema →</a>' if entrar else ""
    return (
        f'<header class="mo-topo"><div class="mo-miolo mo-topo-linha">'
        f'<a class="mo-marca" href="/">{_marca()} Mooduo</a>'
        f'<nav class="mo-nav" aria-label="Seções">{nav}</nav>'
        f'<div class="mo-topo-acoes">{entrar_html}'
        f'<a class="mo-btn mo-btn-pri" href="{e(destino)}">{e(cta)}</a></div>'
        f'<details class="mo-menu"><summary>Menu</summary><div class="mo-gaveta">{nav}'
        f'<a class="mo-btn mo-btn-pri" href="{e(destino)}">{e(cta)}</a>{gaveta_entrar}</div></details>'
        f"</div></header>"
    )


def _rodape(dados: dict, *, cheio: bool = True) -> str:
    emp = dados.get("empresa") or {}
    d = dados.get("dados") or {}
    ano = dados.get("ano") or ""
    razao = emp.get("razao_social") or "Mooduo"
    cnpj = emp.get("cnpj_fmt") or ""
    legal = f"© {e(ano)} {e(razao)}" + (f" · CNPJ {e(cnpj)}" if cnpj else "")
    if not cheio or dados.get("sem_dados"):
        return (
            f'<footer class="mo-rodape"><div class="mo-miolo"><div class="mo-legal"><span>{legal}</span>'
            f'<span><a href="/termos">Termos de uso</a> · <a href="/privacidade">Política de privacidade</a></span>'
            f"</div></div></footer>"
        )
    contato = []
    if d.get("whatsapp"):
        contato.append(f'<a href="{e(_whats(dados))}">WhatsApp {e(d.get("whatsapp"))}</a>')
    if d.get("email"):
        contato.append(f'<a href="mailto:{e(d.get("email"))}">{e(d.get("email"))}</a>')
    cidade = " · ".join(x for x in (emp.get("municipio"), emp.get("uf")) if x)
    if cidade:
        contato.append(f"<p>{e(cidade)}</p>")
    if d.get("mostrar_endereco") and emp.get("logradouro"):
        contato.append(f"<p>{e(emp.get('logradouro'))}, {e(emp.get('numero') or 's/n')}</p>")
    links = ['<a href="/planos">Planos</a>', '<a href="/teste">Testar grátis</a>',
             '<a href="/entrar">Entrar</a>', '<a href="/privacidade">Política de privacidade</a>',
             '<a href="/termos">Termos de uso</a>']
    for extra in dados.get("links") or []:
        if extra.get("rotulo") and extra.get("url"):
            links.append(f'<a href="{e(extra["url"])}">{e(extra["rotulo"])}</a>')
    enc = ""
    if d.get("encarregado_nome"):
        enc = (f'<h2>Encarregado de dados</h2><p>{e(d.get("encarregado_nome"))}</p>'
               f'<p><a href="mailto:{e(d.get("encarregado_email"))}">{e(d.get("encarregado_email"))}</a></p>')
    redes = []
    for chave, rotulo in (("instagram", "IG"), ("linkedin", "in"), ("youtube", "▶")):
        if d.get(chave):
            redes.append(f'<a href="{e(d.get(chave))}" aria-label="{rotulo}">{rotulo}</a>')
    redes_html = f'<h2>Redes</h2><div class="mo-redes">{"".join(redes)}</div>' if redes else ""
    slogan = emp.get("slogan") or T.SLOGAN
    cols = (
        f'<div><a class="mo-marca" href="/">{_marca()} Mooduo</a><p class="mo-sec">{e(slogan)}</p></div>'
        f'<div><h2>Contato</h2>{"".join(contato)}</div>'
        f'<div><h2>Links</h2>{"".join(links)}</div>'
        f'<div>{enc}{redes_html}</div>'
    )
    nota = emp.get("nota_teste") or ""
    return (
        f'<footer class="mo-rodape"><div class="mo-miolo"><div class="mo-rodape-grade">{cols}</div>'
        f'<div class="mo-legal"><span>{legal}</span><span>{e(nota)}</span></div></div></footer>'
    )


def _whats(dados: dict) -> str:
    d = (dados.get("dados") or {}).get("whatsapp_digitos") or ""
    if not d:
        return ""
    return "https://wa.me/" + re.sub(r"\D", "", d)


def _tela(titulo: str, *, vazia: bool = False) -> str:
    if vazia:
        return f'<div class="mo-tela mo-tela-vazia"><p>{e(titulo)}</p></div>'
    linhas = (
        ("Receita operacional bruta", "4.070,00"),
        ("Deduções da receita", "1.280,00"),
        ("Receita operacional líquida", "2.790,00"),
        ("Resultado do exercício", "1.290,00"),
    )
    corpo = "".join(f'<div class="mo-linha"><span>{e(n)}</span><span>R$ {e(v)}</span></div>' for n, v in linhas)
    return (
        '<div class="mo-tela" role="img" aria-label="Tela do sistema, empresa TESTE">'
        '<div class="mo-tela-barra"><span>Financeiro</span><span>Painel</span>'
        '<span style="margin-left:auto">TESTE</span></div>'
        f'<div class="mo-tela-corpo"><strong>{e(titulo)}</strong>'
        '<div class="mo-pills"><span class="mo-pill">Tudo sincronizado</span></div>'
        f"{corpo}<p class=\"mo-legenda\">Empresa TESTE. Valores de demonstração.</p></div></div>"
    )


def _jsonld(dados: dict) -> str:
    emp = dados.get("empresa") or {}
    d = dados.get("dados") or {}
    org = {"@context": "https://schema.org", "@type": "Organization", "name": emp.get("razao_social") or "Mooduo",
           "url": "https://mooduo.com.br/"}
    if emp.get("cnpj"):
        org["taxID"] = emp["cnpj"]
    if d.get("email"):
        org["email"] = d["email"]
    import json
    app = {"@context": "https://schema.org", "@type": "SoftwareApplication", "name": "Mooduo",
           "applicationCategory": "BusinessApplication", "operatingSystem": "Web"}

    def _j(obj) -> str:
        return json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c")

    return (f'<script type="application/ld+json">{_j(org)}</script>'
            f'<script type="application/ld+json">{_j(app)}</script>')


def pagina(dados: dict, titulo: str, corpo: str, *, descricao: str, canon: str,
           enxuto: bool = False, cheio: bool = True) -> str:
    return (
        '<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{e(titulo)}</title>"
        f'<meta name="description" content="{e(descricao)}">'
        f'<link rel="canonical" href="{e(canon)}">'
        '<meta property="og:title" content="' + e(titulo) + '">'
        f'<meta property="og:description" content="{e(descricao)}">'
        '<meta property="og:type" content="website">'
        '<link rel="stylesheet" href="/site.css">'
        f"{_jsonld(dados)}</head><body class=\"mo-site\">"
        f"{_topo(dados, enxuto=enxuto)}{corpo}{_rodape(dados, cheio=cheio)}"
        '<script src="/site.js" defer></script></body></html>'
    )


def home(dados: dict) -> str:
    d = dados.get("dados") or {}
    dias = int(d.get("teste_dias") or dados.get("teste_dias") or 3)
    ativo = d.get("teste_ativo", dados.get("teste_ativo", True))
    sem = bool(dados.get("sem_dados"))
    cta = f"Testar grátis por {dias} dias" if ativo else "Fale com a Mooduo"
    destino = "/teste" if ativo else (_whats(dados) or "/contato")
    whats = _whats(dados)
    demo = (d.get("demo_url") or "") if not sem else ""
    if demo and demo == "/teste":
        demo = ""
    botoes = f'<a class="mo-btn mo-btn-pri" href="{e(destino)}">{e(cta)}</a>'
    if whats and ativo:
        botoes += f'<a class="mo-btn mo-btn-sec" href="{e(whats)}">Fale com a Mooduo</a>'
    elif not ativo and whats:
        botoes += f'<a class="mo-btn mo-btn-sec" href="{e(whats)}">WhatsApp</a>'
    if demo:
        botoes += f'<a class="mo-link" href="{e(demo)}">Ver a demonstração →</a>'
    pilares = "".join(
        f'<article class="mo-pilar"><span>{e(n)}</span><h3>{e(t)}</h3><p>{e(p)}</p></article>'
        for n, t, p in T.PILARES)
    cards_src = dados.get("cards") or [{"titulo": t, "texto": x} for _c, t, x in T.CARDS]
    cards = "".join(
        f'<article class="mo-card">{_tela(c["titulo"], vazia=sem)}<h3>{e(c["titulo"])}</h3><p>{e(c["texto"])}</p></article>'
        for c in cards_src[:3])
    tambem = e(dados.get("tambem") or T.TAMBEM)
    mods = "".join(f'<article class="mo-mod"><h3>{e(n)}</h3><p>{e(p)}</p></article>' for n, p in T.MODULOS)
    planos = ""
    if not sem and dados.get("planos"):
        planos = f'<section class="mo-secao mo-secao-cinza" id="planos">{_bloco_planos(dados)}</section>'
    dif = ""
    if not sem:
        inds = "".join(f'<div class="mo-ind"><strong>{e(n)}</strong><span>{e(l)}</span></div>' for n, l in T.INDICADORES)
        itens = "".join(f'<div class="mo-dif"><h3>{e(t)}</h3><p>{e(p)}</p></div>' for t, p in T.DIFERENCIAIS)
        dif = (
            f'<section class="mo-secao mo-revelar" id="diferenciais"><div class="mo-miolo">'
            f'<div class="mo-sec-topo"><div><p class="mo-rotulo">{e(T.DIF_ROTULO)}</p><h2>{e(T.DIF_TITULO)}</h2></div>'
            f"<p>{e(T.DIF_TEXTO)}</p></div><div class=\"mo-inds\">{inds}</div>"
            f'<div class="mo-difs"><div>{itens}</div><div>{_tela("Financeiro / DRE")}'
            f'<p class="mo-legenda">DRE no celular</p></div></div></div></section>'
        )
    cta_titulo = T.CTA_TITULO if ativo else T.CTA_SEM
    cta_texto = T.CTA_TEXTO.format(dias=dias) if ativo else "Fale com a Mooduo pelo WhatsApp ou pelo formulário."
    corpo = (
        f'<section class="mo-hero"><div class="mo-miolo mo-hero-grade"><div>'
        f'<p class="mo-rotulo">{e(T.HERO_ROTULO)}</p><h1>{e(T.HERO_TITULO)}</h1>'
        f'<p class="mo-lead">{e(T.HERO_SUB)}</p><div class="mo-acoes">{botoes}</div>'
        f'<p class="mo-nota">{e(T.HERO_NOTA)}</p></div>{_tela("Financeiro / DRE", vazia=sem)}</div></section>'
        f'<section class="mo-secao mo-revelar"><div class="mo-miolo"><div class="mo-proposta-topo">'
        f'<div><p class="mo-rotulo">{e(T.PROPOSTA_ROTULO)}</p><h2>{e(T.PROPOSTA_TITULO)}</h2></div>'
        f"<p>{e(T.PROPOSTA_TEXTO)}</p></div><div class=\"mo-pilares\">{pilares}</div></div></section>"
        f'<section class="mo-secao mo-secao-cinza mo-revelar" id="solucoes"><div class="mo-miolo">'
        f'<div class="mo-sec-topo"><div><p class="mo-rotulo">{e(T.SOLUCOES_ROTULO)}</p><h2>{e(T.SOLUCOES_TITULO)}</h2></div>'
        f"<p>{e(T.SOLUCOES_TEXTO)}</p></div><div class=\"mo-cards\">{cards}</div>"
        f'<p class="mo-tambem">{tambem}</p><h3 style="margin-top:36px">Em todos os ramos</h3>'
        f'<div class="mo-mods">{mods}</div></div></section>{dif}{planos}'
        f'<section class="mo-secao mo-cta mo-revelar" id="contato"><div class="mo-miolo">'
        f"<h2>{e(cta_titulo)}</h2><p>{e(cta_texto)}</p><div class=\"mo-acoes\">{botoes}</div></div></section>"
    )
    return pagina(dados, "Mooduo · Gestão completa, do caixa ao contábil", corpo,
                  descricao=T.HERO_SUB, canon="https://mooduo.com.br/")


def _bloco_planos(dados: dict) -> str:
    cards = []
    for p in dados.get("planos") or []:
        cls = "mo-plano mo-plano-destaque" if p.get("destaque") else "mo-plano"
        selo = f'<span class="mo-selo">{e(p.get("selo") or "Mais escolhido")}</span>' if p.get("destaque") else ""
        itens = "".join(f"<li>✓ {e(i)}</li>" for i in (p.get("itens") or [])[:8])
        rotulo = p.get("botao") or "Falar sobre este plano"
        url = p.get("url") or (_whats(dados) or "/contato")
        if "falar" in rotulo.lower():
            botao = f'<a class="mo-btn mo-btn-sec" href="{e(url)}">{e(rotulo)}</a>'
            if p.get("destaque"):
                botao = f'<a class="mo-btn mo-btn-pri" href="{e(url)}">{e(rotulo)}</a>'
        else:
            botao = f'<a class="mo-btn mo-btn-pri" href="/teste?plano={e(p.get("codigo") or "")}">{e(rotulo)}</a>'
        cards.append(
            f'<article class="{cls}">{selo}<h3>{e(p.get("nome"))}</h3>'
            f'<p class="mo-preco">{e(T.PRECO)}</p><ul>{itens}</ul>{botao}</article>'
        )
    if not cards:
        return (f'<div class="mo-miolo"><h2>{e(T.PLANOS_TITULO)}</h2><p>{e(T.PLANOS_VAZIO)}</p>'
                f'<div class="mo-acoes"><a class="mo-btn mo-btn-pri" href="/contato">Fale com a Mooduo</a></div></div>')
    return (
        f'<div class="mo-miolo"><div class="mo-sec-topo"><div><p class="mo-rotulo">{e(T.PLANOS_ROTULO)}</p>'
        f'<h2>{e(T.PLANOS_TITULO)}</h2></div><p>{e(T.PLANOS_TEXTO)}</p></div>'
        f'<div class="mo-planos">{"".join(cards)}</div></div>'
    )


def planos(dados: dict) -> str:
    corpo = f'<main class="mo-pagina mo-secao-cinza">{_bloco_planos(dados)}</main>'
    return pagina(dados, "Planos | Mooduo", corpo, descricao=T.PLANOS_TEXTO, canon="https://mooduo.com.br/planos")


def _campo(nome, rotulo, *, tipo="text", obrigatorio=False, valor="", erro="", maxlen=120, extra=""):
    req = '<span class="mo-req">*</span>' if obrigatorio else ""
    invalido = ' aria-invalid="true"' if erro else ""
    desc = f' aria-describedby="{e(nome)}-erro"' if erro else ""
    msg = f'<span class="mo-erro" id="{e(nome)}-erro">{e(erro)}</span>' if erro else ""
    if tipo == "textarea":
        controle = (f'<textarea id="{e(nome)}" name="{e(nome)}" maxlength="{maxlen}"{invalido}{desc}>{e(valor)}</textarea>')
    else:
        controle = (f'<input id="{e(nome)}" name="{e(nome)}" type="{e(tipo)}" value="{e(valor)}" '
                    f'maxlength="{maxlen}"{invalido}{desc} {extra}>')
    return f'<label class="mo-campo"><span>{e(rotulo)} {req}</span>{controle}{msg}</label>'


def contato(dados: dict, *, valores=None, erros=None, ok=False, aviso="") -> str:
    valores = valores or {}
    erros = erros or {}
    if ok:
        corpo = ('<main class="mo-pagina"><div class="mo-miolo mo-estreito"><h1>Contato</h1>'
                 '<p class="mo-ok" role="status">Recebemos sua mensagem. Respondemos em horário comercial.</p></div></main>')
    else:
        ramos = "".join(f'<option value="{e(r["codigo"])}">{e(r["rotulo"])}</option>' for r in dados.get("ramos") or [])
        planos_opt = "".join(
            f'<option value="{e(p.get("codigo"))}"{" selected" if valores.get("plano") == p.get("codigo") else ""}>'
            f'{e(p.get("nome"))}</option>' for p in dados.get("planos") or [])
        aviso_html = f'<p class="mo-aviso" role="alert">{e(aviso)}</p>' if aviso else ""
        whats = _whats(dados)
        extra = f'<p><a class="mo-link" href="{e(whats)}">Prefere conversar agora? Falar pelo WhatsApp</a></p>' if whats else ""
        corpo = (
            f'<main class="mo-pagina"><div class="mo-miolo mo-estreito"><h1>Contato</h1>'
            f'<p class="mo-lead">Conte o que a sua empresa precisa.</p>{aviso_html}'
            f'<form class="mo-form" method="post" action="/contato">{_token(dados)}'
            f'<p class="mo-mel"><label>Site<input name="website" tabindex="-1" autocomplete="off"></label></p>'
            f'<input type="hidden" name="ts" value="{e(dados.get("ts") or "")}">'
            f'{_campo("nome", "Nome", obrigatorio=True, valor=valores.get("nome", ""), erro=erros.get("nome"))}'
            f'{_campo("email", "E-mail", tipo="email", obrigatorio=True, valor=valores.get("email", ""), erro=erros.get("email"), extra="inputmode=\"email\" autocomplete=\"email\"")}'
            f'{_campo("whatsapp", "WhatsApp", tipo="tel", obrigatorio=True, valor=valores.get("whatsapp", ""), erro=erros.get("whatsapp"), extra="inputmode=\"tel\" autocomplete=\"tel\"")}'
            f'{_campo("empresa", "Empresa", valor=valores.get("empresa", ""))}'
            f'<label class="mo-campo"><span>Ramo</span><select name="ramo"><option value=""></option>{ramos}</select></label>'
            f'<label class="mo-campo"><span>Plano de interesse</span><select name="plano"><option value=""></option>{planos_opt}</select></label>'
            f'{_campo("mensagem", "Mensagem", tipo="textarea", valor=valores.get("mensagem", ""), erro=erros.get("mensagem"), maxlen=2000)}'
            f'<label class="mo-aceite"><input type="checkbox" name="aceite" value="1"{" checked" if valores.get("aceite") else ""}>'
            f'<span>Concordo que a Mooduo use estes dados para falar comigo sobre a Mooduo. '
            f'Ver a <a href="/privacidade">Política de privacidade</a>.</span></label>'
            f'<span class="mo-erro">{e(erros.get("aceite", ""))}</span>'
            f'<button class="mo-btn mo-btn-pri" type="submit">Enviar</button></form>{extra}</div></main>'
        )
    return pagina(dados, "Contato | Mooduo", corpo, descricao="Fale com a Mooduo.", canon="https://mooduo.com.br/contato")


def _token(dados: dict) -> str:
    return f'<input type="hidden" name="csrf" value="{e(dados.get("csrf") or "")}">'


def entrar(dados: dict, *, valor="", erro="", enviado="", endereco="") -> str:
    if enviado:
        corpo = (
            f'<main class="mo-pagina-entrar"><div class="mo-miolo mo-entrar-caixa"><h1>Entrar</h1>'
            f'<p class="mo-ok" role="status">Se {e(enviado)} tiver acesso a alguma empresa na Mooduo, '
            f'enviamos o link de entrada de cada uma.</p>'
            f'<p class="mo-nota"><a class="mo-link" href="/teste">Ainda não usa a Mooduo? Testar grátis por 3 dias</a></p>'
            f'</div></main>'
        )
    else:
        sufixo = ""
        frase = ""
        if endereco:
            sufixo = "<b>.mooduo.com.br</b>"
            frase = f'<p class="mo-nota">Você vai para {e(endereco)}.mooduo.com.br.</p>'
        msg = f'<p class="mo-erro" role="alert">{e(erro)}</p>' if erro else ""
        corpo = (
            f'<main class="mo-pagina-entrar"><div class="mo-miolo mo-entrar-caixa"><h1>Entrar</h1>'
            f'<p>Digite o endereço da sua empresa ou o seu e-mail.</p>'
            f'<form class="mo-form" method="post" action="/entrar">{_token(dados)}'
            f'<label class="mo-campo"><span>Endereço ou e-mail</span>'
            f'<span class="mo-sufixo"><input name="ident" value="{e(valor)}" autocomplete="username" required>{sufixo}</span>'
            f'</label>{frase}{msg}<button class="mo-btn mo-btn-pri" type="submit">Continuar</button></form>'
            f'<p class="mo-nota">Ainda não usa a Mooduo? <a href="/teste">Testar grátis por 3 dias</a></p>'
            f'</div></main>'
        )
    return pagina(dados, "Entrar | Mooduo", corpo, descricao="Achar o acesso da sua empresa na Mooduo.",
                  canon="https://mooduo.com.br/entrar", cheio=False)


def legal(dados: dict, tipo: str) -> str:
    doc = (dados.get("documentos") or {}).get(tipo) or {}
    titulo = "Política de privacidade" if tipo == "privacidade" else "Termos de uso"
    if not doc:
        corpo = f'<main class="mo-pagina"><div class="mo-miolo"><h1>{e(titulo)}</h1><p>Documento ainda não publicado.</p></div></main>'
    else:
        vig = doc.get("vigente_de") or ""
        corpo = (
            f'<main class="mo-pagina"><div class="mo-miolo mo-doc"><h1>{e(titulo)}</h1>'
            f'<p class="mo-nota">Versão {e(doc.get("numero"))}, vigente desde {e(vig)}.</p>'
            f'{_texto_legal(doc.get("texto") or "")}'
            f'<h2>Encarregado de dados</h2><p>{e((dados.get("dados") or {}).get("encarregado_nome"))} · '
            f'{e((dados.get("dados") or {}).get("encarregado_email"))}</p></div></main>'
        )
    return pagina(dados, f"{titulo} | Mooduo", corpo, descricao=titulo, canon=f"https://mooduo.com.br/{tipo if tipo == 'termos' else 'privacidade'}")


def _texto_legal(texto: str) -> str:
    partes = []
    lista: list[str] = []

    def fecha():
        nonlocal lista
        if lista:
            partes.append("<ul>" + "".join(f"<li>{e(i)}</li>" for i in lista) + "</ul>")
            lista = []

    for bruto in (texto or "").splitlines():
        linha = bruto.strip()
        if not linha:
            fecha()
            continue
        if linha.startswith("## "):
            fecha()
            partes.append(f"<h2>{e(linha[3:])}</h2>")
        elif linha.startswith("- "):
            lista.append(linha[2:])
        else:
            fecha()
            partes.append(f"<p>{e(linha)}</p>")
    fecha()
    return "".join(partes)


def nao_encontrada(dados: dict) -> str:
    corpo = (
        '<main class="mo-pagina"><div class="mo-miolo"><h1>Página não encontrada.</h1>'
        '<p class="mo-acoes"><a class="mo-link" href="/">Home</a> <a class="mo-link" href="/planos">Planos</a> '
        '<a class="mo-link" href="/contato">Contato</a></p></div></main>'
    )
    return pagina(dados, "Página não encontrada | Mooduo", corpo, descricao="Página não encontrada.",
                  canon="https://mooduo.com.br/")


def manutencao() -> str:
    return (
        '<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="refresh" content="10"><title>Mooduo</title>'
        '<link rel="stylesheet" href="/site.css"></head><body class="mo-site">'
        '<main class="mo-pagina"><div class="mo-miolo"><h1>Voltamos em instantes.</h1>'
        '<p>A página recarrega sozinha.</p></div></main></body></html>'
    )


def renderizar(dados: dict) -> dict[str, str]:
    """Arquivos do snapshot. ``dados`` já veio validado na publicação."""
    css = (AQUI / "estatico" / "site.css").read_text(encoding="utf-8")
    js = (AQUI / "estatico" / "site.js").read_text(encoding="utf-8")
    priv = "/privacidade" if (dados.get("documentos") or {}).get("privacidade") else ""
    termos = "/termos" if (dados.get("documentos") or {}).get("termos") else ""
    urls = ["https://mooduo.com.br/", "https://mooduo.com.br/planos", "https://mooduo.com.br/contato",
            "https://mooduo.com.br/entrar", "https://mooduo.com.br/teste"]
    if priv:
        urls.append("https://mooduo.com.br/privacidade")
    if termos:
        urls.append("https://mooduo.com.br/termos")
    sitemap = ('<?xml version="1.0" encoding="UTF-8"?>'
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
               + "".join(f"<url><loc>{e(u)}</loc></url>" for u in urls) + "</urlset>")
    robots = "User-agent: *\nAllow: /\nDisallow: /teste/confira-seu-email\nSitemap: https://mooduo.com.br/sitemap.xml\n"
    import json as _json
    arquivos = {
        "dados.json": _json.dumps(dados, ensure_ascii=False, default=str),
        "index.html": home(dados),
        "planos.html": planos(dados),
        "contato.html": contato(dados),
        "entrar.html": entrar(dados),
        "404.html": nao_encontrada(dados),
        "manutencao.html": manutencao(),
        "site.css": css,
        "site.js": js,
        "sitemap.xml": sitemap,
        "robots.txt": robots,
    }
    if priv:
        arquivos["privacidade.html"] = legal(dados, "privacidade")
    if termos:
        arquivos["termos.html"] = legal(dados, "termos")
    return arquivos
