"""Árvore de blocos do site. O cliente só grava tipos e propriedades desta lista."""

from __future__ import annotations

import re
import uuid

from mooduo.uuid7 import uuid7

from .servico_erro import SiteErro

TIPOS = ("secao", "grade", "texto", "imagem", "botao", "divisor", "formulario", "video", "banner", "vitrine",
         "destaques", "depoimentos", "galeria", "servicos", "contato", "whatsapp")
COM_FILHOS = {"secao", "grade"}
ESPACOS = ("s", "m", "l")
BORDAS = ("nenhuma", "fina", "card")
FUNDOS = ("fundo", "superficie", "primaria", "secundaria", "texto")
FONTES = ("Inter", "system-ui")
# Fontes que saíram do editor (serifa fora do padrão Mooduo): o site gravado com elas passa a usar Inter.
FONTES_ANTIGAS = {"Georgia": "Inter"}
RAIOS = ("0", "8px", "16px")
ESTILOS_TEXTO = ("corpo", "titulo", "destaque")
ESTILOS_BANNER = ("cheio", "dividido", "centro")
ESTILOS_VITRINE = ("cards", "lista")
ESTILOS_DESTAQUES = ("lista", "passos")
MODOS_FORM = ("contato", "agendamento", "orcamento", "reserva")
# "empresa": primária e secundária vêm de Configurações › Layout de documentos (report_cor_primaria/secundaria).
PALETA_EMPRESA = "empresa"
PALETAS = {
    "mata": {"primaria": "#0B6B57", "secundaria": "#245C9A", "superficie": "#F3F7F5", "texto": "#1C2421", "fundo": "#FFFFFF"},
    "noite": {"primaria": "#2F5BD3", "secundaria": "#0B6B57", "superficie": "#EEF1F8", "texto": "#1A1D27", "fundo": "#FFFFFF"},
}
# Paletas que saíram do editor ("barro": terracota e creme, fora do padrão Mooduo). O site que ainda tiver
# uma delas gravada passa para a paleta indicada, e as cores-padrão antigas não contam como personalização.
PALETAS_ANTIGAS = {
    "barro": ("mata", {"primaria": "#8C4A2F", "secundaria": "#C48A2C", "superficie": "#F8F3EE", "texto": "#2A211C",
                       "fundo": "#FFFCF8"}),
}
CORES = ("primaria", "secundaria", "superficie", "texto", "fundo")
_PADROES = {chave: {p[chave].lower() for p in [*PALETAS.values(), *(c for _, c in PALETAS_ANTIGAS.values())]}
            for chave in CORES}
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_YT = re.compile(r"(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/)([A-Za-z0-9_-]{6,})")
_VIMEO = re.compile(r"vimeo\.com/(\d+)")
_ANCORA = re.compile(r"^#[a-z][a-z0-9-]{0,40}$")
LIMITE_NOS = 200
PROFUNDIDADE = 8


def paleta(codigo: str) -> dict:
    return dict(PALETAS.get(codigo) or PALETAS["mata"])


def _whatsapp(valor) -> str:
    digitos = re.sub(r"\D", "", str(valor or ""))
    if not digitos:
        return ""
    if len(digitos) in (10, 11):            # DDD + número: completa com o 55 do Brasil
        digitos = "55" + digitos
    if not 12 <= len(digitos) <= 13:
        raise SiteErro("O WhatsApp precisa ter DDD e número, como (11) 98888-7777.")
    return digitos


def tema_limpo(dados: dict | None, *, base: str = PALETA_EMPRESA) -> dict:
    """Tema do site. Com a paleta "empresa", primária e secundária são lidas da empresa na hora de mostrar
    (ver ``site_web._css``); as cores gravadas aqui ficam como reserva para quando a empresa não tiver cor."""
    bruto = dados or {}
    codigo = str(bruto.get("paleta") or base)
    if codigo in PALETAS_ANTIGAS:
        codigo = PALETAS_ANTIGAS[codigo][0]
    if codigo != PALETA_EMPRESA and codigo not in PALETAS:
        codigo = PALETA_EMPRESA
    cores = paleta("mata" if codigo == PALETA_EMPRESA else codigo)
    for chave in CORES:
        cor = str(bruto.get(chave) or "").strip()
        if cor:
            if not _HEX.match(cor):
                raise SiteErro("Use uma cor no formato #RRGGBB.")
            # A cor que é só o padrão de alguma paleta (a anterior, que veio no formulário ou no tema gravado)
            # não é personalização: trocar a paleta tem de trocar essa cor também.
            if cor.lower() in _PADROES[chave]:
                continue
            cores[chave] = cor.lower()
    cores = {k: v.lower() for k, v in cores.items()}
    fonte = str(bruto.get("fonte") or "Inter")
    fonte = FONTES_ANTIGAS.get(fonte, fonte)
    if fonte not in FONTES:
        raise SiteErro("Escolha uma das fontes do site.")
    raio = str(bruto.get("raio") or "8px")
    if raio not in RAIOS:
        raise SiteErro("Escolha um arredondamento da lista.")
    return {**cores, "paleta": codigo, "fonte": fonte, "raio": raio, "whatsapp": _whatsapp(bruto.get("whatsapp"))}


def _texto(valor, limite: int) -> str:
    limpo = re.sub(r"<[^>]*>", "", str(valor or ""))
    limpo = limpo.replace("\x00", "").strip()
    if len(limpo) > limite:
        raise SiteErro(f"O texto passou de {limite} caracteres.")
    return limpo


def _url(valor: str) -> str:
    url = (valor or "").strip()
    if not url:
        return ""
    baixo = url.lower()
    if baixo.startswith("javascript:") or baixo.startswith("data:"):
        raise SiteErro("Esse endereço não pode entrar no site.")
    if _ANCORA.match(baixo):                 # âncora na mesma página, como #orcamento
        return baixo
    if url.startswith("/") and not url.startswith("//"):
        return url[:300]
    if baixo.startswith(("https://", "http://", "mailto:", "tel:")):
        return url[:300]
    raise SiteErro("O endereço precisa começar com https:// ou ser um caminho do site, como /contato.")


def _escolha(valor, opcoes: tuple, padrao: str, erro: str) -> str:
    v = str(valor or padrao)
    if v not in opcoes:
        raise SiteErro(erro)
    return v


def _lista(valor, campos: dict, maximo: int, nome: str) -> list[dict]:
    """Lista de itens simples (só texto). ``campos`` = {chave: limite de caracteres}."""
    if valor in (None, ""):
        return []
    if not isinstance(valor, list):
        raise SiteErro(f"Os itens de {nome} precisam ser uma lista.")
    if len(valor) > maximo:
        raise SiteErro(f"{nome.capitalize()} aceita no máximo {maximo} itens.")
    saida = []
    for item in valor:
        if not isinstance(item, dict):
            raise SiteErro(f"Um item de {nome} veio incompleto.")
        limpo = {k: _texto(item.get(k), lim) for k, lim in campos.items()}
        if any(limpo.values()):
            saida.append(limpo)
    return saida


def embed_video(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    yt = _YT.search(url)
    if yt and "youtube.com" in url or (yt and "youtu.be" in url):
        return "https://www.youtube.com/embed/" + yt.group(1)
    vm = _VIMEO.search(url)
    if vm:
        return "https://player.vimeo.com/video/" + vm.group(1)
    raise SiteErro("O vídeo precisa ser um endereço do YouTube ou do Vimeo.")


def _midia(env, site_id, valor) -> str:
    if not valor:
        return ""
    try:
        mid = uuid.UUID(str(valor))
    except (ValueError, TypeError, AttributeError):
        raise SiteErro("A imagem escolhida não vale.") from None
    achou = env["site.midia"].browse([mid])
    if not achou or achou.site_id != site_id:
        raise SiteErro("Essa imagem não está neste site.")
    return str(mid)


def _props(env, site_id, tipo: str, props: dict) -> dict:
    props = props if isinstance(props, dict) else {}
    if tipo == "texto":
        return {"texto": _texto(props.get("texto"), 5000),
                "estilo": _escolha(props.get("estilo"), ESTILOS_TEXTO, "corpo", "Estilo de texto desconhecido.")}
    if tipo == "imagem":
        return {"midia_id": _midia(env, site_id, props.get("midia_id")), "alt": _texto(props.get("alt"), 180)}
    if tipo == "botao":
        return {"rotulo": _texto(props.get("rotulo"), 80), "url": _url(str(props.get("url") or ""))}
    if tipo == "grade":
        try:
            colunas = int(props.get("colunas") or 2)
        except (TypeError, ValueError):
            raise SiteErro("A quantidade de colunas precisa ser um número.") from None
        if colunas not in (1, 2, 3, 4):
            raise SiteErro("A grade tem de 1 a 4 colunas.")
        return {"colunas": colunas}
    if tipo == "secao":
        fundo = str(props.get("fundo") or "fundo")
        if _HEX.match(fundo):
            fundo = fundo.lower()
        elif fundo not in FUNDOS:
            raise SiteErro("Escolha um fundo da lista ou uma cor #RRGGBB.")
        espaco = str(props.get("espaco") or "m")
        borda = str(props.get("borda") or "nenhuma")
        if espaco not in ESPACOS or borda not in BORDAS:
            raise SiteErro("Espaço e borda precisam ser uma das opções do site.")
        return {"fundo": fundo, "espaco": espaco, "borda": borda}
    if tipo == "banner":
        return {"titulo": _texto(props.get("titulo"), 120), "subtitulo": _texto(props.get("subtitulo"), 240),
                "midia_id": _midia(env, site_id, props.get("midia_id")),
                "estilo": _escolha(props.get("estilo"), ESTILOS_BANNER, "cheio", "Estilo de banner desconhecido."),
                "selo": _texto(props.get("selo"), 60),
                "botao": _texto(props.get("botao"), 40), "url": _url(str(props.get("url") or "")),
                "botao2": _texto(props.get("botao2"), 40), "url2": _url(str(props.get("url2") or ""))}
    if tipo == "formulario":
        opcoes = props.get("opcoes") or []
        if not isinstance(opcoes, list) or len(opcoes) > 20:
            raise SiteErro("O formulário aceita até 20 opções.")
        return {"titulo": _texto(props.get("titulo") or "Fale conosco", 120),
                "botao": _texto(props.get("botao") or "Enviar", 40),
                "texto": _texto(props.get("texto"), 240),
                "modo": _escolha(props.get("modo"), MODOS_FORM, "contato", "Tipo de formulário desconhecido."),
                "opcoes": [o for o in (_texto(x, 80) for x in opcoes) if o]}
    if tipo == "video":
        url = str(props.get("url") or "").strip()
        if url:
            embed_video(url)
        return {"url": url[:300]}
    if tipo == "vitrine":
        fonte = str(props.get("fonte") or "catalogo.produto")
        if fonte not in ("catalogo.produto", "rest.item"):
            raise SiteErro("A vitrine mostra produtos do catálogo ou itens do cardápio.")
        try:
            limite = int(props.get("limite") or 8)
        except (TypeError, ValueError):
            raise SiteErro("A quantidade da vitrine precisa ser um número.") from None
        if not 1 <= limite <= 24:
            raise SiteErro("A vitrine mostra de 1 a 24 itens.")
        return {"titulo": _texto(props.get("titulo"), 120), "fonte": fonte, "limite": limite,
                "estilo": _escolha(props.get("estilo"), ESTILOS_VITRINE, "cards", "Estilo de vitrine desconhecido.")}
    if tipo == "destaques":
        return {"titulo": _texto(props.get("titulo"), 120),
                "estilo": _escolha(props.get("estilo"), ESTILOS_DESTAQUES, "lista", "Estilo de destaques desconhecido."),
                "itens": _lista(props.get("itens"), {"titulo": 80, "texto": 300}, 8, "destaques")}
    if tipo == "depoimentos":
        return {"titulo": _texto(props.get("titulo"), 120),
                "itens": _lista(props.get("itens"), {"texto": 500, "autor": 80, "detalhe": 80}, 12, "depoimentos")}
    if tipo == "servicos":
        return {"titulo": _texto(props.get("titulo"), 120),
                "botao": _texto(props.get("botao"), 40), "url": _url(str(props.get("url") or "")),
                "itens": _lista(props.get("itens"), {"nome": 80, "descricao": 240, "preco": 40, "duracao": 40},
                                30, "serviços")}
    if tipo == "galeria":
        itens = props.get("itens") or []
        if not isinstance(itens, list) or len(itens) > 24:
            raise SiteErro("A galeria aceita até 24 fotos.")
        try:
            colunas = int(props.get("colunas") or 3)
        except (TypeError, ValueError):
            raise SiteErro("A quantidade de colunas precisa ser um número.") from None
        if colunas not in (2, 3, 4):
            raise SiteErro("A galeria tem de 2 a 4 colunas.")
        saida = []
        for item in itens:
            if not isinstance(item, dict):
                raise SiteErro("Uma foto da galeria veio incompleta.")
            saida.append({"midia_id": _midia(env, site_id, item.get("midia_id")),
                          "legenda": _texto(item.get("legenda"), 120)})
        return {"titulo": _texto(props.get("titulo"), 120), "colunas": colunas, "itens": saida}
    if tipo == "contato":
        return {"titulo": _texto(props.get("titulo"), 120), "horario": _texto(props.get("horario"), 300)}
    if tipo == "whatsapp":
        return {"titulo": _texto(props.get("titulo"), 120), "texto": _texto(props.get("texto"), 240),
                "rotulo": _texto(props.get("rotulo") or "Falar no WhatsApp", 40),
                "mensagem": _texto(props.get("mensagem"), 200),
                "estilo": _escolha(props.get("estilo"), ("faixa", "botao"), "faixa", "Estilo de WhatsApp desconhecido.")}
    if tipo == "divisor":
        return {}
    raise SiteErro("Esse bloco não existe no site.")


def validar_arvore(env, site_id, nos) -> list:
    """Devolve a árvore só com o que o renderizador conhece."""
    if not isinstance(nos, list):
        raise SiteErro("A página precisa ser uma lista de blocos.")
    vistos: set[str] = set()

    def um(no: dict, profundidade: int) -> dict:
        if profundidade > PROFUNDIDADE:
            raise SiteErro("A página ficou fundo demais. Coloque o bloco mais para fora.")
        if not isinstance(no, dict):
            raise SiteErro("Um dos blocos veio incompleto.")
        tipo = str(no.get("tipo") or "")
        if tipo not in TIPOS:
            raise SiteErro("Esse bloco não existe no site.")
        bruto = str(no.get("id") or "")
        if bruto:
            try:
                uuid.UUID(bruto)
            except ValueError:
                raise SiteErro("Um bloco está com identificador inválido.") from None
            ident = bruto
        else:
            ident = str(uuid7())
        if ident in vistos:
            raise SiteErro("Dois blocos vieram com o mesmo identificador.")
        vistos.add(ident)
        filhos = no.get("filhos") or []
        if not isinstance(filhos, list):
            raise SiteErro("Os blocos de dentro de uma seção precisam ser uma lista.")
        if tipo not in COM_FILHOS and filhos:
            raise SiteErro("Esse bloco não aceita outros dentro dele.")
        if len(vistos) > LIMITE_NOS:
            raise SiteErro("A página passou de 200 blocos.")
        return {"id": ident, "tipo": tipo, "props": _props(env, site_id, tipo, no.get("props") or {}),
                "filhos": [um(f, profundidade + 1) for f in filhos]}

    return [um(n, 1) for n in nos]
