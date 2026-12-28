"""Contrato experimental de revisão de DDL, não um executor privilegiado.

A origem do pedido é não confiável. Contexto, política, revisão do esquema
e lista de instalação devem vir de um futuro canal administrativo independente,
não de GUCs, do conteúdo do pedido nem de tabelas graváveis pelo ERP.
Não há rota, credencial migradora, execução SQL, fila ou habilitação de DDL.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import re
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


class IntencaoErro(ValueError):
    pass


_DOMINIO = b"mooduo-ddl-revisao-v1\x00"
_MODULO_STUDIO = re.compile(r"mooduo_x_[a-z0-9_]{2,40}")
_MODULO_NATIVO = re.compile(r"mooduo_[a-z][a-z0-9_]{1,50}")
_MODELO = re.compile(r"x_[a-z][a-z0-9_]{1,40}")
_CAMPO = re.compile(r"x_[a-z][a-z0-9_]{0,50}")
_HASH = re.compile(r"[0-9a-f]{64}")
_TIPOS = frozenset({"char", "text", "integer", "boolean", "date", "datetime"})
_OPERACOES = frozenset({"studio.criar_modelo", "studio.adicionar_campo", "apps.instalar"})
_MAX_SEGUNDOS = 300


@dataclass(frozen=True)
class ContextoRevisao:
    """Snapshot produzido fora do runtime; identidade global da instalação.

    A existência deste objeto Python não autentica ninguém. O futuro operador
    deve obter cada valor por fonte independente, e recalcular sob trava antes
    de qualquer execução. hash_estado cobre metadados protegidos; release
    identifica o artefato inteiro de código/migrações verificado pelo operador.
    """
    instancia: UUID
    ator: UUID
    release: str
    hash_estado: str
    operacoes: frozenset[str]
    studio_instalados: frozenset[str]
    studio_modelos: frozenset[tuple[str, str]]
    campos_existentes: frozenset[tuple[str, str]]
    nativos_permitidos: frozenset[str]
    # Ordem exata obtida do resolvedor nativo independente, incluindo dependências.
    instalacoes: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class PlanoRevisao:
    """Bytes para revisão/assinatura; não são autorização nem recibo de execução."""
    canonico: bytes

    @property
    def digest(self) -> str:
        return sha256(self.canonico).hexdigest()

    @property
    def mensagem_assinatura(self) -> bytes:
        return _DOMINIO + self.canonico


def _falha() -> None:
    raise IntencaoErro("Intenção DDL fora do contrato de revisão.")


def _nome(v, padrao):
    if type(v) is not str or not padrao.fullmatch(v):
        _falha()
    return v


def _rotulo(v):
    if (type(v) is not str or not v or v != v.strip() or len(v) > 100
            or not all(c.isprintable() for c in v)):
        _falha()
    return v


def _uuid(v):
    if type(v) is not str:
        _falha()
    try:
        u = UUID(v)
    except ValueError:
        raise IntencaoErro("Identificador de intenção inválido.") from None
    if str(u) != v or not u.int:
        _falha()
    return u


def _chaves(p, chaves):
    if type(p) is not dict or set(p) != set(chaves):
        _falha()


def revisar(pedido: dict, contexto: ContextoRevisao, *, agora: int) -> PlanoRevisao:
    """Valida e materializa uma única proposta; nunca executa nem gera SQL.

    O escopo é propositalmente pequeno: criação de modelo próprio (empresa),
    campo escalar sem código/relação/default/índice e instalação nativa
    por lista independente. Não aceita importação YAML, alteração, drop,
    desinstalação, caminhos, SQL, modelos do núcleo ou metadado de execução.
    """
    _chaves(pedido, ("id", "operacao", "parametros", "expira_em"))
    nonce = _uuid(pedido["id"])
    op = pedido["operacao"]
    if (type(op) is not str or op not in _OPERACOES or op not in contexto.operacoes
            or not isinstance(contexto.instancia, UUID) or not contexto.instancia.int
            or not isinstance(contexto.ator, UUID) or not contexto.ator.int):
        _falha()
    _nome(contexto.release, _HASH)
    _nome(contexto.hash_estado, _HASH)
    expira = pedido["expira_em"]
    if (type(agora) is not int or type(expira) is not int or agora < 0
            or not agora < expira <= agora + _MAX_SEGUNDOS):
        raise IntencaoErro("Revisão expirada ou prazo inválido.")
    p = pedido["parametros"]
    if op == "apps.instalar":
        _chaves(p, ("modulo",))
        mod = _nome(p["modulo"], _MODULO_NATIVO)
        planos = [ordem for alvo, ordem in contexto.instalacoes if alvo == mod]
        if len(planos) != 1:
            _falha()
        ordem = planos[0]
        if not ordem or ordem[-1] != mod or len(set(ordem)) != len(ordem):
            _falha()
        for n in ordem:
            _nome(n, _MODULO_NATIVO)
            if n.startswith("mooduo_x_") or n not in contexto.nativos_permitidos:
                _falha()
        params = {"modulo": mod, "ordem": list(ordem)}
    else:
        keys = ("modulo", "modelo", "rotulo")
        _chaves(p, keys if op == "studio.criar_modelo" else (*keys, "campo", "tipo"))
        mod = _nome(p["modulo"], _MODULO_STUDIO)
        modelo = _nome(p["modelo"], _MODELO)
        if mod not in contexto.studio_instalados:
            _falha()
        params = {"modulo": mod, "modelo": modelo, "rotulo": _rotulo(p["rotulo"])}
        if op == "studio.criar_modelo":
            if any(m == modelo for _, m in contexto.studio_modelos):
                _falha()
            params["escopo"] = "empresa"
        else:
            campo = _nome(p["campo"], _CAMPO)
            tipo = p["tipo"]
            if ((mod, modelo) not in contexto.studio_modelos or
                    (modelo, campo) in contexto.campos_existentes or campo == "x_name"
                    or type(tipo) is not str or tipo not in _TIPOS):
                _falha()
            params.update(campo=campo, tipo=tipo)
    corpo = {
        "versao": 1, "id": str(nonce), "operacao": op, "parametros": params,
        "instancia": str(contexto.instancia), "ator": str(contexto.ator),
        "release": contexto.release, "hash_estado": contexto.hash_estado,
        "expira_em": expira, "escopo_ddl": "instalacao",
        "executavel": False,
    }
    return PlanoRevisao(json.dumps(corpo, sort_keys=True, ensure_ascii=True,
                                  separators=(",", ":")).encode("ascii"))


def conferir_revisao(pedido: dict, contexto: ContextoRevisao, *, agora: int,
                     plano_aprovado: bytes, assinatura: bytes,
                     chave_operador: Ed25519PublicKey) -> PlanoRevisao:
    """Confere revisão independente contra o plano reconstruído no instante atual.

    Chave pública fixa do operador, nunca fornecida pelo pedido. Confirma
    somente assinatura e igualdade do plano, NÃO reserva nonce, não prova
    origem do contexto e NÃO autoriza executar (mesmo o replay idêntico).
    """
    plano = revisar(pedido, contexto, agora=agora)
    if (type(plano_aprovado) is not bytes or plano_aprovado != plano.canonico
            or type(assinatura) is not bytes or len(assinatura) != 64):
        raise IntencaoErro("Revisão não corresponde ao plano atual.")
    try:
        chave_operador.verify(assinatura, plano.mensagem_assinatura)
    except InvalidSignature:
        raise IntencaoErro("Assinatura da revisão inválida.") from None
    return plano
