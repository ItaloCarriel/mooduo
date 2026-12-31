"""Validação de tipos de conteúdo. Nenhum URL é buscado pelo servidor."""

from __future__ import annotations

import io
import re
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlsplit

from PIL import Image, ImageOps

MAX_ARQUIVO = 5 * 1024 * 1024
MAX_CAPA = 4 * 1024 * 1024
MAX_TEXTO = 100_000
TIPOS = {
    "artigo": "Artigo",
    "imagem": "Imagem",
    "pdf": "Documento PDF",
    "video_url": "Vídeo por URL",
    "video_arquivo": "Arquivo de vídeo",
}
NIVEIS = {"basico": "Básico", "intermediario": "Intermediário", "avancado": "Avançado"}
MODALIDADES = {"online": "On-line", "presencial": "Presencial", "hibrido": "Híbrido"}
VISIBILIDADES = {"publico": "Público", "restrito": "Restrito", "link": "Por link", "turma": "Por turma"}
INSCRICOES = {
    "manual": "Manual",
    "convite": "Por convite",
    "auto": "Autoinscrição",
    "link": "Por link",
    "turma": "Por turma",
}
CONCLUSOES = {"obrigatorias": "Lições obrigatórias", "todas": "Todas as lições", "avaliacao": "Lições e avaliação"}


class Erro(ValueError):
    """Mensagem de validação mostrada ao operador."""


def texto(v, rotulo, maximo, obrigatorio=False):
    v = str(v or "").strip()
    if obrigatorio and not v:
        raise Erro(f"Informe {rotulo}.")
    if len(v) > maximo or "\x00" in v:
        raise Erro(f"{rotulo.capitalize()}: máximo de {maximo} caracteres válidos.")
    return v


def inteiro(v, rotulo, maximo, minimo=0):
    try:
        n = int(str(v))
    except (TypeError, ValueError) as exc:
        raise Erro(f"Informe um número inteiro para {rotulo}.") from exc
    if not minimo <= n <= maximo:
        raise Erro(f"{rotulo.capitalize()}: informe um valor entre {minimo} e {maximo}.")
    return n


def escolha(v, rotulo, opcoes):
    if v not in opcoes:
        raise Erro(f"Selecione uma opção válida para {rotulo}.")
    return v


class _Artigo(HTMLParser):
    """Apenas marcações editoriais, sem atributos, URLs, embeds ou CSS."""

    TAGS = {"p", "br", "h2", "h3", "h4", "strong", "b", "em", "i", "ul", "ol", "li", "blockquote", "code", "pre"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.partes = []
        self.abertas = []
        self.textos = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.TAGS:
            return
        self.partes.append(f"<{tag}>")
        if tag != "br":
            self.abertas.append(tag)

    def handle_endtag(self, tag):
        if tag in self.abertas:
            while self.abertas:
                final = self.abertas.pop()
                self.partes.append(f"</{final}>")
                if final == tag:
                    break

    def handle_data(self, data):
        self.partes.append(escape(data))
        self.textos.append(data)

    def finalizar(self):
        self.close()
        self.partes.extend(f"</{tag}>" for tag in reversed(self.abertas))
        if not "".join(self.textos).strip():
            raise Erro("Informe o conteúdo do artigo.")
        html = "".join(self.partes)
        if len(html) > MAX_TEXTO:
            raise Erro("O artigo formatado é muito longo. Divida-o em duas lições.")
        return html


def artigo(valor):
    parser = _Artigo()
    parser.feed(texto(valor, "conteúdo do artigo", MAX_TEXTO, True))
    return parser.finalizar()


def video_url(valor):
    valor = texto(valor, "URL do vídeo", 2048, True)
    if re.search(r"[\x00-\x20\\]", valor):
        raise Erro("Informe uma URL HTTPS válida do YouTube ou Vimeo.")
    try:
        url = urlsplit(valor)
        porta = url.port
    except ValueError as exc:
        raise Erro("Informe uma URL HTTPS válida do YouTube ou Vimeo.") from exc
    hosts = {"www.youtube.com", "youtube.com", "youtu.be", "www.vimeo.com", "vimeo.com", "player.vimeo.com"}
    if url.scheme != "https" or url.hostname not in hosts or url.username or url.password or porta not in (None, 443):
        raise Erro("Use um endereço HTTPS do YouTube ou Vimeo, sem credenciais.")
    if url.path in ("", "/"):
        raise Erro("Informe o endereço de um vídeo, não o endereço inicial da plataforma.")
    return valor


def imagem(dados, *, capa=False):
    limite = MAX_CAPA if capa else MAX_ARQUIVO
    if not 0 < len(dados) <= limite:
        raise Erro("Imagem vazia ou maior que o limite de envio.")
    try:
        with Image.open(io.BytesIO(dados)) as img:
            if img.format not in ("JPEG", "PNG", "WEBP") or img.width * img.height > 16_000_000:
                raise Erro("Use uma imagem JPG, PNG ou WEBP de até 16 megapixels.")
            img = ImageOps.exif_transpose(img)
            img.thumbnail((1600, 1600))
            rgba = img.convert("RGBA")
            fundo = Image.new("RGB", rgba.size, "white")
            fundo.paste(rgba, mask=rgba.getchannel("A"))
            out = io.BytesIO()
            fundo.save(out, format="JPEG", quality=86, optimize=True)
            resultado = out.getvalue()
    except (OSError, Image.DecompressionBombError, ValueError) as exc:
        if isinstance(exc, Erro):
            raise
        raise Erro("Não foi possível ler a imagem. Escolha um JPG, PNG ou WEBP válido.") from exc
    if len(resultado) > limite:
        raise Erro("A imagem recodificada ultrapassou o limite de armazenamento.")
    return resultado


def arquivo(tipo, dados):
    if not dados or len(dados) > MAX_ARQUIVO:
        raise Erro("Selecione um arquivo de até 5 MB.")
    if tipo == "imagem":
        return imagem(dados), "image/jpeg"
    if tipo == "pdf" and dados.startswith(b"%PDF-") and b"%%EOF" in dados[-4096:]:
        return dados, "application/pdf"
    if tipo == "video_arquivo":
        if len(dados) > 16 and dados[4:8] == b"ftyp":
            return dados, "video/mp4"
        if dados.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in dados[:128]:
            return dados, "video/webm"
    raise Erro("Tipo de arquivo incompatível com o conteúdo selecionado.")


def metadados(data):
    tags = list(dict.fromkeys(t.strip() for t in texto(data.get("tags"), "etiquetas", 600).split(",") if t.strip()))
    if len(tags) > 20 or any(len(t) > 40 for t in tags):
        raise Erro("Use até 20 etiquetas com no máximo 40 caracteres cada.")
    idioma = texto(data.get("idioma") or "pt-BR", "idioma", 20, True)
    if not re.fullmatch(r"[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8}){0,2}", idioma):
        raise Erro("Informe um código de idioma válido. Ex.: pt-BR.")
    return dict(
        titulo=texto(data.get("titulo"), "o título", 180, True),
        descricao=texto(data.get("descricao"), "descrição", 10000),
        categoria=texto(data.get("categoria"), "categoria", 100),
        tags=tags,
        nivel=escolha(data.get("nivel", "basico"), "nível", NIVEIS),
        idioma=idioma,
        duracao_min=inteiro(data.get("duracao_min", 0), "duração", 100000),
        modalidade=escolha(data.get("modalidade", "online"), "modalidade", MODALIDADES),
        visibilidade=escolha(data.get("visibilidade", "restrito"), "visibilidade", VISIBILIDADES),
        inscricao=escolha(data.get("inscricao", "manual"), "política de inscrição", INSCRICOES),
        conclusao=escolha(data.get("conclusao", "obrigatorias"), "conclusão", CONCLUSOES),
        nota_min=inteiro(data.get("nota_min", 0), "nota mínima", 100),
        sequencial=data.get("sequencial") in (True, "1", "on"),
    )
