"""Formato canônico v1 de candidato à cota offline, sem autorizar cobrança.

A assinatura compromete o snapshot inteiro pela impressão do ledger, mas o
conteúdo público tem apenas quantidades, preços, descontos e identificadores.
Custo, margem e dados internos do cadastro não são publicados.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from datetime import datetime

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import promocoes_offline as O, promocoes_uso as U
from .promocoes import Contexto, Item, decimal, dinheiro

DOMINIO = b"mooduo:pdv:offline:cota:v1\x00"
MAX_BYTES = 524288
_FLAG = "MOODUO_PROMO_OFFLINE_EMISSOR"
_PUB = "MOODUO_PROMO_OFFLINE_CHAVE_PUBLICA"
_KEY = "MOODUO_PROMO_OFFLINE_CHAVE_PRIVADA_ARQUIVO"


def _publica():
    texto = os.environ.get(_PUB, "")
    if not re.fullmatch(r"[0-9a-f]{64}", texto):
        raise RuntimeError("Chave pública offline de implantação não configurada.")
    raw = bytes.fromhex(texto)
    return Ed25519PublicKey.from_public_bytes(raw), hashlib.sha256(raw).hexdigest()


def _credencial():
    if os.environ.get(_FLAG) != "1":
        raise RuntimeError("Emissor de candidato offline desabilitado.")
    nome = os.environ.get(_KEY, "")
    if not os.path.isabs(nome) or not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "getuid"):
        raise RuntimeError("Chave isolada do emissor offline não configurada.")
    try:
        fd = os.open(nome, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            info = os.fstat(f.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) not in (0o400, 0o600) or info.st_size != 32):
                raise ValueError
            raw = f.read(33)
        if len(raw) != 32:
            raise ValueError
        chave = Ed25519PrivateKey.from_private_bytes(raw)
    except (OSError, ValueError) as exc:
        raise RuntimeError("Chave protegida do emissor offline inválida.") from exc
    _, fp = _publica()
    pub = chave.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    if hashlib.sha256(pub).hexdigest() != fp:
        raise RuntimeError("Chave do emissor não corresponde à chave pública fixada.")
    return chave, fp


def _centavos(valor):
    v = decimal(valor)
    if dinheiro(v) != v or v <= 0 or v >= 10**14:
        raise ValueError("Valor monetário inválido no candidato offline.")
    return str(int(v * 100))


def _hora(texto):
    if not isinstance(texto, str):
        raise ValueError("Vigência offline inválida.")
    d = datetime.fromisoformat(texto)
    if d.tzinfo is None or O._instante(d) != texto:
        raise ValueError("Vigência offline inválida.")
    return d


def _payload(uso, ledger, fingerprint, agora):
    """Recompõe a impressão e verifica o ledger de descontos, não confia em totais soltos."""
    s = uso["snapshot"]
    doc = s["documento"]
    cid = O._uuid(uso["company_id"])
    ids = {k: O._uuid(doc[k]) for k in ("caixa", "sessao", "venda", "uuid_local", "forma")}
    ini, fim = _hora(doc["emitida_em"]), _hora(doc["expira_em"])
    if (doc["tipo"] != "cota_offline_v1" or uso["canal"] != "pdv"
            or uso["estado"] != "reservado" or uso["referencia"] != O.PREFIXO + ids["uuid_local"]
            or ini != uso["reservado_em"] or not ini <= agora < fim
            or not ini < fim <= ini + O.VIGENCIA_MAXIMA or s.get("brindes")
            or not re.fullmatch(r"[0-9a-f]{64}", fingerprint)):
        raise ValueError("Reserva offline sem identidade ou vigência válida.")
    itens = [
        Item(i["id"], i["produto"], i["categoria"], decimal(i["quantidade"]),
             decimal(i["preco_unitario"]), decimal(i["custo_unitario"]) if i["custo_unitario"] is not None else None,
             i["bloqueado"]) for i in s["linhas"]]
    if not 1 <= len(itens) <= 500 or len({i.id for i in itens}) != len(itens) or any(i.bloqueado for i in itens):
        raise ValueError("Cesta offline inválida.")
    ctx = Contexto(cid, "pdv", ini, formas_pagamento=frozenset({ids["forma"]}))
    imp, _ = U._impressao_documento(itens, ctx, uso["liquido"], doc)
    if imp != uso["impressao"]:
        raise ValueError("Impressão da cesta offline divergente.")
    bruto = sum(i.bruto for i in itens)
    if bruto != uso["bruto"] or set(s["totais_itens"]) != {i.id for i in itens}:
        raise ValueError("Totais da cesta offline divergentes.")
    # A impressão inclui preço/custo/forma e identidade. O compromisso separado
    # do ledger verifica exatamente a composição dos descontos por item.
    descontos = sorted((O._uuid(b["regra"]), b["item"], decimal(b["quantidade"]),
                        decimal(b["desconto"])) for b in s["descontos"])
    persistidos = sorted((O._uuid(b[0]), b[1], decimal(b[2]), decimal(b[3])) for b in ledger)
    if not descontos or descontos != persistidos:
        raise ValueError("Ledger da cesta offline divergente.")
    valores = {i.id: i for i in itens}
    for _, item, qtd, valor in descontos:
        if item not in valores or not 0 < qtd <= valores[item].quantidade or valor <= 0:
            raise ValueError("Desconto offline fora da cesta.")
        _centavos(valor)
    linhas = []
    for i in itens:
        liquido = decimal(s["totais_itens"][i.id])
        if liquido != i.bruto - sum(b[3] for b in descontos if b[1] == i.id):
            raise ValueError("Total do item offline divergente.")
        linhas.append({"id": O._uuid(i.id), "produto": O._uuid(i.produto),
                       "quantidade": U._numero(i.quantidade), "preco_unitario": U._numero(i.preco_unitario),
                       "bruto_centavos": _centavos(i.bruto), "liquido_centavos": _centavos(liquido)})
    if sum(decimal(l["liquido_centavos"]) for l in linhas) != decimal(_centavos(uso["liquido"])):
        raise ValueError("Total líquido offline divergente.")
    ledger_hash = hashlib.sha256(json.dumps([[r, i, U._numero(q), U._numero(v)]
                                             for r, i, q, v in descontos],
                                            separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()
    # Conteúdo público sem expor nomes de campanha, custo ou margem.
    recibo = {"v": 1, "empresa": cid, "uso": O._uuid(uso["id"]), **ids, "impressao": imp,
              "chave_sha256": fingerprint, "ledger_sha256": ledger_hash, "inicio": O._instante(ini), "fim": O._instante(fim),
              "bruto_centavos": _centavos(bruto), "liquido_centavos": _centavos(uso["liquido"]),
              "linhas": linhas, "permite_cobrar_offline": False}
    payload = json.dumps(recibo, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    if len(payload) > MAX_BYTES:
        raise ValueError("Candidato offline excede o tamanho permitido.")
    return payload


def verificar(payload, assinatura, *, esperado):
    """Compara bytes derivados do servidor e verifica assinatura pela chave fixa."""
    chave, _ = _publica()
    if (not isinstance(payload, bytes) or not 0 < len(payload) <= MAX_BYTES
            or payload != esperado or not isinstance(assinatura, bytes) or len(assinatura) != 64):
        raise ValueError("Candidato offline divergente.")
    try:
        chave.verify(assinatura, DOMINIO + payload)
    except InvalidSignature as exc:
        raise ValueError("Assinatura offline inválida.") from exc
    return {"assinatura_verificada": True, "permite_cobrar_offline": False}
