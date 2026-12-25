"""Política HTTP inicial e fechada por padrão para avaliação do ERP.

Os caminhos são os handlers nativos revisados, não prefixos de módulos.
O provisionador informa os módulos selecionados e o ERP mantém sua própria
guarda de empresa/sessão. Novas rotas não herdam autorização automaticamente.
A política não é prova de ACL integral nem substitui isolamento de rede.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qs

UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
SEG = r"[A-Za-z0-9_-][A-Za-z0-9_.-]*"
ASSET = re.compile(rf"/static/(?:{SEG}/)*{SEG}")
# Consultas de nomes apenas para o catálogo e contatos, sem consultas
# dinâmicas a qualquer modelo, campos/colunas arbitrários ou criação inline.
RELACOES = frozenset({"core.produto", "core.parceiro"})

# GET e POST explicitamente separados. Catálogo/contatos somente leitura;
# cadastro genérico pode conter hooks ou campos de outras extensões.
COMUM_GET = (
    r"/", r"/login", r"/login/2fa", r"/login/2fa/ativar",
    r"/teste/definir-senha", r"/conta/seguranca", r"/conta/foto",
    r"/busca/menus", r"/catalogo", r"/produtos", rf"/produtos/{UUID}",
    r"/clientes", rf"/clientes/{UUID}", r"/api/cidades", r"/api/produtos",
)
COMUM_POST = (
    r"/login", r"/login/2fa", r"/login/2fa/ativar", r"/teste/definir-senha",
    r"/logout", r"/conta/tema",
)
SERVICOS_GET = (r"/servicos", rf"/servicos/{UUID}", r"/servicos/ativos",
                rf"/servicos/ativos/{UUID}", r"/servicos/agendamentos",
                rf"/servicos/agendamentos/{UUID}", r"/servicos/apontamentos")

MODULOS_GET = {
    "mooduo_pos_retail": (
        r"/pdv", r"/pdv/", rf"/pdv/caixa/{UUID}", rf"/pdv/caixa/{UUID}/painel",
        r"/api/pdv/produtos", rf"/api/pdv/produtos/{SEG}",
        r"/api/pdv/clientes", rf"/api/pdv/clientes/{SEG}",
    ),
    "mooduo_pos_restaurant": (
        r"/restaurante", rf"/restaurante/{UUID}", r"/restaurante/painel",
        r"/restaurante/mapa", r"/restaurante/mapa/painel",
        r"/restaurante/catalogo", r"/restaurante/mesas", r"/restaurante/itens",
        r"/restaurante/kds", r"/restaurante/kds/dados",
    ),
    "mooduo_service": SERVICOS_GET,
    "mooduo_petshop": (
        r"/petshop/pets", r"/petshop/atendimentos", *SERVICOS_GET,
    ),
    "mooduo_website": (
        r"/site", r"/site/sites", rf"/site/sites/{UUID}",
        rf"/site/modelos/{SEG}/previa", rf"/site/paginas/{UUID}",
        rf"/site/paginas/{UUID}/preview", rf"/site/midia/{UUID}",
    ),
    "mooduo_ecommerce": (
        r"/site/ecommerce", r"/site/ecommerce/produtos",
        rf"/site/ecommerce/produtos/{UUID}", r"/site/ecommerce/categorias",
        rf"/site/ecommerce/categorias/{UUID}", r"/site/ecommerce/pedidos",
        r"/site/ecommerce/pedidos-nao-pagos", r"/site/ecommerce/relatorios",
    ),
    "mooduo_entregas": (r"/entregas",),
    "mooduo_locacao": (
        r"/locacao/contratos", rf"/locacao/contratos/{UUID}", r"/locacao/bens",
        rf"/locacao/bens/{UUID}", r"/locacao/disponibilidade",
    ),
    # Não capturar biometria nem liberar a foto de funcionário pelo trial.
    "mooduo_ponto": (
        r"/ponto", r"/ponto/registros", r"/ponto/cadastros/jornadas",
        r"/ponto/cadastros/vinculos",
    ),
    "mooduo_3d": (
        r"/3d", r"/3d/modelos", rf"/3d/modelos/{UUID}/miniatura",
        rf"/3d/modelos/{UUID}/presets", rf"/3d/editor/{UUID}",
        rf"/3d/api/modelos/{UUID}/versao/[0-9]+",
        rf"/3d/motor/{SEG}/(?:{SEG}/)*{SEG}", rf"/3d/static/{SEG}/{SEG}",
        r"/3d/projetos", rf"/3d/projetos/{UUID}", rf"/3d/projetos/{UUID}/miniatura",
    ),
}
# Rascunho local de venda: as rotas chamadas por esses handlers trabalham
# dentro da empresa; não há finalização, sangria, recebimento, offline ou
# associação de credencial/hardware. Não liberar o prefixo /pdv inteiro.
MODULOS_POST = {
    "mooduo_pos_retail": (
        r"/pdv/caixa", r"/pdv/abrir",
        rf"/pdv/caixa/{UUID}/item", rf"/pdv/item/{UUID}/quantidade",
        rf"/pdv/item/{UUID}/tirar", rf"/pdv/item/{UUID}/desconto",
        rf"/pdv/caixa/{UUID}/desconto", rf"/pdv/caixa/{UUID}/cliente",
        rf"/pdv/caixa/{UUID}/suspender", rf"/pdv/venda/{UUID}/retomar",
        rf"/pdv/caixa/{UUID}/descartar",
    ),
}
MODULOS_TRIAL = frozenset(MODULOS_GET)


def parse_modulos(valor):
    if not isinstance(valor, str):
        raise ValueError("Módulos de avaliação inválidos.")
    mods = valor.split(",")
    selecionados = frozenset(mods)
    if (not selecionados or len(mods) != len(selecionados)
            or not selecionados <= MODULOS_TRIAL):
        raise ValueError("Módulos de avaliação inválidos.")
    return selecionados


def _combina(path, regras):
    return any(re.fullmatch(regra, path) for regra in regras)


def _relacao(query):
    if not isinstance(query, bytes) or len(query) > 2048:
        return False
    try:
        valores = parse_qs(query.decode("ascii"), keep_blank_values=True, max_num_fields=8,
                           errors="strict")
    except (UnicodeError, ValueError):
        return False
    if (not set(valores) <= {"model", "q", "offset", "limit"}
            or any(len(v) != 1 for v in valores.values())
            or valores.get("model", [""])[0] not in RELACOES
            or len(valores.get("q", [""])[0]) > 120):
        return False
    offset, limit = valores.get("offset", ["0"])[0], valores.get("limit", ["8"])[0]
    return (re.fullmatch(r"[0-9]{1,5}", offset) is not None and int(offset) <= 10000
            and re.fullmatch(r"[0-9]{1,2}", limit) is not None and 1 <= int(limit) <= 40)


def permitido(scope, modulos):
    path = scope.get("path", "")
    method = scope.get("method")
    if (not isinstance(path, str) or not path.isascii() or not 1 <= len(path) <= 1024
            or any(c in path for c in ("%","\\","\x00")) or "//" in path
            or any(segmento in {".", ".."} for segmento in path.split("/"))):
        return False
    # ASGI raw_path evita ambiguidades de normalização na borda; os caminhos
    # permitidos são ASCII canônicos, nunca codificação de separadores.
    raw = scope.get("raw_path")
    if raw is not None and raw != path.encode("ascii"):
        return False
    if any((k.lower() == b"service-worker" and v.lower() == b"script")
           or (k.lower() == b"sec-fetch-dest" and v.lower() == b"serviceworker")
           for k, v in scope.get("headers", ())):
        return False
    if method in {"GET", "HEAD"}:
        if ASSET.fullmatch(path) or _combina(path, COMUM_GET):
            return True
        if path == "/api/relacao":
            return _relacao(scope.get("query_string", b""))
        return any(_combina(path, MODULOS_GET[m]) for m in modulos)
    if method == "POST":
        if _combina(path, COMUM_POST):
            return True
        return any(_combina(path, MODULOS_POST.get(m, ())) for m in modulos)
    return False
