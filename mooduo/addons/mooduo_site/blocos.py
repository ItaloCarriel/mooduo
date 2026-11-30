"""Biblioteca fechada de blocos do site: 9 tipos, cada um com campos validados no servidor. Não existe HTML livre.

Cada campo tem um tipo (texto, longo, link, imagem, escolha, inteiro, cartoes, galeria). O que chega do formulário é
limpo aqui: tags removidas, caracteres de controle fora, tamanho máximo, link só para http(s) ou página do próprio site.
A saída é escapada de novo no template (Jinja), então nenhum texto do cliente vira HTML.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

TAG_RE = re.compile(r"<[^>]*>")
CONTROLE_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
URL_RE = re.compile(r"^https?://[^\s<>\"']+$", re.IGNORECASE)
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

RESERVADOS = {"imagem", "logo", "enviar", "sitemap-xml", "robots-txt", "previa"}   # endereços que o sistema usa em /s/...
COLUNAS_MAX = 4
GALERIA_MAX = 12
CARTOES_MIN, CARTOES_MAX = 2, 4


@dataclass(frozen=True)
class Campo:
    nome: str
    rotulo: str
    tipo: str
    obrigatorio: bool = False
    max: int = 120            # tamanho máximo do texto; para "inteiro", o valor máximo
    opcoes: tuple = ()
    min_itens: int = 0
    max_itens: int = 0


TIPOS: dict[str, tuple[str, tuple[Campo, ...]]] = {
    "cabecalho": ("Cabeçalho", (
        Campo("titulo", "Título", "texto", True, 120),
        Campo("subtitulo", "Subtítulo", "longo", False, 240),
        Campo("botao_texto", "Texto do botão", "texto", False, 40),
        Campo("botao_link", "Link do botão", "link", False, 300),
        Campo("imagem", "Imagem de fundo", "imagem"),
    )),
    "texto": ("Texto", (
        Campo("titulo", "Título", "texto", False, 120),
        Campo("texto", "Texto", "longo", True, 3000),
    )),
    "imagem_texto": ("Imagem com texto", (
        Campo("imagem", "Imagem", "imagem"),
        Campo("titulo", "Título", "texto", False, 120),
        Campo("texto", "Texto", "longo", True, 2000),
        Campo("posicao", "Imagem à", "escolha", False, 0, ("esquerda", "direita")),
    )),
    "galeria": ("Galeria", (
        Campo("titulo", "Título", "texto", False, 120),
        Campo("itens", "Imagens", "galeria", False, max_itens=GALERIA_MAX),
    )),
    "cards": ("Cards", (
        Campo("titulo", "Título", "texto", False, 120),
        Campo("itens", "Cards", "cartoes", True, min_itens=CARTOES_MIN, max_itens=CARTOES_MAX),
    )),
    "produtos": ("Produtos", (
        Campo("titulo", "Título", "texto", False, 120),
        Campo("quantidade", "Quantidade de produtos", "inteiro", False, 24),
    )),
    "contato": ("Contato", (
        Campo("titulo", "Título", "texto", False, 120),
        Campo("texto", "Texto de apoio", "longo", False, 500),
        Campo("sucesso", "Mensagem depois do envio", "longo", False, 300),
    )),
    "mapa_contato": ("Mapa e contato", (
        Campo("titulo", "Título", "texto", False, 120),
        Campo("horario", "Horário de atendimento", "longo", False, 300),
        Campo("mostrar_mapa", "Mostrar mapa", "escolha", False, 0, ("sim", "nao")),
    )),
    "rodape": ("Rodapé", (
        Campo("texto", "Texto de direitos", "texto", False, 200),
        Campo("instagram", "Instagram (link)", "link", False, 300),
        Campo("facebook", "Facebook (link)", "link", False, 300),
        Campo("whatsapp", "WhatsApp (só números, com DDD)", "texto", False, 20),
    )),
}
ROTULOS = {t: rotulo for t, (rotulo, _c) in TIPOS.items()}


def campos(tipo: str) -> tuple[Campo, ...]:
    if tipo not in TIPOS:
        raise ValueError("Tipo de bloco desconhecido.")
    return TIPOS[tipo][1]


def limpar_texto(valor, rotulo: str, maximo: int, multilinha: bool = False, obrigatorio: bool = False) -> str:
    """Texto puro: sem tags, sem caracteres de controle, tamanho limitado. Quebras de linha só se o campo for longo."""
    txt = str(valor or "")
    txt = TAG_RE.sub("", txt)
    txt = CONTROLE_RE.sub("", txt).replace("\r", "")
    if multilinha:
        txt = "\n".join(re.sub(r"[ \t]+", " ", linha).strip() for linha in txt.split("\n")).strip()
    else:
        txt = re.sub(r"\s+", " ", txt).strip()
    if obrigatorio and not txt:
        raise ValueError(f"Preencha o campo {rotulo.lower()}.")
    if len(txt) > maximo:
        raise ValueError(f"{rotulo}: use no máximo {maximo} caracteres.")
    return txt


def validar_link(valor, rotulo: str = "Link") -> str:
    """Vazio, âncora (#seção), endereço de página do próprio site (slug) ou http(s). Qualquer outra coisa é recusada."""
    txt = str(valor or "").strip()
    if not txt:
        return ""
    if len(txt) > 300:
        raise ValueError(f"{rotulo}: endereço grande demais.")
    if txt.startswith("#") and SLUG_RE.match(txt[1:]):
        return txt
    if SLUG_RE.match(txt):
        return txt
    if URL_RE.match(txt):
        return txt
    raise ValueError(f"{rotulo}: use https://… ou o endereço de uma página do site (ex.: contato).")


def validar_cor(valor, padrao: str) -> str:
    txt = str(valor or "").strip()
    return txt if HEX_RE.match(txt) else padrao


def validar_colunas(valor) -> int:
    try:
        n = int(valor)
    except (TypeError, ValueError):
        raise ValueError("Colunas: informe um número de 1 a 4.") from None
    if not 1 <= n <= COLUNAS_MAX:
        raise ValueError("Colunas: informe um número de 1 a 4.")
    return n


def validar_uuid(valor) -> str:
    txt = str(valor or "").strip().lower()
    if not UUID_RE.match(txt):
        raise ValueError("Imagem inválida.")
    return txt


def _valor_campo(c: Campo, dados: dict):
    if c.tipo == "texto":
        return limpar_texto(dados.get(c.nome), c.rotulo, c.max, obrigatorio=c.obrigatorio)
    if c.tipo == "longo":
        return limpar_texto(dados.get(c.nome), c.rotulo, c.max, multilinha=True, obrigatorio=c.obrigatorio)
    if c.tipo == "link":
        return validar_link(dados.get(c.nome), c.rotulo)
    if c.tipo == "imagem":
        bruto = str(dados.get(c.nome) or "").strip()
        return validar_uuid(bruto) if bruto else ""
    if c.tipo == "escolha":
        bruto = str(dados.get(c.nome) or "").strip()
        if not bruto:
            return c.opcoes[0]
        if bruto not in c.opcoes:
            raise ValueError(f"{c.rotulo}: escolha uma das opções.")
        return bruto
    if c.tipo == "inteiro":
        bruto = dados.get(c.nome)
        if bruto in (None, ""):
            return c.max
        try:
            n = int(bruto)
        except (TypeError, ValueError):
            raise ValueError(f"{c.rotulo}: informe um número.") from None
        if not 1 <= n <= c.max:
            raise ValueError(f"{c.rotulo}: informe de 1 a {c.max}.")
        return n
    if c.tipo == "cartoes":
        itens = []
        for it in dados.get(c.nome) or []:
            titulo = limpar_texto(it.get("titulo"), "Título do card", 60)
            texto = limpar_texto(it.get("texto"), "Texto do card", 200, multilinha=True)
            icone = limpar_texto(it.get("icone"), "Ícone do card", 4)
            if not titulo and not texto and not icone:
                continue                     # linha em branco no formulário: ignorada
            if not titulo:
                raise ValueError("Cada card precisa de título.")
            itens.append({"icone": icone, "titulo": titulo, "texto": texto})
        if not (c.min_itens <= len(itens) <= c.max_itens):
            raise ValueError(f"Cards: informe de {c.min_itens} a {c.max_itens} cards.")
        return itens
    if c.tipo == "galeria":
        itens = []
        for it in dados.get(c.nome) or []:
            imagem = validar_uuid(it.get("imagem"))
            itens.append({"imagem": imagem, "legenda": limpar_texto(it.get("legenda"), "Legenda", 120)})
        if len(itens) > c.max_itens:
            raise ValueError(f"Galeria: no máximo {c.max_itens} imagens.")
        return itens
    raise ValueError("Campo desconhecido.")


def validar_conteudo(tipo: str, dados: dict) -> dict:
    """Devolve só os campos do tipo, já limpos. Campo desconhecido no formulário é ignorado (não entra no banco)."""
    dados = dados or {}
    return {c.nome: _valor_campo(c, dados) for c in campos(tipo)}


def validar_bloco(tipo: str, colunas, dados: dict) -> tuple[int, dict]:
    if tipo not in TIPOS:
        raise ValueError("Tipo de bloco desconhecido.")
    return validar_colunas(colunas), validar_conteudo(tipo, dados)


def slugify(texto: str, padrao: str = "pagina") -> str:
    base = unicodedata.normalize("NFKD", str(texto or ""))
    base = "".join(c for c in base if not unicodedata.combining(c)).lower()
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")
    base = base[:60].strip("-")
    return base or padrao
