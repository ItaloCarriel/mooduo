"""Verificador privado do futuro atestado de transporte.

Nenhum signer, chave privada, sessão HTTP ou writer real. O banco guarda
somente candidatos não confiáveis. A chave pública é fixada no processo por
configuração de implantação, não pela UI, pelo banco ou pelo candidato.
Uma assinatura válida atesta apenas o que o worker independente declarou,
não um protocolo SEFAZ, autorização fiscal ou permissão de movimentação.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from mooduo.addons.mooduo_entrada import promocoes_brinde_retorno as R

_DOMINIO = b"MOODUO-BRINDE-ATESTADO-MTLS-V1\0"
_ENV_CHAVE = "MOODUO_BRINDE_ATESTADO_CHAVE_PUBLICA"
_HASH = re.compile(r"[0-9a-f]{64}")
_IDS = ("execucao_id", "tentativa_id", "company_id", "uso_id")
_HASHES = ("xml_sha256", "requisicao_sha256", "destino_sha256", "certificado_sha256")


def _utc(d):
    if not isinstance(d, datetime) or d.utcoffset() is None:
        raise ValueError("Horário do atestado sem fuso.")
    return d.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _chave_fixa():
    h = os.environ.get(_ENV_CHAVE, "")
    if not _HASH.fullmatch(h):
        raise ValueError("Chave pública do worker independente não configurada.")
    raw = bytes.fromhex(h)
    return Ed25519PublicKey.from_public_bytes(raw), hashlib.sha256(raw).hexdigest()


def _payload(registro):
    """Serialização canônica do contrato v1; não assina nem prova origem."""
    if registro["origem"] != "worker_mtls_v1" or registro["operacao"] not in ("autorizacao", "consulta"):
        raise ValueError("Origem ou operação do atestado incompatível.")
    ids = {campo: str(UUID(str(registro[campo]))) for campo in _IDS}
    hashes = {campo: registro[campo] for campo in (*_HASHES, "chave_atestado_sha256")}
    if any(type(v) is not str or not _HASH.fullmatch(v) for v in hashes.values()):
        raise ValueError("Compromisso do atestado inválido.")
    recebido = _utc(registro["recebido_em"])
    criado = _utc(registro["execucao_criada_em"])
    if recebido < criado:
        raise ValueError("Recepção anterior ao compromisso de execução.")
    estado, status = registro["estado_transporte"], registro["status_http"]
    corpo, digest = registro["resposta"], registro["resposta_sha256"]
    if estado not in ("resposta", "timeout", "falha", "excedeu_limite"):
        raise ValueError("Estado de transporte inválido.")
    if estado in ("resposta", "excedeu_limite"):
        if type(status) is not int or not 100 <= status <= 599:
            raise ValueError("Status HTTP inválido.")
    elif status is not None:
        raise ValueError("Status HTTP incompatível.")
    if estado == "resposta":
        if type(corpo) is not bytes or len(corpo) > R._MAX_RESPOSTA:
            raise ValueError("Resposta inválida ou acima do limite.")
        if digest != hashlib.sha256(corpo).hexdigest():
            raise ValueError("Hash do corpo divergente.")
    elif corpo is not None or digest is not None:
        raise ValueError("Corpo incompatível com estado do transporte.")
    doc = {"versao": 1, "origem": registro["origem"], "ambiente": 2, **ids, **hashes,
           "operacao": registro["operacao"], "execucao_criada_em": criado, "recebido_em": recebido,
           "estado_transporte": estado, "status_http": status, "resposta_sha256": digest}
    return _DOMINIO + json.dumps(doc, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def verificar_atestado(execucao, registro, *, agora):
    """Compara a execução persistida e verifica todo o compromisso assinado.

    Uso futuro em processo interno: execucao e registro devem vir da própria
    transação no banco, após conferir o claim fiscal. A configuração pública
    fixada fora do banco é indispensável. Não aceita chave do candidato.
    """
    chave, fingerprint = _chave_fixa()
    if registro["chave_atestado_sha256"] != fingerprint:
        raise ValueError("Chave do atestado não reconhecida.")
    if (str(registro["execucao_id"]) != str(execucao["id"])
            or any(str(registro[k]) != str(execucao[k]) for k in _IDS[1:])
            or any(registro[k] != execucao[k] for k in (*_HASHES, "operacao"))
            or _utc(registro["execucao_criada_em"]) != _utc(execucao["criado_em"])
            or _utc(registro["recebido_em"]) > _utc(agora)):
        raise ValueError("Atestado não corresponde à execução ou ao horário.")
    sig = registro["assinatura"]
    if type(sig) is not bytes or len(sig) != 64:
        raise ValueError("Assinatura do atestado inválida.")
    try:
        chave.verify(sig, _payload(registro))
    except InvalidSignature as exc:
        raise ValueError("Assinatura do atestado não confirmada.") from exc
    return {"execucao_id": str(execucao["id"]), "tentativa_id": str(execucao["tentativa_id"]),
            "atestado_worker_verificado": True, "evidencia_autorizacao": False, "permite_consumir": False,
            "estado_transporte": registro["estado_transporte"], "status_http": registro["status_http"],
            "resposta_sha256": registro["resposta_sha256"]}
