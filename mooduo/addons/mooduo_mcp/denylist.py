"""Bloqueios fixos do MCP, em código e sem tela para mudar.

Valem para qualquer conexão, inclusive com responsável administrador (o admin não fura o MCP).
A liberação vem depois, por módulo na conexão (leitura) e por contrato no manifesto (escrita).
"""
from __future__ import annotations

import re

from ...orm import fields as F

# Nome de campo que denuncia segredo (já era o filtro do servidor genérico, ampliado).
PALAVRAS_SEGREDO = ("password", "senha", "token", "secret", "segredo", "credential", "credencial",
                    "chave_privada", "private_key", "api_key", "apikey", "pfx", "certificado", "webhook")
# Segredos com nome que a palavra não pega (inventário C10).
CAMPOS_SEGREDO = frozenset({"cert_pfx", "certificado_ref", "webhook_url", "segredo_digest", "digest", "chave_api",
                            "client_secret", "client_id_secret", "refresh", "cert_senha_enc", "csc", "csc_id",
                            "id_csc", "token_csc"})
# Parecer do Fiscal (F1): chave de acesso e protocolo podem ser lidos; XML e DANFE não.
CAMPOS_FISCAIS_OCULTOS = re.compile(r"^(xml.*|.*_xml|danfe.*)$")  # chave e protocolo podem ser lidos (Fiscal F1)

# Modelos que nem a leitura genérica alcança. Fiscal e DF-e só pelas consultas de metadados (consultas.py).
PREFIXOS_SEM_LEITURA = ("dfe.", "escrituracao.", "sync.", "receptor", "mcp", "svc.token", "svc.idempotencia",
                        "acesso.", "studio.", "whatsapp", "email.conta", "infinitepay.", "settings.value")
MODELOS_SEM_LEITURA = frozenset({"fin.conexao_bancaria", "fin.evento_webhook_bancario", "core.user",
                                 "settings.justificativa"})
# Tabelas de referência fiscal que a IA pode consultar (NCM, CEST...). Documento fiscal nunca entra aqui.
FISCAL_REFERENCIA = frozenset({"fiscal.ncm", "fiscal.cest", "fiscal.grupo_tributacao", "fiscal.tributacao"})

# Escrita genérica nunca (nem com contrato): fisco, privilégio, infraestrutura, PDV e dinheiro direto.
PREFIXOS_SEM_ESCRITA = ("fiscal.", "dfe.", "escrituracao.", "acesso.", "core.user", "core.company", "svc.", "mcp",
                        "studio.", "sync.", "receptor", "settings.", "pos.", "pdv.", "rest.", "fin.", "estoque.",
                        "contabil.", "entrada.", "whatsapp", "email.", "infinitepay.", "core_company_module",
                        "mooduo_module")

# Campos de serviço: só o próprio serviço grava (nunca o _alterar do MCP).
CAMPOS_SERVICO = frozenset({
    "id", "estado", "situacao", "estornado", "estorno_de", "company_id", "shared", "version", "cloud_version", "hlc",
    "sync_status", "origin_node_id", "deleted_at", "ativo", "movimento_id", "emitido_id", "protocolo", "valor_total",
    "total", "subtotal", "desconto_valor", "comissao_valor", "nota_entrada_id", "entrada_item_id", "local_created_at",
    "local_updated_at", "cloud_synced_at", "analitica_id", "conta_id", "pedido_id",
})

# Funções que o MCP nunca chama (documentação viva + guarda dos testes P0.9).
FUNCOES_FISCAIS_PROIBIDAS = (
    "mooduo.addons.mooduo_fiscal_br.servico.emitir_nfe",
    "mooduo.addons.mooduo_fiscal_br.servico.emitir_nfse",
    "mooduo.addons.mooduo_fiscal_br.servico.cancelar_documento",
    "mooduo.addons.mooduo_fiscal_br.faturamento.emitir_fatura",
    "mooduo.addons.mooduo_fiscal_br.faturamento.emitir_venda",
    "mooduo.addons.mooduo_fiscal_br.faturamento.emitir_venda_pdv",
)


def _com_prefixo(nome: str, prefixos) -> bool:
    return any(nome.startswith(p) for p in prefixos)


def modelo_legivel(nome: str) -> bool:
    if nome in MODELOS_SEM_LEITURA or _com_prefixo(nome, PREFIXOS_SEM_LEITURA):
        return False
    if nome.startswith("fiscal.") and nome not in FISCAL_REFERENCIA:
        return False
    return True


def modelo_gravavel(nome: str) -> bool:
    return modelo_legivel(nome) and not _com_prefixo(nome, PREFIXOS_SEM_ESCRITA)


def nome_secreto(nome: str) -> bool:
    baixo = nome.lower()
    return baixo in CAMPOS_SEGREDO or any(p in baixo for p in PALAVRAS_SEGREDO)


def campo_legivel(cls, nome: str) -> bool:
    fld = cls._fields.get(nome)
    if fld is None or not fld.column or isinstance(fld, F.Binary):
        return False
    return not nome_secreto(nome) and not CAMPOS_FISCAIS_OCULTOS.match(nome)


# Documentos numerados pelo serviço (o "nome" é o número): pedido, fatura, carrinho, O.S., entrada, PDV, fiscal.
DOCUMENTOS_NUMERADOS = ("venda.pedido", "compra.pedido", "fin.", "ped.", "estoque.", "entrada.", "svc.ordem", "pos.",
                        "rest.", "fiscal.", "devolucao.")


def tem_situacao(cls) -> bool:
    """Documento com ciclo de vida e número dado pelo serviço. Cadastro com "situação" (ativo, bloqueado) não conta."""
    nome = getattr(cls, "_name", "") or ""
    return _com_prefixo(nome, DOCUMENTOS_NUMERADOS) and any(
        isinstance(cls._fields.get(n), F.Selection) for n in ("estado", "situacao"))


def campo_gravavel(cls, nome: str) -> bool:
    """Gravável pelo MCP = legível, não é de serviço, não é a numeração de documento com situação, não é readonly."""
    fld = cls._fields.get(nome)
    if fld is None or nome in CAMPOS_SERVICO or nome_secreto(nome) or CAMPOS_FISCAIS_OCULTOS.match(nome):
        return False
    if nome == "nome" and tem_situacao(cls):
        return False                      # número do pedido/fatura: o serviço numera na confirmação
    if isinstance(fld, F.One2many):
        return bool(fld.editable)
    if isinstance(fld, F.Many2many):
        return not fld.readonly
    if isinstance(fld, (F.Binary, F.Json)) or fld.readonly or not fld.column:
        return False
    return True


def classificar(nome: str, contratos: dict) -> str:
    """negado | leitura_ok | contrato. O teste de guarda exige que todo modelo caia numa das três."""
    if not modelo_legivel(nome):
        return "negado"
    if nome in contratos:
        return "contrato" if modelo_gravavel(nome) else "negado"
    return "leitura_ok"


def mascarar(cls, nome: str, valor):
    return "***" if nome_secreto(nome) or (cls is not None and nome in cls._fields
                                           and isinstance(cls._fields[nome], F.Binary)) else valor
