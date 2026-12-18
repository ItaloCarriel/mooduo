"""Blocos das páginas do Site da Mooduo: o cadastro (o que cada bloco tem), a validação e o tema.

É a fonte única das regras: o editor monta os campos a partir de ``TIPOS``, o renderizador usa os mesmos nomes e a
publicação confere o que foi salvo. Texto é só texto (sem HTML); links aceitam só ``/caminho``, ``#âncora``,
``https://``, ``http://``, ``mailto:`` e o atalho ``whatsapp`` (o número público da ficha).
"""

from __future__ import annotations

import re
import unicodedata
import uuid

from .models import InstErro

# campo: (chave, rótulo, tipo, limite, ajuda). Tipos: texto (linha), longo (parágrafos), link, itens (uma por linha,
# "título | texto"), escolha (opções em ``opcoes``), imagem (id de uma imagem enviada em Imagens do Site; vazio = nenhuma).
TIPOS: dict[str, dict] = {
    "hero": {"rotulo": "Destaque", "ajuda": "A primeira faixa da página: título grande e um botão.",
             "campos": [("rotulo", "Rótulo acima do título", "texto", 60, ""), ("titulo", "Título", "texto", 120, ""), ("texto", "Texto", "longo", 400, ""),
                        ("botao", "Botão", "texto", 40, ""), ("link", "Link do botão", "link", 300, "")]},
    "texto": {"rotulo": "Texto", "ajuda": "Um título e parágrafos. Separe parágrafos com uma linha em branco.",
              "campos": [("rotulo", "Rótulo acima do título", "texto", 60, ""), ("titulo", "Título", "texto", 120, ""),
                         ("corpo", "Texto", "longo", 4000, ""), ("estilo", "Estilo", "escolha", 0, "")],
              "opcoes": {"estilo": ["normal", "destaque", "duas-colunas"]}},
    "cards": {"rotulo": "Cartões", "ajuda": "Uma grade de cartões: uma linha por cartão, no formato título | texto.",
              "campos": [("titulo", "Título", "texto", 120, ""), ("itens", "Cartões", "itens", 12, "")]},
    "ramos": {"rotulo": "Ramos atendidos", "ajuda": "Lista automática dos ramos marcados como visíveis.",
              "campos": [("titulo", "Título", "texto", 120, ""), ("intro", "Texto de apoio", "longo", 400, "")]},
    "catalogo_modulos": {"rotulo": "Catálogo de módulos", "ajuda": "Mostra os módulos e suas funções por área.",
                         "campos": [("titulo", "Título", "texto", 120, ""), ("intro", "Texto de apoio", "longo", 400, "")]},
    "integracoes": {"rotulo": "Integrações", "ajuda": "Mostra os serviços conectáveis e os pré-requisitos.",
                    "campos": [("titulo", "Título", "texto", 120, ""), ("intro", "Texto de apoio", "longo", 400, "")]},
    "planos": {"rotulo": "Planos", "ajuda": "Lista automática dos planos publicados, com preço.",
               "campos": [("titulo", "Título", "texto", 120, ""), ("intro", "Texto de apoio", "longo", 400, "")]},
    "contato": {"rotulo": "Contato", "ajuda": "Telefone, WhatsApp e e-mail da ficha de dados públicos.",
                "campos": [("titulo", "Título", "texto", 120, ""), ("intro", "Texto de apoio", "longo", 400, "")]},
    "chamada": {"rotulo": "Chamada para ação", "ajuda": "Uma faixa com um texto e um botão.",
                "campos": [("titulo", "Título", "texto", 120, ""), ("texto", "Texto", "longo", 400, ""),
                           ("botao", "Botão", "texto", 40, ""), ("link", "Link do botão", "link", 300, "")]},
    "formulario": {"rotulo": "Formulário de contato",
                   "ajuda": "Nome, e-mail, WhatsApp e mensagem. Cada envio vira um lead no CRM, com o aceite da política.",
                   "campos": [("titulo", "Título", "texto", 120, ""), ("intro", "Texto de apoio", "longo", 400, ""),
                              ("botao", "Botão", "texto", 40, "")]},
    "documento": {"rotulo": "Documento legal", "ajuda": "O texto vigente publicado da política ou dos termos.",
                  "campos": [("tipo", "Documento", "escolha", 0, "")],
                  "opcoes": {"tipo": ["privacidade", "termos"]}},
    "imagem": {"rotulo": "Imagem", "ajuda": "Uma imagem em largura total, com legenda. Envie as imagens em Imagens do Site.",
               "campos": [("imagem", "Imagem", "imagem", 0, ""), ("legenda", "Legenda", "texto", 160, "")]},
    "diferenciais": {"rotulo": "Diferenciais",
                     "ajuda": "Uma faixa de destaques: uma linha por item, no formato destaque | texto.",
                     "campos": [("titulo", "Título", "texto", 120, ""), ("itens", "Destaques", "itens", 12, "")]},
    "galeria": {"rotulo": "Telas", "ajuda": "Até três imagens lado a lado, com um título.",
                "campos": [("titulo", "Título", "texto", 120, ""), ("imagem_1", "Imagem 1", "imagem", 0, ""),
                           ("imagem_2", "Imagem 2", "imagem", 0, ""), ("imagem_3", "Imagem 3", "imagem", 0, "")]},
}
IMAGENS_TIPOS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
IMAGEM_MAX_BYTES = 2 * 1024 * 1024
IMAGENS_MAX = 60
MAX_BLOCOS = 40
MAX_ITENS = 12
TEMA_PADRAO = {"cor_primaria": "#0B6B57", "cor_secundaria": "#E2F0EC", "cor_fundo": "#FFFFFF",
               "cor_texto": "#1B1D21", "fonte": "Mooduo", "raio": "12px"}
# "Mooduo" é a identidade do brand book (Sora nos títulos e IBM Plex Sans no corpo). Inter, Sistema e Serifada
# continuam aceitos para sites que já salvaram o tema.
FONTES = {"Mooduo": "'IBM Plex Sans', system-ui, sans-serif", "Inter": "Inter, system-ui, sans-serif",
          "Sistema": "system-ui, -apple-system, 'Segoe UI', sans-serif",
          "Serifada": "Georgia, 'Times New Roman', serif"}
RAIOS = ("0", "8px", "12px", "16px")
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
_ANCORA = re.compile(r"^#[a-z][a-z0-9-]{0,40}$")
_EMAIL = re.compile(r"^mailto:[^@\s]+@[^@\s]+\.[^@\s]+$")
_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _sem_controle(valor: str) -> str:
    return _CONTROLE.sub("", unicodedata.normalize("NFC", valor)).strip()


def _texto(valor, limite: int, rotulo: str, *, quebras: bool = False) -> str:
    if valor is None:
        return ""
    if not isinstance(valor, str):
        raise InstErro(f"{rotulo}: texto inválido.")
    limpo = _sem_controle(valor)
    if not quebras:
        limpo = " ".join(limpo.split())
    if len(limpo) > limite:
        raise InstErro(f"{rotulo}: passa de {limite} caracteres.")
    return limpo


def link_valido(valor: str, rotulo: str = "Link") -> str:
    """Só destinos que o site sabe seguir. Vazio é aceito (o botão some)."""
    valor = _texto(valor, 300, rotulo)
    if not valor or valor == "whatsapp":
        return valor
    if valor.startswith("/") and not valor.startswith("//") and " " not in valor:
        return valor
    if _ANCORA.match(valor):
        return valor
    if valor.startswith("https://") or valor.startswith("http://"):
        if " " not in valor and len(valor) > len("https://"):
            return valor
    if _EMAIL.match(valor):
        return valor
    raise InstErro(f"{rotulo}: use /caminho, #âncora, https://, mailto: ou whatsapp.")


def _itens(valor, rotulo: str) -> list[dict]:
    linhas = [ln for ln in _texto(valor, 4000, rotulo, quebras=True).splitlines() if ln.strip()]
    if len(linhas) > MAX_ITENS:
        raise InstErro(f"{rotulo}: no máximo {MAX_ITENS} itens.")
    itens = []
    for linha in linhas:
        titulo, _, texto = linha.partition("|")
        itens.append({"titulo": _texto(titulo, 80, rotulo), "texto": _texto(texto, 240, rotulo)})
    return [i for i in itens if i["titulo"]]


def _id_imagem(valor, rotulo: str) -> str:
    """Vazio ou um identificador de imagem. Se a imagem existe na empresa, quem confere é o serviço ao salvar."""
    if not valor:
        return ""
    try:
        return str(uuid.UUID(str(valor)))
    except ValueError as exc:
        raise InstErro(f"{rotulo}: imagem inválida.") from exc


def ids_de_imagens(tipo: str, props: dict) -> list[str]:
    """Identificadores de imagem usados por um bloco (para conferir e publicar só o que a página usa)."""
    if tipo not in TIPOS:
        return []
    return [props[c[0]] for c in TIPOS[tipo]["campos"] if c[2] == "imagem" and props.get(c[0])]


def tipo_da_imagem(conteudo: bytes) -> str | None:
    """Tipo real pelo conteúdo (não pelo nome do arquivo). Só PNG, JPEG e WebP."""
    if conteudo.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if conteudo.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(conteudo) >= 12 and conteudo[:4] == b"RIFF" and conteudo[8:12] == b"WEBP":
        return "image/webp"
    return None


def validar_props(tipo: str, props: dict) -> dict:
    """Devolve as propriedades limpas do bloco; campo desconhecido é recusado (não entra no banco)."""
    if tipo not in TIPOS:
        raise InstErro(f"Tipo de bloco desconhecido: {tipo}.")
    definicao = TIPOS[tipo]
    conhecidos = {c[0] for c in definicao["campos"]}
    extras = set(props or {}) - conhecidos
    if extras:
        raise InstErro(f"Bloco {definicao['rotulo']}: campo desconhecido ({', '.join(sorted(extras))}).")
    saida: dict = {}
    for chave, rotulo, kind, limite, _ajuda in definicao["campos"]:
        valor = (props or {}).get(chave, "")
        nome = f"{definicao['rotulo']} · {rotulo}"
        if kind == "texto":
            saida[chave] = _texto(valor, limite, nome)
        elif kind == "longo":
            saida[chave] = _texto(valor, limite, nome, quebras=True)
        elif kind == "link":
            saida[chave] = link_valido(valor, nome)
        elif kind == "itens":
            saida[chave] = _itens(valor if isinstance(valor, str) else "\n".join(
                f"{i.get('titulo', '')} | {i.get('texto', '')}" for i in (valor or [])), nome)
        elif kind == "imagem":
            saida[chave] = _id_imagem(valor, nome)
        elif kind == "escolha":
            opcoes = definicao["opcoes"][chave]
            if not valor:                       # campo novo, sem escolha ainda: vale a primeira opção
                valor = opcoes[0]
            if valor not in opcoes:
                raise InstErro(f"{nome}: escolha uma das opções.")
            saida[chave] = valor
    return saida


def validar_blocos(blocos) -> list[dict]:
    """Lista de blocos pronta para o banco. Id novo para bloco sem id."""
    if not isinstance(blocos, list):
        raise InstErro("Os blocos da página estão em formato inválido.")
    if len(blocos) > MAX_BLOCOS:
        raise InstErro(f"A página pode ter no máximo {MAX_BLOCOS} blocos.")
    saida = []
    for bloco in blocos:
        if not isinstance(bloco, dict):
            raise InstErro("Bloco em formato inválido.")
        try:
            bid = str(uuid.UUID(str(bloco.get("id") or uuid.uuid4())))
        except ValueError as exc:
            raise InstErro("Bloco com identificador inválido.") from exc
        saida.append({"id": bid, "tipo": bloco.get("tipo"), "props": validar_props(bloco.get("tipo"),
                                                                                  bloco.get("props") or {})})
    return saida


def validar_tema(tema) -> dict:
    """Tema limpo: cores em hexadecimal, fonte e cantos de uma lista fechada. Ausente cai no padrão."""
    tema = dict(tema or {})
    saida = dict(TEMA_PADRAO)
    for chave in ("cor_primaria", "cor_secundaria", "cor_fundo", "cor_texto"):
        valor = tema.get(chave, TEMA_PADRAO[chave]) or TEMA_PADRAO[chave]
        if not isinstance(valor, str) or not _HEX.match(valor):
            raise InstErro(f"{chave.replace('_', ' ').capitalize()}: use o formato #RRGGBB.")
        saida[chave] = valor.upper()
    fonte = tema.get("fonte") or TEMA_PADRAO["fonte"]
    if fonte not in FONTES:
        raise InstErro("Escolha uma fonte da lista.")
    raio = tema.get("raio") or TEMA_PADRAO["raio"]
    if raio not in RAIOS:
        raise InstErro("Escolha um arredondamento da lista.")
    saida["fonte"], saida["raio"] = fonte, raio
    return saida


def nome_do_tipo(tipo: str) -> str:
    return TIPOS[tipo]["rotulo"] if tipo in TIPOS else tipo
