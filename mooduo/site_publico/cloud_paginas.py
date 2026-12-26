"""Conteúdo Cloud renderizado com os componentes nativos do site."""
from __future__ import annotations

import hashlib
import re

from . import paginas as P

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_PUBLICAS = (("/planos", "Planos", "planos"), ("/blog", "Blog", "blog"),
            ("/treinamentos", "Treinamentos", "treinamentos"),
            ("/representantes", "Representantes", "representantes"),
            ("/suporte", "Suporte", "suporte"), ("/secoes", "Mais conteúdos", "secoes"))


def aplicar_paginas(dados, doc):
    dados.cloud = doc
    reservadas = {p[0] for p in _PUBLICAS}
    dados.paginas = [p for p in dados.paginas if p.get("caminho") not in reservadas
                     and not p.get("caminho", "").startswith(("/blog/", "/secoes/"))]
    for ordem, (rota, nome, chave) in enumerate(_PUBLICAS, 20):
        itens = doc[chave]
        visivel = bool(itens) if chave != "suporte" else bool(itens.get("titulo") or itens.get("texto"))
        if chave == "planos":
            visivel = visivel or bool(doc["condicoes"])
        if not visivel:
            continue
        dados.paginas.append({"caminho": rota, "nome": nome, "inicial": False,
                              "no_menu": False, "ordem": ordem, "cloud_pagina": chave})
        if chave in {"blog", "secoes"}:
            for item in itens:
                dados.paginas.append({"caminho": rota + "/" + item["slug"], "nome": item["titulo"],
                                      "inicial": False, "no_menu": True, "sem_rodape": True,
                                      "ordem": ordem, "cloud_pagina": chave + "_detalhe", "slug": item["slug"]})
    return dados


def _hero(rotulo, titulo, texto=""):
    lead = f'<p class="lead">{P._e(texto)}</p>' if texto else ""
    return (f'<section class="hero cloud-hero"><div class="contenedor"><p class="rotulo">{P._e(rotulo)}</p>'
            f'<h1>{P._e(titulo)}</h1>{lead}</div></section>')


def _cards(conteudo):
    return '<div class="grade cloud-grade">' + "".join(conteudo) + "</div>"


def _card(titulo, texto, *, href=None, link=None):
    botao = f'<p><a class="cloud-card-link" href="{P._e(href)}">{P._e(link)}</a></p>' if href and link else ""
    return f'<article class="cartao cloud-card"><h3>{P._e(titulo)}</h3>{P._paragrafos(texto)}{botao}</article>'


def _canais(email, telefone):
    itens = []
    if email and _EMAIL.fullmatch(email):
        itens.append(f'<li>E-mail: <a href="mailto:{P._e(email)}">{P._e(email)}</a></li>')
    if telefone and re.fullmatch(r"[0-9()+. -]+", telefone):
        tel = re.sub(r"[^0-9+]", "", telefone)
        if 10 <= len(re.sub(r"\D", "", tel)) <= 13 and tel.count("+") <= 1:
            itens.append(f'<li>Telefone: <a href="tel:{P._e(tel)}">{P._e(telefone)}</a></li>')
    return '<ul class="contatos">' + "".join(itens) + "</ul>" if itens else ""


def itens_contato(dados):
    itens = []
    for contato in dados.cloud["contatos"]:
        tipo, texto, label = contato["tipo"], contato["valor"], contato["label"]
        if tipo == "url":
            link = texto  # HTTPS validado pela política do publicador
        elif tipo == "email":
            link = "mailto:" + texto
        elif tipo == "whatsapp":
            link = P._whatsapp_link(texto)
        else:
            link = "tel:" + re.sub(r"[^0-9+]", "", texto)
        itens.append(f'<li>{P._e(label)}: <a href="{P._e(link)}">{P._e(texto)}</a></li>')
    if dados.empresa.get("endereco_publico"):
        itens.append(f'<li>Endereço: {P._e(dados.empresa["endereco_publico"])}</li>')
    return itens


def formulario(dados, tipo, *, botao=None):
    assert tipo in {"leads", "tickets"}
    revision = hashlib.sha256(dados.documentos["privacidade"]["texto"].encode()).hexdigest()
    prefixo = "cloud-" + tipo
    if tipo == "leads":
        extra = (f'<div class="campo"><label for="{prefixo}-telefone">WhatsApp (com DDD)</label>'
                 f'<input id="{prefixo}-telefone" name="telefone" maxlength="30" inputmode="tel" autocomplete="tel" '
                 'placeholder="Ex.: (69) 99999-9999"></div>')
    else:
        extra = (f'<div class="campo campo-largo"><label for="{prefixo}-assunto">Assunto</label>'
                 f'<input id="{prefixo}-assunto" name="assunto" required maxlength="180" placeholder="Ex.: Acesso ao sistema"></div>')
    return (
        f'<form class="formulario cloud-intake" method="post" action="/contato/cloud/{tipo}" '
        f'data-cloud-tipo="{tipo}" data-consent-revision="{revision}">'
        f'<div class="campo"><label for="{prefixo}-nome">Nome</label>'
        f'<input id="{prefixo}-nome" name="nome" required maxlength="180" autocomplete="name" placeholder="Ex.: Maria Silva"></div>'
        f'<div class="campo"><label for="{prefixo}-email">E-mail</label>'
        f'<input id="{prefixo}-email" type="email" name="email" required maxlength="254" autocomplete="email" '
        'placeholder="Ex.: nome@empresa.com.br"></div>'
        f'<div class="campo"><label for="{prefixo}-empresa">Empresa (opcional)</label>'
        f'<input id="{prefixo}-empresa" name="empresa" maxlength="180" autocomplete="organization" '
        'placeholder="Ex.: Nome da empresa"></div>'
        f'{extra}<div class="campo campo-largo"><label for="{prefixo}-mensagem">Mensagem</label>'
        f'<textarea id="{prefixo}-mensagem" name="mensagem" rows="4" maxlength="3000" required '
        'placeholder="Descreva como podemos ajudar"></textarea></div>'
        '<div class="campo-mel" aria-hidden="true"><label>Deixe este campo vazio'
        '<input name="website" tabindex="-1" autocomplete="off"></label></div>'
        '<label class="aceite"><input type="checkbox" name="aceite" required value="1"> '
        f'Li a <a href="/privacidade">Política de privacidade</a>. ({P._e(dados.aceite)}).</label>'
        '<p class="cloud-intake-status" role="status" aria-live="polite" aria-atomic="true">Preparando o formulário…</p>'
        '<noscript><p>Ative o JavaScript para enviar com segurança.</p></noscript>'
        f'<p><button type="submit" class="botao" disabled>{P._e(botao or ("Enviar" if tipo == "leads" else "Enviar chamado"))}</button></p>'
        '</form>'
    )


def render_pagina(dados, pagina, *, css_base=""):
    doc, tipo = dados.cloud, pagina["cloud_pagina"]
    if tipo == "planos":
        corpo = _hero("Planos e condições", "Escolha o plano da sua empresa", "Conheça os planos publicados pela Mooduo.")
        corpo += P._secao("Planos disponíveis", "", P._cards_planos(dados.planos, cta="/#fale"))
        if dados.dados.get("trial_cta") is True:
            corpo += P._secao("Teste grátis por 3 dias", "",
                            _card("Conheça a Mooduo", "Escolha os apps e solicite seu ambiente de teste.",
                                  href="/teste", link="Testar gratuitamente ›"))
        if doc["condicoes"]:
            corpo += P._secao("Condições comerciais", "", _cards(_card(i["titulo"], i["texto"]) for i in doc["condicoes"]))
    elif tipo == "blog":
        corpo = _hero("Blog Mooduo", "Informação para sua gestão", "Conteúdos e novidades sobre a Mooduo.")
        corpo += P._secao("Publicações", "", _cards(_card(p["titulo"], p["resumo"], href="/blog/" + p["slug"],
                                                          link="Ler artigo ›") for p in doc["blog"]))
    elif tipo == "treinamentos":
        corpo = _hero("Treinamentos", "Aprenda a usar a Mooduo", "Guias publicados para cada módulo.")
        corpo += P._secao("Conteúdos", "", _cards(_card(p["titulo"], p["resumo"], href=p["url"],
                                                       link="Acessar conteúdo ›") for p in doc["treinamentos"]))
    elif tipo == "representantes":
        corpo = _hero("Representantes", "Encontre atendimento perto de você", "Consulte os contatos publicados por região.")
        corpo += P._secao("Representantes", "", _cards(
            f'<article class="cartao cloud-card"><p class="rotulo">{P._e(i["regiao"])}</p>'
            f'<h3>{P._e(i["nome"])}</h3>{_canais(i["email"], i["telefone"])}</article>'
            for i in doc["representantes"]))
    elif tipo == "suporte":
        sup = doc["suporte"]
        corpo = _hero("Central de atendimento", sup["titulo"] or "Suporte", sup["texto"])
        corpo += ('<section class="bloco"><div class="contenedor contato-layout">'
                  '<div class="contato-texto"><h2>Atendimento</h2>' + _canais(sup["email"], sup["telefone"])
                  + '</div><div><h2>Abrir chamado</h2>' + formulario(dados, "tickets") + "</div></div></section>")
    elif tipo == "secoes":
        corpo = _hero("Conteúdos", "Mais informações")
        corpo += P._secao("", "", _cards(_card(p["titulo"], "", href="/secoes/" + p["slug"],
                                              link="Saiba mais ›") for p in doc["secoes"]))
    elif tipo in {"blog_detalhe", "secoes_detalhe"}:
        prefixo = tipo.split("_")[0]
        item = next(p for p in doc[prefixo] if p["slug"] == pagina["slug"])
        corpo = (_hero("Blog Mooduo" if prefixo == "blog" else "Conteúdos", item["titulo"], item.get("resumo", ""))
                 + '<section class="bloco"><article class="contenedor estreito legal-texto">'
                 + P._paragrafos(item["texto"]) + f'<p><a href="/{prefixo}">Voltar</a></p></article></section>')
    else:
        raise ValueError("Página Cloud não reconhecida.")
    return P._casca(dados, titulo=pagina["nome"] + " · " + P._nome_empresa(dados), descricao="",
                    atual=pagina["caminho"], corpo=corpo, css_base=css_base)
