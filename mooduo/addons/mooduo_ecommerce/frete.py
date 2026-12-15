"""Cotação somente: nenhuma operação deste módulo contrata entregador."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal

import httpx

from ...config import settings
from . import servico as S

PROVEDORES = {"99": "99 Entrega", "uber": "Uber Direct"}
IDS = {p: uuid.uuid5(uuid.NAMESPACE_URL, "mooduo:ecommerce:frete:" + p) for p in PROVEDORES}
CAMPOS = ("cep", "logradouro", "numero", "complemento", "bairro", "cidade", "uf")
_LIMITE = threading.Lock()
_SIMULTANEAS = threading.BoundedSemaphore(3)
_JANELAS: dict[str, deque] = {}


@dataclass(frozen=True)
class Endereco:
    cep: str
    logradouro: str
    numero: str
    complemento: str
    bairro: str
    cidade: str
    uf: str

    @classmethod
    def ler(cls, dados):
        v = {c: " ".join(str(dados.get(c, "")).split()) for c in CAMPOS}
        v["cep"] = S.cep_valido(v["cep"])
        v["uf"] = v["uf"].upper()
        if (not v["cep"] or not re.fullmatch("[A-Z]{2}", v["uf"])
                or any(not 1 <= len(v[k]) <= limite for k, limite in
                       (("logradouro", 85), ("numero", 12), ("bairro", 35), ("cidade", 35)))
                or len(v["complemento"]) > 25):
            raise S.LojaErro("Informe CEP, rua, número, bairro, cidade e UF para cotar o frete.")
        return cls(**v)

    def texto(self):
        return ", ".join(x for x in (self.logradouro, self.numero, self.complemento, self.bairro,
                                      self.cidade + "-" + self.uf, self.cep) if x)

    def nove(self):
        return {"street": self.logradouro, "number": self.numero, "complement": self.complemento,
                "neighborhood": self.bairro, "city": self.cidade, "state": self.uf, "CEP": self.cep[:5] + "-" + self.cep[5:],
                "country": "BRASIL"}

    def uber(self):
        return json.dumps({"street_address": [self.logradouro + ", " + self.numero,
                                               " - ".join(filter(None, (self.bairro, self.complemento)))],
                           "state": self.uf, "city": self.cidade, "zip_code": self.cep, "country": "BR"},
                          ensure_ascii=False)


def configuracao(company_id):
    try:
        raw = json.loads(os.getenv("MOODUO_ECOMMERCE_FRETE_JSON", "{}"))
        cfg = raw.get(str(company_id), {}) if isinstance(raw, dict) else {}
        if not isinstance(cfg, dict):
            return {}
        origem = Endereco.ler(cfg.get("origem")) if isinstance(cfg.get("origem"), dict) else None
        if not origem:
            return {}
        ativos = {}
        for p in PROVEDORES:
            info = cfg.get(p)
            if not isinstance(info, dict) or info.get("ativo") is not True:
                continue
            if any(not isinstance(info.get(k), str) or not info[k].strip()
                   for k in ("client_id", "client_secret")):
                continue
            if p == "uber" and not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(info.get("customer_id", ""))):
                continue
            if p == "99" and info.get("veiculo", "entrega_moto") not in ("entrega_moto", "entrega_car"):
                continue
            ativos[p] = (origem, info)
        return ativos
    except (ValueError, TypeError):
        return {}


def _limitar(chave, agora):
    with _LIMITE:
        for k in list(_JANELAS):
            if not _JANELAS[k] or _JANELAS[k][-1] <= agora - 60:
                _JANELAS.pop(k)
        janela = _JANELAS.setdefault(chave, deque())
        while janela and janela[0] <= agora - 60:
            janela.popleft()
        if len(janela) >= 30:
            raise S.LojaErro("Muitas cotações seguidas. Aguarde um minuto e tente novamente.")
        janela.append(agora)


def _json(cliente, url, **kwargs):
    r = cliente.post(url, **kwargs)
    r.raise_for_status()
    dado = r.json()
    if not isinstance(dado, dict):
        raise ValueError("Resposta inválida")
    return dado


def _dados_99(dado):
    if dado.get("errno") != 0 or not isinstance(dado.get("data"), dict):
        raise ValueError("99 indisponível")
    return dado["data"]


def _timestamp(raw):
    if isinstance(raw, bool):
        raise ValueError("Vencimento inválido")
    if isinstance(raw, (int, str)) and str(raw).isdigit():
        n = int(raw)
        return n // 1000 if n >= 10**12 else n
    dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    if dt.utcoffset() is None:
        raise ValueError("Vencimento sem fuso")
    return int(dt.timestamp())


def _cotacao(p, origem, destino, info, *, agora, cliente):
    auth = {k: info[k] for k in ("client_id", "client_secret")}
    auth["grant_type"] = "client_credentials"
    if p == "99":
        base = "https://entrega-api.99app.com"
        token = _dados_99(_json(cliente, base + "/oauth/v1/token", json={**auth, "scope": "entrega.order"}))
        body = {"vehicle_type": info.get("veiculo", "entrega_moto"), "external_order_id": uuid.uuid4().hex,
                "pickup_info": {"structured_address": origem.nove()},
                "dropoff_info": {"structured_address": destino.nove()}}
        dado = _dados_99(_json(cliente, base + "/entrega/v1/order/estimate", json=body, headers=_bearer(token)))
        exp = _timestamp(dado.get("expires_time"))
        minutos = dado.get("delivery_duration")
    else:
        token = _json(cliente, "https://auth.uber.com/oauth/v2/token", data={**auth, "scope": "eats.deliveries"})
        url = "https://api.uber.com/v1/customers/" + info["customer_id"] + "/delivery_quotes"
        dado = _json(cliente, url, json={"pickup_address": origem.uber(), "dropoff_address": destino.uber()},
                     headers=_bearer(token))
        exp = _timestamp(dado.get("expires"))
        minutos = dado.get("duration")
    fee, ref = dado.get("fee"), dado.get("id")
    moedas = {"BRL", "R$"} if p == "99" else {"BRL"}
    if (str(dado.get("currency")).strip().upper() not in moedas or type(fee) is not int or not 0 <= fee <= 10_000_000
            or not isinstance(ref, str) or not 1 <= len(ref) <= 120 or exp <= agora):
        raise ValueError("Cotação inválida")
    return {"centavos": fee, "ref": ref, "expira": min(agora + 600, exp),
            "minutos": minutos if type(minutos) is int and 0 < minutos < 1440 else None}


def _bearer(token):
    valor = token.get("access_token")
    if not isinstance(valor, str) or not valor or len(valor) > 8192:
        raise ValueError("Token inválido")
    return {"Authorization": "Bearer " + valor}


def _digest(*dados):
    payload = json.dumps(dados, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(settings.secret_key.encode(), payload, hashlib.sha256).hexdigest()


def _vinculo(empresa, site, sessao, quantidades, destino, origem, info):
    # Não guarda endereços nem credenciais no cookie assinado.
    return _digest(str(empresa), str(site), sessao["token"], sessao["chave"],
                   sorted((str(k), v) for k, v in quantidades.items()), asdict(destino), asdict(origem),
                   info.get("client_id"), info.get("customer_id"), info.get("veiculo"), info.get("client_secret"))


def cotar(empresa, site, sessao, quantidades, destino, *, agora=None, cliente=None):
    agora = int(time.time()) if agora is None else agora
    ativos = configuracao(empresa)
    if not ativos:
        return {}
    _limitar(str(site), agora)

    def executar(http):
        respostas = {}
        for p, (origem, info) in ativos.items():
            try:
                quote = _cotacao(p, origem, destino, info, agora=agora, cliente=http)
            except (httpx.HTTPError, ValueError, TypeError, OverflowError):
                continue  # Provedor independente: uma falha não impede outra opção nem retirada.
            respostas[p] = {**quote, "vinculo": _vinculo(empresa, site, sessao, quantidades, destino, origem, info)}
        return respostas

    if cliente is not None:
        return executar(cliente)
    if not _SIMULTANEAS.acquire(blocking=False):
        raise S.LojaErro("A cotação está ocupada. Aguarde alguns segundos e tente novamente.")
    try:
        with httpx.Client(timeout=3, follow_redirects=False, trust_env=False) as http:
            return executar(http)
    finally:
        _SIMULTANEAS.release()


def opcoes(empresa, site, sessao, quantidades, destino, *, agora=None):
    agora = int(time.time()) if agora is None else agora
    resultados = []
    for p, (origem, info) in configuracao(empresa).items():
        c = sessao.get("fretes", {}).get(p)
        if (not c or c["expira"] <= agora or not
                hmac.compare_digest(c["vinculo"], _vinculo(empresa, site, sessao, quantidades, destino, origem, info))):
            continue
        resultados.append({"id": IDS[p], "tipo": "cotada", "nome": PROVEDORES[p],
                           "valor": Decimal(c["centavos"]) / 100, "minutos": c["minutos"], "ref": c["ref"],
                           "provedor": p})
    return resultados
