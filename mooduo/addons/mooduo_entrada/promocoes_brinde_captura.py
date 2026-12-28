"""Laboratório privado de chamada única, EXCLUSIVAMENTE com MockTransport.

Não aceita transporte, URL, certificado mTLS ou sessão HTTP do chamador.
Não é worker real nem evidencia autenticada. Não altera estoque ou fiscal.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime

import httpx

from mooduo.addons.mooduo_entrada import promocoes_brinde_retorno as R
from mooduo.addons.mooduo_entrada import promocoes_brinde_tentativa as T


@dataclass(frozen=True)
class FixtureResposta:
    status: int | None
    corpo: bytes | None
    falha: str | None = None

    def __post_init__(self):
        if self.falha is not None:
            if self.falha not in ("timeout", "falha") or self.status is not None or self.corpo is not None:
                raise ValueError("Falha sintética inválida.")
        elif type(self.status) is not int or not 100 <= self.status <= 599 or type(self.corpo) is not bytes:
            raise ValueError("Resposta sintética inválida.")


@dataclass(frozen=True)
class CapturaSintetica:
    tentativa_id: str
    company_id: str
    uso_id: str
    requisicao_sha256: str
    destino_sha256: str
    recebido_em: datetime
    status_http: int | None
    estado_transporte: str
    resposta: bytes | None
    resposta_sha256: str | None
    chamadas: int

    @property
    def origem(self):
        return "fixture_sintetica"

    @property
    def evidencia_autenticada(self):
        return False


def capturar_sintetico(uso, xml, intencao, tentativa, *, fixture, recebido_em, certificado_der, **contexto):
    """Reconstrói envelope e compromisso antes de uma chamada em memória.

    MockTransport fixo impede qualquer chamada de rede. Não há redirect,
    retry, callback ou possibilidade de selecionar a origem real.
    """
    if type(fixture) is not FixtureResposta:
        raise TypeError("Somente fixture de resposta local.")
    dados = R.conferir_claim(uso, xml, intencao, tentativa, certificado_der=certificado_der, **contexto)
    if not tentativa["criado_em"] <= recebido_em <= contexto["agora"]:
        raise ValueError("Horário de captura incompatível.")
    envelope, url, acao, prova = T._requisicao(dados, xml, operacao=tentativa["operacao"],
                                               lote=tentativa["lote"], agora=contexto["agora"])
    if any(tentativa[k] != v for k, v in prova.items()):
        raise ValueError("Requisição não corresponde à tentativa.")
    chamadas = 0
    cab = {"Content-Type": f'application/soap+xml; charset=utf-8; action="{acao}"',
           "Accept": "application/soap+xml, text/xml", "Accept-Encoding": "identity"}

    def atender(request):
        nonlocal chamadas
        chamadas += 1
        if (chamadas != 1 or request.method != "POST" or request.content != envelope
                or hashlib.sha256(str(request.url).encode()).hexdigest() != prova["destino_sha256"]):
            raise ValueError("Chamada sintética divergiu do compromisso.")
        if fixture.falha == "timeout":
            raise httpx.ReadTimeout("timeout sintético", request=request)
        if fixture.falha == "falha":
            raise httpx.ConnectError("falha sintética", request=request)
        return httpx.Response(fixture.status, stream=httpx.ByteStream(fixture.corpo))

    status = corpo = None
    estado = "falha"
    try:
        with httpx.Client(transport=httpx.MockTransport(atender), trust_env=False, follow_redirects=False) as client:
            # Uma única chamada, inclusive em 429/5xx/redirect/timeout. Guarda
            # código e bytes originais (sem parsing ou descarte em HTTP 4xx).
            with client.stream("POST", url, content=envelope, headers=cab) as resp:
                status = resp.status_code
                acumulado = bytearray()
                for bloco in resp.iter_raw():
                    if len(acumulado) + len(bloco) > R._MAX_RESPOSTA:
                        estado = "excedeu_limite"
                        break
                    acumulado.extend(bloco)
                else:
                    corpo, estado = bytes(acumulado), "resposta"
    except httpx.TimeoutException:
        estado, status = "timeout", None
    except httpx.HTTPError:
        estado, status = "falha", None
    if chamadas != 1:
        raise ValueError("Captura sintética não realizou exatamente uma chamada.")
    return CapturaSintetica(
        str(tentativa["id"]), dados["company_id"], dados["uso_id"], prova["requisicao_sha256"],
        prova["destino_sha256"], recebido_em, status, estado, corpo,
        hashlib.sha256(corpo).hexdigest() if corpo is not None else None, chamadas,
    )


def guardar_captura_sintetica(env, captura):
    """Armazena somente evidência do laboratório; nunca muda estado de negócio.

    O contexto da empresa e do autor vem da transação. A tabela separada
    impõe origem e evidência falsa, identidade da tentativa, hash e tamanho.
    Não aceita um suposto resultado autenticado, nem permite atualização.
    """
    from psycopg.pq import TransactionStatus

    from mooduo.orm import AccessError

    if (type(captura) is not CapturaSintetica or captura.chamadas != 1
            or captura.company_id != str(env.company_id)
            or not env.user_id or env.company_id not in env.company_ids):
        raise AccessError("Captura sintética ou empresa incompatível.")
    if env.conn.info.transaction_status != TransactionStatus.INTRANS:
        raise RuntimeError("Captura exige transação preexistente.")
    env.conn.execute(
        "INSERT INTO estoque_brinde_captura_sintetica(tentativa_id,company_id,uso_id,"
        "requisicao_sha256,destino_sha256,recebido_em,status_http,estado_transporte,"
        "resposta,resposta_sha256,autor_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (captura.tentativa_id, captura.company_id, captura.uso_id, captura.requisicao_sha256,
         captura.destino_sha256, captura.recebido_em, captura.status_http, captura.estado_transporte,
         captura.resposta, captura.resposta_sha256, env.user_id))
    return {"tentativa_id": captura.tentativa_id, "origem": captura.origem,
            "evidencia_autenticada": False, "permite_consumir": False,
            "estado_transporte": captura.estado_transporte, "resposta_sha256": captura.resposta_sha256}
