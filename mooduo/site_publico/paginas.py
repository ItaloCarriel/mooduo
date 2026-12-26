"""Monta o site público como HTML estático (o snapshot que o servidor do site serve), a partir das páginas e dos blocos.

Função pura: recebe os dados já lidos do banco (``DadosSite``) e devolve ``{nome_do_arquivo: conteúdo}``. Nada aqui
fala com o banco nem com a rede. Todo texto do cadastro é escapado; o texto legal tem formatação restrita ("## " abre
título, linha em branco separa parágrafo). A cor e a fonte vêm do tema, em ``tema.css`` (sem ``style`` inline, por causa
da política de conteúdo do servidor).

Bloco sem dado some (ex.: "planos" sem plano publicado não mostra a seção): a publicação já bloqueia o que falta.
"""

from __future__ import annotations

import base64
import html
import pathlib
import re
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache

from mooduo.addons.mooduo_core import documentos as DOC
from mooduo.site_publico.catalogo import INTEGRACOES, MODULOS, RAMOS_PADRAO
from mooduo.site_publico.modulos_detalhes import DESTAQUES, DETALHES, ETIQUETAS_MODULOS, RAMO_MODULO

ESTATICOS_DIR = pathlib.Path(__file__).resolve().parent / "estatico"
ESTATICOS = {"site.css": "estatico/site.css"}
# Arquivos de fonte da identidade: vão para ``fontes/`` em cada publicação (bytes) e a prévia do sistema também os serve.
FONTES_ARQUIVOS = ("Sora-Variable.ttf", "IBMPlexSans-Regular.woff2", "IBMPlexSans-Medium.woff2",
                   "IBMPlexSans-SemiBold.woff2")
TITULOS_LEGAIS = {"privacidade": "Política de privacidade", "termos": "Termos de uso"}
# Mooduo: IBM Plex Sans no texto corrido; os títulos usam FONTES_TITULO (Sora), como manda o brand book.
FONTES_TITULO = {"Mooduo": "Sora, 'IBM Plex Sans', system-ui, sans-serif"}
FONTES_CSS = {"Mooduo": "'IBM Plex Sans', system-ui, sans-serif", "Inter": "Inter, system-ui, sans-serif",
              "Sistema": "system-ui, -apple-system, 'Segoe UI', sans-serif",
              "Serifada": "Georgia, 'Times New Roman', serif"}
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_PADRAO = {"cor_primaria": "#0B6B57", "cor_secundaria": "#E2F0EC", "cor_fundo": "#FFFFFF", "cor_texto": "#1B1D21",
           "fonte": "Mooduo", "raio": "12px"}


@dataclass
class DadosSite:
    """Os dados do site, já lidos: empresa, dados públicos, ramos, planos, documentos vigentes, páginas e tema."""
    empresa: dict
    dados: dict
    ramos: list[dict] = field(default_factory=list)          # ramo (código), rotulo, ja_vem
    planos: list[dict] = field(default_factory=list)         # nome, resumo, preco_mensal_txt, preco_anual_txt
    documentos: dict = field(default_factory=dict)            # tipo -> {"numero", "texto", "vigente_de"}
    paginas: list[dict] = field(default_factory=list)         # nome, caminho, inicial, no_menu, ordem, blocos, seo
    tema: dict = field(default_factory=dict)
    aceite: str = ""          # texto do aceite do formulário (versão vigente da Política de privacidade)
    imagens: dict = field(default_factory=dict)              # id -> (extensão, bytes), só as que as páginas usam
    cloud: dict = field(default_factory=dict)                # publicação pública validada; vazia no modo legado


def _e(valor) -> str:
    return html.escape(str(valor or ""), quote=True)


def _cor(valor: str, padrao: str) -> str:
    return valor.upper() if isinstance(valor, str) and _HEX.match(valor) else padrao


def _luminancia(cor: str) -> float:
    canais = [int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canais]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def tema_css(tema: dict | None) -> str:
    """``:root`` com as cores e a fonte do tema. A cor do texto sobre o primário sai do contraste (branco ou escuro)."""
    t = {**_PADRAO, **{k: v for k, v in (tema or {}).items() if v}}
    primaria = _cor(t["cor_primaria"], _PADRAO["cor_primaria"])
    sobre = "#FFFFFF" if _luminancia(primaria) < 0.4 else "#1F1B24"
    raio = t["raio"] if t["raio"] in ("0", "8px", "12px", "16px") else _PADRAO["raio"]
    chave = t["fonte"] if t["fonte"] in FONTES_CSS else "Mooduo"
    fonte = FONTES_CSS[chave]
    titulo = FONTES_TITULO.get(chave, fonte)
    return (":root{"
            f"--cor-primaria:{primaria};--cor-sobre-primaria:{sobre};"
            f"--cor-secundaria:{_cor(t['cor_secundaria'], _PADRAO['cor_secundaria'])};"
            f"--cor-fundo:{_cor(t['cor_fundo'], _PADRAO['cor_fundo'])};"
            f"--cor-texto:{_cor(t['cor_texto'], _PADRAO['cor_texto'])};"
            f"--raio:{raio};--fonte:{fonte};--fonte-titulo:{titulo}"
            "}\n")


def _paragrafos(texto: str) -> str:
    blocos = [b for b in re.split(r"\n\s*\n", (texto or "").strip()) if b.strip()]
    return "".join("<p>" + "<br>".join(_e(ln.strip()) for ln in b.splitlines() if ln.strip()) + "</p>"
                   for b in blocos)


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


def _whatsapp_link(numero: str) -> str:
    d = DOC.so_digitos(numero)
    if not d:
        return ""
    if not d.startswith("55") and len(d) in (10, 11):
        d = "55" + d
    return f"https://wa.me/{d}"


def _cnpj_formatado(cnpj: str) -> str:
    d = DOC.so_digitos(cnpj)
    if len(d) != 14:
        return _e(cnpj)
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


def _link(valor: str, dados: DadosSite) -> str:
    """Destino seguro: ``whatsapp`` vira o número público; o resto já foi validado no cadastro."""
    if valor == "whatsapp":
        return _whatsapp_link(dados.dados.get("whatsapp") or "") or ""
    return _e(valor)


def _nome_empresa(dados: DadosSite) -> str:
    return dados.empresa.get("nome_fantasia") or dados.empresa.get("razao_social") or ""


def _arquivo(pagina: dict) -> str:
    return "index.html" if pagina.get("inicial") or pagina.get("caminho") == "/" else pagina["caminho"][1:] + ".html"


# ----------------------------------------------------------------------------- blocos
def _botao(rotulo: str, link: str, dados: DadosSite, classe: str = "botao") -> str:
    destino = _link(link, dados)
    if not rotulo or not destino:
        return ""
    return f'<a class="{classe}" href="{destino}">{_e(rotulo)}</a>'


def _rotulo(p: dict) -> str:
    return f'<p class="rotulo">{_e(p["rotulo"])}</p>' if p.get("rotulo") else ""


def _bloco_hero(p: dict, dados: DadosSite, figura: str = "") -> str:
    if not p.get("titulo"):
        return ""
    layout = " hero-com-imagem" if figura else ""
    return (f'<section class="hero{layout}"><div class="contenedor hero-layout"><div class="hero-texto">'
            f'{_rotulo(p)}<h1>{_e(p["titulo"])}</h1>'
            f'{"<p class=lead>" + _e(p["texto"]) + "</p>" if p.get("texto") else ""}'
            f'{_botao(p.get("botao"), p.get("link"), dados)}</div>{figura}</div></section>')


def _bloco_texto(p: dict, dados: DadosSite) -> str:
    if not (p.get("titulo") or p.get("corpo")):
        return ""
    titulo = f"<h2>{_e(p['titulo'])}</h2>" if p.get("titulo") else ""
    if p.get("estilo") == "duas-colunas":
        return ('<section class="bloco"><div class="contenedor"><div class="duas">'
                f'<div>{_rotulo(p)}{titulo}</div><div class="duas-texto">{_paragrafos(p.get("corpo"))}</div>'
                '</div></div></section>')
    classe = "destaque" if p.get("estilo") == "destaque" else ""
    return f'<section class="bloco {classe}"><div class="contenedor estreito">{_rotulo(p)}{titulo}{_paragrafos(p.get("corpo"))}</div></section>'


_EXTENSAO_SRC = {"png": "png", "jpg": "jpg", "webp": "webp"}


def _src_imagem(iid: str, dados: DadosSite) -> str:
    """Caminho da imagem publicada, ou "" se a imagem não está no snapshot (o bloco então não mostra imagem)."""
    if not iid or iid not in dados.imagens:
        return ""
    extensao = dados.imagens[iid][0]
    return f"/img/{iid}.{_EXTENSAO_SRC[extensao]}"


def _figura(
    iid: str, legenda: str, dados: DadosSite, classe: str = "figura", *, destaque: bool = False,
) -> str:
    src = _src_imagem(iid, dados)
    if not src:
        return ""
    texto = legenda.strip() or "Imagem do sistema"
    prioridade = ' fetchpriority="high"' if destaque else ' loading="lazy"'
    legenda_html = f"<figcaption>{_e(legenda)}</figcaption>" if legenda else ""
    return (f'<figure class="{classe}"><img src="{_e(src)}" alt="{_e(texto)}"{prioridade}>'
            f"{legenda_html}</figure>")


def _bloco_imagem(p: dict, dados: DadosSite) -> str:
    figura = _figura(p.get("imagem") or "", p.get("legenda") or "", dados, "figura figura-larga")
    return f'<section class="bloco"><div class="contenedor">{figura}</div></section>' if figura else ""


def _bloco_diferenciais(p: dict, dados: DadosSite) -> str:
    itens = [f'<div class="destaque-numero"><strong>{_e(linha.get("titulo"))}</strong>'
             f'<span>{_e(linha.get("texto"))}</span></div>' for linha in p.get("itens") or []]
    if not itens:
        return ""
    titulo = f"<h2>{_e(p['titulo'])}</h2>" if p.get("titulo") else ""
    return (f'<section class="bloco bloco-faixa"><div class="contenedor">{titulo}'
            f'<div class="destaques">{"".join(itens)}</div></div></section>')


def _bloco_galeria(p: dict, dados: DadosSite) -> str:
    figuras = [f for f in (_figura(p.get(f"imagem_{n}") or "", "", dados) for n in (1, 2, 3)) if f]
    if not figuras:
        return ""
    titulo = f"<h2>{_e(p['titulo'])}</h2>" if p.get("titulo") else ""
    return (f'<section class="bloco"><div class="contenedor">{titulo}'
            f'<div class="galeria">{"".join(figuras)}</div></div></section>')


def _bloco_cards(p: dict, dados: DadosSite) -> str:
    itens = []
    for linha in p.get("itens") or []:
        itens.append(f'<article class="cartao"><h3>{_e(linha.get("titulo"))}</h3>'
                     f'<p>{_e(linha.get("texto"))}</p></article>')
    if not itens:
        return ""
    titulo = f"<h2>{_e(p['titulo'])}</h2>" if p.get("titulo") else ""
    return f'<section class="bloco"><div class="contenedor">{titulo}<div class="grade">{"".join(itens)}</div></div></section>'


_TITULO_FLUXO_SOLUCOES = "Como o sistema organiza o trabalho"
_ICONES_FLUXO_SOLUCOES = {
    "apps por ramo": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/>'
                     '<rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    "fiscal brasileiro": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
                         '<path d="M14 2v6h6M8 14l2 2 5-5"/>',
    "do caixa ao contábil": '<path d="M3 3v18h18"/><path d="M8 16v-4m5 4V8m5 8V5"/>',
}


def _bloco_fluxo_solucoes(p: dict, dados: DadosSite) -> str:
    itens = []
    for linha in p.get("itens") or []:
        titulo = linha.get("titulo") or ""
        desenho = _ICONES_FLUXO_SOLUCOES.get(titulo.strip().casefold(), '<rect x="5" y="5" width="14" height="14" rx="4"/>')
        itens.append(
            '<article class="fluxo-solucao">'
            '<span class="fluxo-solucao-icone"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"'
            ' stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">'
            f'{desenho}</svg></span><div><h3>{_e(titulo)}</h3><p>{_e(linha.get("texto"))}</p></div></article>'
        )
    if not itens:
        return ""
    return ('<section class="bloco bloco-fluxo-solucoes"><div class="contenedor">'
            '<div class="fluxo-solucoes"><span class="fluxo-solucoes-selo">Uma só plataforma</span>'
            f'<h2>{_e(p["titulo"])}</h2>'
            f'<div class="grade grade-fluxo-solucoes">{"".join(itens)}</div></div></div></section>')


def _secao(titulo: str, intro: str, corpo: str, ancora: str = "") -> str:
    if not corpo:
        return ""
    cabeca = f"<h2>{_e(titulo)}</h2>" if titulo else ""
    sub = f'<p class="intro">{_e(intro)}</p>' if intro else ""
    id_ = f' id="{ancora}"' if ancora else ""
    return f'<section class="bloco"{id_}><div class="contenedor">{cabeca}{sub}{corpo}</div></section>'


# Ícone de cada ramo: os mesmos desenhos de app do sistema (templates/icones/apps). Ramo sem ícone cai no genérico.
_ICONE_RAMO = {"varejo": "pdv", "restaurante": "restaurante", "varejo.vestuario": "loja_roupas",
               "varejo.petshop": "petshop", "servicos.salao": "salao_beleza", "servicos.barbearia": "barbearia",
               "varejo.oficina": "oficina_autopecas", "varejo.refrigeracao": "refrigeracao"}
_ICONES_APPS = pathlib.Path(__file__).resolve().parent / "estatico" / "icones"


def _icone_ramo(codigo: str) -> str:
    arquivo = _ICONES_APPS / f"{_ICONE_RAMO.get(codigo, 'apps')}.svg"
    svg = arquivo.read_text(encoding="utf-8").strip()
    return svg.replace("<svg ", '<svg class="ramo-icone" aria-hidden="true" focusable="false" ', 1)


_TOM_MODULO = {
    "financeiro": "verde", "fiscal": "verde",
    "estoque": "ambar", "compras": "ambar",
    "clientes": "violeta", "vendas": "rosa",
    "vacinas": "verde", "banho e tosa": "rosa", "controle de pets": "violeta",
    "caixa e vendas": "rosa", "código de barras": "azul", "balança": "violeta", "baixa de estoque": "ambar",
    "controle de mesas": "verde", "comandas": "rosa", "adicionais": "ambar",
    "sku por variação": "violeta", "estoque por variação": "ambar",
    "agenda": "violeta", "unhas": "rosa", "estética": "verde", "barba": "verde",
    "quilometragem": "violeta", "orçamentos": "rosa", "ordens de serviço": "verde",
    "checklist de reparo": "violeta", "peças": "ambar",
}


def _bloco_ramos(p: dict, dados: DadosSite) -> str:
    itens = []
    for r in dados.ramos:
        ja = [ln.strip() for ln in (r.get("ja_vem") or "").splitlines() if ln.strip()][:4]
        padrao = RAMOS_PADRAO.get(r.get("ramo"))
        if padrao and (not ja or tuple(x.casefold() for x in ja) == padrao[0]):
            ja = padrao[1]
        lista = "".join(
            f'<li class="ramo-etiqueta ramo-etiqueta--{_TOM_MODULO.get(x.casefold(), "azul")}">{_e(x)}</li>'
            for x in ja
        )
        modulo = RAMO_MODULO.get(r.get("ramo"))
        nome = _e(r["rotulo"])
        if modulo and _indice_modulos(dados):
            nome = f'<a href="{_destino_modulo(modulo)}">{nome}</a>'
        itens.append(
            f'<article class="cartao cartao-ramo"><div class="ramo-cabecalho">'
            f'{_icone_ramo(r.get("ramo", ""))}<h3>{nome}</h3></div>'
            + (f'<ul class="ramo-modulos" role="list">{lista}</ul>' if lista else "") + "</article>"
        )
    grade = f'<div class="grade grade-ramos">{"".join(itens)}</div>' if itens else ""
    return _secao(p.get("titulo"), p.get("intro"), grade)


_MODULOS_POR_ID = {codigo: (grupo, nome, texto) for grupo, itens in MODULOS for codigo, nome, texto in itens}
_ICONES_CATALOGO = pathlib.Path(__file__).resolve().parents[1] / "web" / "templates" / "icones" / "apps"


def _indice_modulos(dados: DadosSite) -> str:
    """Só adiciona a navegação automática aos sites que já exibem um catálogo."""
    for pagina in dados.paginas:
        if any(b.get("tipo") == "catalogo_modulos" for b in pagina.get("blocos") or []):
            return f'{pagina["caminho"]}#modulos'
    return ""


def _destino_modulo(codigo: str) -> str:
    return "/modulos/" + DETALHES[codigo][0]


@lru_cache(maxsize=40)
def _icone_modulo(codigo: str) -> str:
    icone = DETALHES[codigo][1]
    svg = (_ICONES_CATALOGO / f"{icone}.svg").read_text(encoding="utf-8").strip()
    return svg.replace("<svg ", '<svg aria-hidden="true" focusable="false" ', 1)


def _cartao_modulo(codigo: str, *, resumo: bool = True) -> str:
    _grupo, nome, texto = _MODULOS_POR_ID[codigo]
    descricao = f'<p>{_e(texto)}</p>' if resumo else ""
    tons = ("verde", "violeta", "ambar", "rosa")
    etiquetas = "".join(
        f'<li class="ramo-etiqueta ramo-etiqueta--{_TOM_MODULO.get(et.casefold(), tons[i % len(tons)])}">{_e(et)}</li>'
        for i, et in enumerate(ETIQUETAS_MODULOS[codigo])
    )
    return (f'<article class="oferta-card card-modulo"><a href="{_destino_modulo(codigo)}" aria-label="{_e(nome)}">'
            f'<span class="card-modulo-icone">{_icone_modulo(codigo)}</span>'
            f'<h3>{_e(nome)}</h3>{descricao}'
            f'<span class="card-modulo-seta" aria-hidden="true">→</span>'
            f'<ul class="ramo-modulos etiquetas-modulo" role="list">{etiquetas}</ul></a></article>')


def _bloco_catalogo(p: dict, _dados: DadosSite) -> str:
    grupos = []
    for i, (titulo, modulos) in enumerate(MODULOS):
        itens = "".join(_cartao_modulo(codigo) for codigo, _, _ in modulos)
        inicial = " open" if i == 0 else ""
        grupos.append(f'<details class="oferta-grupo"{inicial}><summary>{_e(titulo)}</summary>'
                      f'<div class="oferta-grade">{itens}</div></details>')
    return _secao(p.get("titulo"), p.get("intro"), f'<div class="oferta-lista">{"".join(grupos)}</div>', "modulos")


def _destaques_modulos(indice: str) -> str:
    cards = "".join(_cartao_modulo(codigo, resumo=False) for codigo in DESTAQUES)
    corpo = (f'<div class="grade-modulos-inicio">{cards}</div>'
             f'<p class="modulos-todos"><a class="botao botao-ghost" href="{_e(indice)}">Ver todos os módulos</a></p>')
    return _secao("Explore os módulos da Mooduo", "Selecione um módulo para ver o que ele faz no dia a dia.",
                  corpo, "explorar-modulos")


def _pagina_modulo(dados: DadosSite, codigo: str, indice: str) -> str:
    grupo, nome, descricao = _MODULOS_POR_ID[codigo]
    _, _, chamada, passos, aviso = DETALHES[codigo]
    atual = _destino_modulo(codigo)
    contato = next((p["caminho"] for p in dados.paginas if p.get("caminho") == "/contato"), "")
    if not contato and any(b.get("tipo") == "formulario" for p in dados.paginas if p.get("caminho") == "/"
                           for b in (p.get("blocos") or [])):
        contato = "/#fale"
    cta = _botao("Solicitar demonstração", contato, dados) if contato else ""
    topo = (f'<section class="modulo-topo"><div class="contenedor">'
            f'<nav class="modulo-trilha" aria-label="Localização">'
            f'<a href="/">Início</a><span aria-hidden="true">/</span><a href="{_e(indice)}">Módulos</a>'
            f'<span aria-hidden="true">/</span><span aria-current="page">{_e(nome)}</span></nav>'
            f'<div class="modulo-hero-grid"><div class="modulo-texto"><p class="rotulo">{_e(grupo)}</p>'
            f'<h1>{_e(nome)}</h1><p class="modulo-chamada">{_e(chamada)}</p>'
            f'<div class="modulo-acoes">{cta}<a class="botao botao-ghost" href="#na-pratica">Como funciona</a></div>'
            f'</div><div class="modulo-selo-grande">{_icone_modulo(codigo)}</div></div></div></section>')
    lista = "".join(f'<li><span aria-hidden="true">{i:02d}</span><p>{_e(passo)}</p></li>'
                    for i, passo in enumerate(passos, 1))
    nota = f'<p class="modulo-nota">{_e(aviso)}</p>' if aviso else ""
    fluxo = (f'<section class="bloco bloco-modulo-fluxo" id="na-pratica"><div class="contenedor">'
             f'<h2>Como funciona na prática</h2><ol class="modulo-passos" role="list">{lista}</ol>'
             f'{nota}</div></section>')
    chaves = [chave for chave, (secao, _, _) in _MODULOS_POR_ID.items() if grupo == secao and chave != codigo]
    relacionados = _secao("Explore também", "", '<div class="oferta-grade">'
                          + "".join(_cartao_modulo(chave) for chave in chaves[:3]) + "</div>")
    return _casca(dados, titulo=f"{nome} | {_nome_empresa(dados) or 'Mooduo'}", descricao=descricao, atual=atual,
                  corpo=topo + fluxo + relacionados, css_base="")


_ARQUIVOS_MARCA = {
    "mooduo_whatsapp": "whatsapp.svg",
    "mooduo_infinitepay": "infinitepay.svg",
    "mercadopago": "mercadopago.svg",
    "mooduo_entrega_correios": "correios.svg",
    "mooduo_entrega_uber": "uber-direct.png",
    "mooduo_entrega_99": "99entrega.png",
    "mooduo_food99": "99food.png",
    "google": "google.svg",
}


@lru_cache(maxsize=len(_ARQUIVOS_MARCA))
def _integracao_marca(codigo: str) -> str:
    arquivo = _ARQUIVOS_MARCA.get(codigo)
    if not arquivo:
        return ""
    raw = (ESTATICOS_DIR / "marcas" / arquivo).read_bytes()
    mime = "image/svg+xml" if arquivo.endswith(".svg") else "image/png"
    data = base64.b64encode(raw).decode("ascii")
    classe = " oferta-logo-uber" if codigo == "mooduo_entrega_uber" else ""
    # O nome do serviço permanece visível ao lado; a marca é decorativa.
    return (f'<div class="oferta-logo{classe}"><img src="data:{mime};base64,{data}" alt="" '
            'width="128" height="44" loading="lazy" decoding="async"></div>')


def _bloco_integracoes(p: dict, _dados: DadosSite) -> str:
    itens = "".join(
        f'<article class="oferta-card oferta-integracao">{_integracao_marca(codigo)}'
        f'<p class="oferta-categoria">{_e(grupo)}</p>'
        f'<h3>{_e(nome)}</h3><p>{_e(texto)}</p>'
        f'<span class="ramo-etiqueta ramo-etiqueta--{"ambar" if "liberação" in estado else "verde"}">'
        f'{_e(estado)}</span></article>'
        for codigo, nome, grupo, texto, estado in INTEGRACOES
    )
    return _secao(p.get("titulo"), p.get("intro"), f'<div class="oferta-grade">{itens}</div>')


def _cards_planos(planos: list[dict], *, cta="") -> str:
    cards = []
    for pl in planos:
        if "periodicidade_publicada" in pl:
            periodo = {"mensal": "por mês", "anual": "por ano", "unico": "pagamento único"}[pl["periodicidade_publicada"]]
            preco = f'<p class="preco">{_e(pl["preco_publicado_txt"])}<span> {_e(periodo)}</span></p>'
        else:
            preco = f'<p class="preco">{_e(pl.get("preco_mensal_txt"))}<span> por mês</span></p>'
        anual = (f'<p class="anual">ou {_e(pl.get("preco_anual_txt"))} por ano</p>'
                 if pl.get("preco_anual_txt") else "")
        modulos = (pl.get("modulos_publicados") or []) if cta else []
        etiquetas = ('<ul class="ramo-modulos" role="list">' + "".join(
            f'<li class="ramo-etiqueta ramo-etiqueta--verde">{_e(m)}</li>' for m in modulos) + "</ul>") if modulos else ""
        acao = f'<p><a class="botao" href="{_e(cta)}">Solicitar proposta</a></p>' if cta else ""
        cards.append(f'<article class="cartao plano"><h3>{_e(pl["nome"])}</h3><p>{_e(pl.get("resumo"))}</p>'
                     f'{preco}{anual}{etiquetas}{acao}</article>')
    return f'<div class="grade">{"".join(cards)}</div>' if cards else ""


def _bloco_planos(p: dict, dados: DadosSite) -> str:
    return _secao(p.get("titulo"), p.get("intro"), _cards_planos(dados.planos))


def _itens_contato(dados: DadosSite) -> list[str]:
    if dados.cloud:
        from .cloud_paginas import itens_contato

        return itens_contato(dados)
    d, emp = dados.dados, dados.empresa
    linhas = []
    if d.get("whatsapp"):
        linhas.append(f'<li>WhatsApp: <a href="{_e(_whatsapp_link(d["whatsapp"]))}">{_e(d["whatsapp"])}</a></li>')
    if d.get("telefone_publico"):
        linhas.append(f"<li>Telefone: {_e(d['telefone_publico'])}</li>")
    if d.get("email_publico"):
        linhas.append(f'<li>E-mail: <a href="mailto:{_e(d["email_publico"])}">{_e(d["email_publico"])}</a></li>')
    if d.get("mostrar_endereco") and emp.get("endereco_publico"):
        linhas.append(f"<li>Endereço: {_e(emp['endereco_publico'])}</li>")
    elif d.get("mostrar_endereco") and emp.get("logradouro"):
        numero = f', {_e(emp.get("numero"))}' if emp.get("numero") else ""
        linhas.append(f"<li>Endereço: {_e(emp.get('logradouro'))}{numero} · {_e(emp.get('bairro'))} · "
                      f"{_e(emp.get('municipio'))}/{_e(emp.get('uf'))} · CEP {_e(emp.get('cep'))}</li>")
    return linhas


def _bloco_contato(p: dict, dados: DadosSite) -> str:
    linhas = _itens_contato(dados)
    corpo = f'<ul class="contatos">{"".join(linhas)}</ul>' if linhas else ""
    return _secao(p.get("titulo"), p.get("intro"), corpo, ancora="contato")


def _bloco_chamada(p: dict, dados: DadosSite) -> str:
    if not p.get("titulo"):
        return ""
    texto = f"<p>{_e(p['texto'])}</p>" if p.get("texto") else ""
    return ('<section class="bloco chamada"><div class="contenedor"><div class="faixa">'
            f'<div><h2>{_e(p["titulo"])}</h2>{texto}</div>'
            f'{_botao(p.get("botao"), p.get("link"), dados, "botao botao-claro")}</div></div></section>')


def _bloco_documento(p: dict, dados: DadosSite) -> str:
    tipo = p.get("tipo")
    doc = dados.documentos.get(tipo)
    if not doc:
        return ""
    vigente = doc["vigente_de"]
    vigente_txt = vigente.strftime("%d/%m/%Y") if hasattr(vigente, "strftime") else str(vigente)
    return ('<section class="bloco"><article class="contenedor estreito legal-texto">'
            f'<h1>{_e(TITULOS_LEGAIS.get(tipo, tipo))}</h1>'
            f'<p class="vigencia">Versão {int(doc["numero"])}, vigente desde {_e(vigente_txt)}.</p>'
            f'{_texto_legal(doc["texto"])}</article></section>')


def _bloco_formulario(p: dict, dados: DadosSite) -> str:
    """Formulário de contato. Sem texto de aceite publicado, o formulário não aparece (não se coleta dado sem aceite)."""
    if not dados.aceite:
        return ""
    if dados.cloud:
        from .cloud_paginas import formulario

        return ('<section class="bloco" id="fale"><div class="contenedor contato-layout">'
                f'<div class="contato-texto"><h2>{_e(p.get("titulo"))}</h2>'
                f'<p class="intro">{_e(p.get("intro"))}</p></div>{formulario(dados, "leads", botao=p.get("botao"))}'
                "</div></section>")
    cabeca = f"<h2>{_e(p['titulo'])}</h2>" if p.get("titulo") else ""
    intro = f'<p class="intro">{_e(p["intro"])}</p>' if p.get("intro") else ""
    botao = _e(p.get("botao") or "Enviar")
    return (
        '<section class="bloco" id="fale"><div class="contenedor contato-layout">'
        f'<div class="contato-texto">{cabeca}{intro}</div>'
        '<form class="formulario" method="post" action="/contato/envio">'
        '<div class="campo"><label for="f-nome">Nome</label>'
        '<input id="f-nome" name="nome" required maxlength="120" autocomplete="name"></div>'
        '<div class="campo"><label for="f-email">E-mail</label>'
        '<input id="f-email" name="email" type="email" required maxlength="160" autocomplete="email"></div>'
        '<div class="campo"><label for="f-telefone">WhatsApp (com DDD)</label>'
        '<input id="f-telefone" name="telefone" required maxlength="20" inputmode="tel" autocomplete="tel"></div>'
        '<div class="campo"><label for="f-empresa">Empresa (opcional)</label>'
        '<input id="f-empresa" name="empresa" maxlength="120" autocomplete="organization"></div>'
        '<div class="campo campo-largo"><label for="f-mensagem">Mensagem (opcional)</label>'
        '<textarea id="f-mensagem" name="mensagem" rows="4" maxlength="1000"></textarea></div>'
        '<div class="campo-mel" aria-hidden="true"><label>Deixe este campo vazio'
        '<input name="website" tabindex="-1" autocomplete="off"></label></div>'
        '<label class="aceite"><input type="checkbox" name="aceite" value="1" required> '
        "Concordo que a Mooduo use estes dados para falar comigo. "
        f'Li a <a href="/privacidade">Política de privacidade</a>. ({_e(dados.aceite)}).</label>'
        f'<p><button class="botao" type="submit">{botao}</button></p>'
        "</form></div></section>")


_BLOCOS = {"formulario": _bloco_formulario, "hero": _bloco_hero, "texto": _bloco_texto, "cards": _bloco_cards, "ramos": _bloco_ramos,
           "planos": _bloco_planos, "contato": _bloco_contato, "chamada": _bloco_chamada,
           "documento": _bloco_documento, "imagem": _bloco_imagem, "diferenciais": _bloco_diferenciais,
           "galeria": _bloco_galeria, "catalogo_modulos": _bloco_catalogo, "integracoes": _bloco_integracoes}


def _corpo(pagina: dict, dados: DadosSite) -> str:
    partes = []
    blocos = pagina.get("blocos") or []
    inicio = 0
    if (pagina.get("caminho") == "/" and len(blocos) >= 2
            and blocos[0].get("tipo") == "hero" and blocos[1].get("tipo") == "imagem"):
        props = blocos[0].get("props") or {}
        img = blocos[1].get("props") or {}
        figura = _figura(img.get("imagem") or "", img.get("legenda") or "", dados,
                         "figura hero-figura", destaque=True)
        if figura and props.get("titulo"):
            partes.append(_bloco_hero(props, dados, figura))
            inicio = 2
    indice = _indice_modulos(dados) if pagina.get("caminho") == "/" else ""
    if indice and inicio:
        partes.append(_destaques_modulos(indice))
    for pos, bloco in enumerate(blocos[inicio:]):
        tipo = bloco.get("tipo")
        props = bloco.get("props") or {}
        render = _BLOCOS.get(tipo)
        if pagina.get("caminho") == "/solucoes" and tipo == "cards" and props.get("titulo") == _TITULO_FLUXO_SOLUCOES:
            render = _bloco_fluxo_solucoes
        if render:
            partes.append(render(props, dados))
        if indice and not inicio and pos == 0:
            partes.append(_destaques_modulos(indice))
    return "".join(partes)


# ----------------------------------------------------------------------------- casca (cabeçalho, rodapé)
def _menu(dados: DadosSite, atual: str) -> str:
    itens = []
    for p in sorted(dados.paginas, key=lambda x: (x.get("ordem", 10), x["nome"])):
        if p.get("no_menu"):
            continue
        marca = ' aria-current="page"' if p["caminho"] == atual else ""
        itens.append(f'<a href="{_e(p["caminho"])}"{marca}>{_e(p["nome"])}</a>')
    indice = _indice_modulos(dados)
    if indice:
        marca = ' aria-current="true"' if atual.startswith("/modulos/") else ""
        itens.append(f'<a href="{_e(indice)}"{marca}>Módulos</a>')
    return "".join(itens)


def _rodape(dados: DadosSite) -> str:
    emp, d = dados.empresa, dados.dados
    contatos = []
    if d.get("whatsapp"):
        contatos.append(f'<a href="{_e(_whatsapp_link(d["whatsapp"]))}">WhatsApp {_e(d["whatsapp"])}</a>')
    if d.get("email_publico"):
        contatos.append(f'<a href="mailto:{_e(d["email_publico"])}">{_e(d["email_publico"])}</a>')
    if emp.get("municipio"):
        contatos.append(f'{_e(emp.get("municipio"))}/{_e(emp.get("uf"))}')
    if d.get("link_entrar"):
        contatos.append(f'<a href="{_e(d["link_entrar"])}">Entrar no sistema</a>')
    paginas = "".join(f'<a href="{_e(p["caminho"])}">{_e(p["nome"])}</a>'
                      for p in sorted(dados.paginas, key=lambda x: (x.get("ordem", 10), x["nome"])) if not p.get("sem_rodape"))
    enc = ""
    if d.get("encarregado_nome") and d.get("encarregado_email"):
        enc = (f'<p>Encarregado de dados: {_e(d["encarregado_nome"])} · '
               f'<a href="mailto:{_e(d["encarregado_email"])}">{_e(d["encarregado_email"])}</a></p>')
    ano = date.today().year
    return ('<footer class="rodape"><div class="contenedor rodape-grade">'
            f'<div><p class="marca-rodape">{_e(_nome_empresa(dados))}</p>'
            f'<p>{_e(emp.get("report_slogan"))}</p></div>'
            f'<div><p class="titulo-rodape">Contato</p><p>{" · ".join(contatos)}</p>{enc}</div>'
            f'<div><p class="titulo-rodape">Páginas</p><nav class="links-rodape">{paginas}</nav></div>'
            f'</div><p class="legal">© {ano} {_e(emp.get("razao_social"))} · CNPJ '
            f'{_cnpj_formatado(emp.get("cnpj"))}</p></footer>')


# Símbolo da marca (brand book §05): quadrado cheio à esquerda e vazado à direita. Logo provisório, até o arquivo oficial.
_SIMBOLO_MARCA = ('<svg class="marca-simbolo" viewBox="0 0 54 28" aria-hidden="true" focusable="false">'
                  '<rect x="0" y="2" width="24" height="24" rx="6" fill="currentColor"/>'
                  '<rect x="32" y="4" width="20" height="20" rx="4.5" fill="none" stroke="currentColor" stroke-width="4"/></svg>')


def _casca(dados: DadosSite, *, titulo: str, descricao: str, atual: str, corpo: str, css_base: str) -> str:
    demo = ('<a class="botao" href="/teste">Testar grátis por 3 dias</a>'
            if dados.dados.get("trial_cta") is True else
            '<a class="botao" href="/contato">Ver a demonstração</a>')
    desc = f'<meta name="description" content="{_e(descricao)}">' if descricao else ""
    menu = _menu(dados, atual)
    css_cloud = f'<link rel="stylesheet" href="{css_base}/cloud-site.css">' if dados.cloud else ""
    script_cloud = f'<script defer src="{css_base}/cloud-intake.js"></script>' if dados.cloud else ""
    classe_topo = "topo topo-cloud" if dados.cloud else "topo"
    return (
        "<!DOCTYPE html>\n<html lang=\"pt-BR\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{_e(titulo)}</title>{desc}"
        f'<link rel="stylesheet" href="{css_base}/tema.css"><link rel="stylesheet" href="{css_base}/site.css">'
        f"{css_cloud}{script_cloud}</head><body>"
        '<a class="pular-conteudo" href="#conteudo">Ir para o conteúdo</a>'
        f'<header class="{classe_topo}"><div class="contenedor topo-linha">'
        f'<a class="marca" href="/">{_SIMBOLO_MARCA}<span>{_e(_nome_empresa(dados))}</span></a>'
        f'<nav class="navegacao-desktop" aria-label="Principal">{menu}{demo}</nav>'
        '<details class="navegacao-mobile"><summary>Menu</summary>'
        f'<nav aria-label="Principal">{menu}{demo}</nav></details></div></header>'
        f'<main id="conteudo">{corpo}</main>{_rodape(dados)}</body></html>\n'
    )


def renderizar_pagina(dados: DadosSite, pagina: dict, *, css_base: str = "") -> str:
    """HTML de uma página. ``css_base`` vazio no snapshot; na prévia do sistema, o caminho das folhas de estilo."""
    if dados.cloud and pagina.get("cloud_pagina"):
        from .cloud_paginas import render_pagina

        return render_pagina(dados, pagina, css_base=css_base)
    titulo = pagina.get("titulo_seo") or pagina.get("nome") or ""
    completo = f"{titulo} · {_nome_empresa(dados)}" if _nome_empresa(dados) else titulo
    return _casca(dados, titulo=completo, descricao=pagina.get("descricao_seo") or "",
                  atual=pagina.get("caminho", ""), corpo=_corpo(pagina, dados), css_base=css_base)


def _404(dados: DadosSite) -> str:
    corpo = ('<section class="hero"><div class="contenedor"><h1>Página não encontrada</h1>'
             '<p class="lead">O endereço pode estar errado ou a página mudou de lugar.</p>'
             '<p><a class="botao" href="/">Ir para o início</a></p></div></section>')
    return _casca(dados, titulo="Página não encontrada", descricao="", atual="", corpo=corpo, css_base="")


def renderizar(dados: DadosSite, *, url_base: str) -> dict[str, str | bytes]:
    """Todas as páginas e arquivos do snapshot. ``url_base`` (ex.: https://mooduo.com.br) só vai ao sitemap e ao robots."""
    base = url_base.rstrip("/")
    arquivos: dict[str, str | bytes] = {}
    rotas = []
    for pagina in sorted(dados.paginas, key=lambda x: (x.get("ordem", 10), x["nome"])):
        arquivos[_arquivo(pagina)] = renderizar_pagina(dados, pagina)
        rotas.append(pagina["caminho"])
    indice = _indice_modulos(dados)
    if indice:
        for codigo in _MODULOS_POR_ID:
            rota = _destino_modulo(codigo)
            arquivos[f"{rota[1:]}.html"] = _pagina_modulo(dados, codigo, indice)
            rotas.append(rota)
    if dados.cloud:
        for nome in ("cloud-site.css", "cloud-intake.js"):
            arquivos[nome] = (ESTATICOS_DIR / nome).read_bytes()
    arquivos["404.html"] = _404(dados)
    arquivos["tema.css"] = tema_css(dados.tema)
    urls = "".join(f"<url><loc>{_e(base + r)}</loc></url>" for r in rotas)
    arquivos["sitemap.xml"] = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                               f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n')
    arquivos["robots.txt"] = f"User-agent: *\nAllow: /\n\nSitemap: {base}/sitemap.xml\n"
    for nome in FONTES_ARQUIVOS:
        arquivos[f"fontes/{nome}"] = (ESTATICOS_DIR / "fontes" / nome).read_bytes()
    for iid, (extensao, conteudo) in dados.imagens.items():         # bytes: a publicação grava como está
        arquivos[f"img/{iid}.{_EXTENSAO_SRC[extensao]}"] = conteudo
    return arquivos
