"""Consulta de CNPJ (Minha Receita) e CEP (ViaCEP, com BrasilAPI de reserva).

Local-first: estas consultas só *ajudam* a preencher o cadastro. Sem internet,
ou se o serviço estiver fora, nada quebra: a tela avisa (em âmbar) e a pessoa
preenche à mão.

* ``consultar_cnpj(cnpj)`` → dicionário com os nomes de campo do Mooduo
  (``razao_social``, ``nome_fantasia``, ``cep``, ``logradouro``, ``numero``,
  ``complemento``, ``bairro``, ``municipio``, ``uf``, ``municipio_ibge``,
  ``telefone``, ``email``, ``regime_tributario``) e informações extras
  (``situacao``, ``ativa``, ``cnae_fiscal``, ``cnae_descricao``,
  ``matriz_filial``, ``inicio_atividade``).
* ``consultar_cep(cep)`` → ``cep``, ``logradouro``, ``complemento``, ``bairro``,
  ``municipio``, ``uf``, ``municipio_ibge``.

Erros viram ``ConsultaErro`` com ``tipo`` = ``invalido`` | ``nao_encontrado`` |
``offline`` e uma mensagem curta em português para mostrar na tela.
Resultados ficam em cache na memória do processo (CNPJ 24 h, CEP 7 dias).
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

import httpx

CNPJ_URL = "https://minhareceita.org/{cnpj}"
CEP_URLS = ("https://viacep.com.br/ws/{cep}/json/", "https://brasilapi.com.br/api/cep/v2/{cep}")
TIMEOUT = 5.0
CNPJ_TTL = 24 * 3600
CEP_TTL = 7 * 24 * 3600
CACHE_MAX = 512

MSG_OFFLINE_CNPJ = "Sem internet ou a Receita não respondeu. Preencha os dados manualmente."
MSG_OFFLINE_CEP = "Sem internet ou o serviço de CEP não respondeu. Preencha o endereço manualmente."

# Para testes (e para quem precisar de proxy): fábrica do cliente HTTP.
client_factory: Callable[[], httpx.Client] = lambda: httpx.Client(  # noqa: E731
    timeout=TIMEOUT, headers={"User-Agent": "Mooduo/1.0 (+https://mooduo.com.br)"}, follow_redirects=True)


class ConsultaErro(Exception):
    def __init__(self, tipo: str, mensagem: str):
        super().__init__(mensagem)
        self.tipo, self.mensagem = tipo, mensagem

    @property
    def status(self) -> int:
        return {"invalido": 422, "nao_encontrado": 404, "offline": 503}.get(self.tipo, 400)


# --------------------------------------------------------------------------- cache
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()


def _cache_get(key: str) -> dict | None:
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > time.monotonic():
            return dict(hit[1])
        _cache.pop(key, None)
    return None


def _cache_put(key: str, value: dict, ttl: int) -> None:
    with _lock:
        if len(_cache) >= CACHE_MAX:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[: CACHE_MAX // 4]:
                _cache.pop(k, None)
        _cache[key] = (time.monotonic() + ttl, dict(value))


def limpar_cache() -> None:
    with _lock:
        _cache.clear()


# --------------------------------------------------------------------------- utilidades
def so_digitos(s: Any) -> str:
    return "".join(ch for ch in str(s or "") if ch.isdigit())


def cnpj_valido(c: str | None) -> bool:
    c = so_digitos(c)
    if len(c) != 14 or c == c[0] * 14:
        return False

    def dv(base: str) -> str:
        pesos = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2][-len(base):]
        r = sum(int(a) * b for a, b in zip(base, pesos)) % 11
        return "0" if r < 2 else str(11 - r)

    return c[12] == dv(c[:12]) and c[13] == dv(c[:13])


def formata_telefone(t: Any) -> str:
    d = so_digitos(t)
    if len(d) == 10:
        return f"({d[:2]}) {d[2:6]}-{d[6:]}"
    if len(d) == 11:
        return f"({d[:2]}) {d[2:7]}-{d[7:]}"
    return d


def _txt(v: Any) -> str:
    return " ".join(str(v).split()) if v not in (None, "") else ""


def _get(url: str) -> httpx.Response:
    with client_factory() as c:
        return c.get(url)


# --------------------------------------------------------------------------- CNPJ
def regime_de(d: dict) -> str:
    """MEI → ``mei``; Simples Nacional → ``simples``; senão ``normal`` (Lucro Presumido/Real)."""
    if d.get("opcao_pelo_mei") is True:
        return "mei"
    if d.get("opcao_pelo_simples") is True:
        return "simples"
    return "normal"


def normaliza_cnpj(d: dict) -> dict:
    tipo = _txt(d.get("descricao_tipo_de_logradouro"))
    rua = _txt(d.get("logradouro"))
    if tipo and rua and not rua.upper().startswith(tipo.upper()):
        rua = f"{tipo} {rua}"
    ibge = so_digitos(d.get("codigo_municipio_ibge"))
    situacao = _txt(d.get("descricao_situacao_cadastral")).upper()
    return {
        "cnpj": so_digitos(d.get("cnpj")),
        "razao_social": _txt(d.get("razao_social")),
        "nome_fantasia": _txt(d.get("nome_fantasia")),
        "cep": so_digitos(d.get("cep"))[:8],
        "logradouro": rua,
        "numero": _txt(d.get("numero")),
        "complemento": _txt(d.get("complemento")),
        "bairro": _txt(d.get("bairro")),
        "municipio": _txt(d.get("municipio")),
        "uf": _txt(d.get("uf")).upper(),
        "municipio_ibge": ibge if len(ibge) == 7 else "",
        "telefone": formata_telefone(d.get("ddd_telefone_1") or d.get("ddd_telefone_2")),
        "email": _txt(d.get("email")).lower(),
        "regime_tributario": regime_de(d),
        # extras (não são campos do cadastro)
        "situacao": situacao,
        "ativa": situacao == "ATIVA",
        "cnae_fiscal": str(d.get("cnae_fiscal") or ""),
        "cnae_descricao": _txt(d.get("cnae_fiscal_descricao")),
        "matriz_filial": _txt(d.get("descricao_identificador_matriz_filial")).title(),
        "inicio_atividade": _txt(d.get("data_inicio_atividade")),
        "fonte": "Minha Receita",
    }


def consultar_cnpj(cnpj: str) -> dict:
    c = so_digitos(cnpj)
    if not cnpj_valido(c):
        raise ConsultaErro("invalido", "CNPJ inválido: confira os 14 números.")
    hit = _cache_get("cnpj:" + c)
    if hit:
        return hit
    try:
        r = _get(CNPJ_URL.format(cnpj=c))
    except httpx.HTTPError:
        raise ConsultaErro("offline", MSG_OFFLINE_CNPJ) from None
    if r.status_code == 404:
        raise ConsultaErro("nao_encontrado", "CNPJ não encontrado na Receita. Confira os números ou preencha manualmente.")
    if r.status_code != 200:
        raise ConsultaErro("offline", MSG_OFFLINE_CNPJ)
    try:
        data = normaliza_cnpj(r.json())
    except (ValueError, AttributeError):
        raise ConsultaErro("offline", MSG_OFFLINE_CNPJ) from None
    _cache_put("cnpj:" + c, data, CNPJ_TTL)
    return data


# --------------------------------------------------------------------------- CEP
def _normaliza_viacep(d: dict) -> dict | None:
    if not isinstance(d, dict) or d.get("erro"):
        return None
    return {"cep": so_digitos(d.get("cep")), "logradouro": _txt(d.get("logradouro")),
            "complemento": _txt(d.get("complemento")), "bairro": _txt(d.get("bairro")),
            "municipio": _txt(d.get("localidade")), "uf": _txt(d.get("uf")).upper(),
            "municipio_ibge": so_digitos(d.get("ibge")), "fonte": "ViaCEP"}


def _normaliza_brasilapi(d: dict) -> dict | None:
    if not isinstance(d, dict) or not d.get("city"):
        return None
    ibge = d.get("ibge") or {}
    return {"cep": so_digitos(d.get("cep")), "logradouro": _txt(d.get("street")), "complemento": "",
            "bairro": _txt(d.get("neighborhood")), "municipio": _txt(d.get("city")), "uf": _txt(d.get("state")).upper(),
            "municipio_ibge": so_digitos(ibge.get("city") if isinstance(ibge, dict) else ""), "fonte": "BrasilAPI"}


def consultar_cep(cep: str) -> dict:
    c = so_digitos(cep)
    if len(c) != 8:
        raise ConsultaErro("invalido", "CEP inválido: use os 8 números.")
    hit = _cache_get("cep:" + c)
    if hit:
        return hit
    offline = 0
    for url, norm in zip(CEP_URLS, (_normaliza_viacep, _normaliza_brasilapi)):
        try:
            r = _get(url.format(cep=c))
        except httpx.HTTPError:
            offline += 1
            continue
        if r.status_code >= 500:
            offline += 1
            continue
        if r.status_code != 200:
            continue
        try:
            data = norm(r.json())
        except ValueError:
            offline += 1
            continue
        if data:
            data["cep"] = data["cep"] or c
            _cache_put("cep:" + c, data, CEP_TTL)
            return data
    if offline == len(CEP_URLS):
        raise ConsultaErro("offline", MSG_OFFLINE_CEP)
    raise ConsultaErro("nao_encontrado", "CEP não encontrado. Confira os números ou preencha o endereço manualmente.")
