"""Cliente de comparação LAB da Calculadora RTC oficial (regime regular).

Não integra faturamento, XML, apuração, pagamento nem decide tributo devido.
O serviço é local (loopback), e a versão auditada antecede o acordo de 24/12.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx

FONTE = "https://github.com/ReceitaFederal/calculadora-rtc-regime-regular"
REVISAO_FONTE = "0d4b073da96db8d015e50736d1552bbc7623224e"
VERSAO_APP = "1.7.3"
VERSAO_DB = "V0074"
DATA_DB = "2026-11-26"
MAX_ITENS = 100
MAX_BYTES = 4 * 1024 * 1024
_ESTADOS_OK = frozenset({"CALCULADO", "CALCULO_SIMULADO"})
_ESTADOS_ERRO = frozenset({"INCONSISTENCIA_ENTRADA", "NAO_IMPLEMENTADO", "FALHA_TECNICA"})


class CalculadoraRTCError(RuntimeError):
    """Falha segura: não inclui URL, entrada, corpo, memória ou dados fiscais."""


def _decimal(valor: Decimal, *, inteiros: int, fracoes: int) -> Decimal:
    if not isinstance(valor, Decimal) or not valor.is_finite() or valor < 0:
        raise ValueError("Informe Decimal finito não negativo.")
    if valor >= Decimal(10) ** inteiros or valor.as_tuple().exponent < -fracoes:
        raise ValueError("Precisão fora do contrato da calculadora.")
    return valor


def _codigo(valor: str, digitos: int) -> str:
    if not isinstance(valor, str) or not re.fullmatch(r"[0-9]{" + str(digitos) + "}", valor):
        raise ValueError("Código fiscal fora do formato esperado.")
    return valor


def _json_exato(valor: Any) -> str:
    """JSON restrito ao payload construído localmente, sem conversão para float."""
    if isinstance(valor, Decimal):
        return format(valor, "f")
    if isinstance(valor, dict):
        return "{" + ",".join(json.dumps(k) + ":" + _json_exato(v) for k, v in valor.items()) + "}"
    if isinstance(valor, list):
        return "[" + ",".join(_json_exato(i) for i in valor) + "]"
    if type(valor) in (str, int):
        return json.dumps(valor, ensure_ascii=True, allow_nan=False)
    raise ValueError("Tipo não admitido no payload RTC.")


def _sem_duplicatas(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    resultado = {}
    for chave, valor in pares:
        if chave in resultado:
            raise ValueError("Chave JSON duplicada.")
        resultado[chave] = valor
    return resultado


def _nao_finito(_: str) -> None:
    raise ValueError("Número JSON não finito.")


@dataclass(frozen=True)
class AliquotasNominais:
    """Percentuais explícitos da política fiscal; não inferidos pelo adaptador."""

    cbs: Decimal
    ibs_estadual: Decimal
    ibs_municipal: Decimal

    def _payload(self) -> dict[str, Decimal]:
        valores = {
            "cbs": self.cbs,
            "ibsEstadual": self.ibs_estadual,
            "ibsMunicipal": self.ibs_municipal,
        }
        for valor in valores.values():
            if _decimal(valor, inteiros=3, fracoes=4) > 100:
                raise ValueError("Alíquota nominal maior que 100%.")
        return valores


@dataclass(frozen=True)
class ItemComparacaoRTC:
    """Item de mercadoria de NF-e/NFC-e, com base já apurada fora do cliente."""

    numero: int
    ncm: str
    cst: str
    cclass_trib: str
    base_calculo: Decimal
    quantidade: Decimal
    unidade: str
    aliquotas: AliquotasNominais | None = None

    def _payload(self, ano: int) -> dict[str, Any]:
        if type(self.numero) is not int or not 1 <= self.numero <= 9999999:
            raise ValueError("Número do item inválido.")
        if _codigo(self.ncm, 8) == "00000000":
            raise ValueError("NCM de mercadoria não pode ser zero.")
        _codigo(self.cst, 3)
        _codigo(self.cclass_trib, 6)
        if not self.cclass_trib.startswith(self.cst):
            raise ValueError("CST e cClassTrib incompatíveis.")
        if not isinstance(self.unidade, str) or not re.fullmatch(r"[A-Za-z0-9]{1,6}", self.unidade):
            raise ValueError("Unidade inválida para este laboratório.")
        if _decimal(self.quantidade, inteiros=11, fracoes=4) <= 0:
            raise ValueError("Quantidade deve ser positiva.")
        if (ano >= 2027) != (self.aliquotas is not None):
            raise ValueError("Alíquotas nominais exigidas a partir de 2027; antes, omita-as.")
        resultado = {
            "numero": self.numero,
            "ncm": self.ncm,
            "cst": self.cst,
            "cClassTrib": self.cclass_trib,
            "baseCalculo": _decimal(self.base_calculo, inteiros=13, fracoes=2),
            "quantidade": self.quantidade,
            "unidade": self.unidade,
        }
        if self.aliquotas is not None:
            resultado["aliquotasNominais"] = self.aliquotas._payload()
        return resultado


@dataclass(frozen=True)
class OperacaoComparacaoRTC:
    """Cenário sintético, sem CNPJ, CPF, identificador real ou emissão fiscal."""

    fato_gerador: datetime
    municipio: int
    uf: str
    modelo: int
    itens: tuple[ItemComparacaoRTC, ...]

    def _payload(self) -> dict[str, Any]:
        if (
            not isinstance(self.fato_gerador, datetime)
            or self.fato_gerador.utcoffset() is None
            or self.fato_gerador.year not in (2026, 2027)
        ):
            raise ValueError("Informe fato gerador de 2026/2027 com fuso explícito.")
        if type(self.municipio) is not int or not 1000000 <= self.municipio <= 9999999:
            raise ValueError("Município deve conter 7 dígitos IBGE.")
        if not isinstance(self.uf, str) or self.uf not in {
            "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS",
            "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
            "SP", "SE", "TO",
        }:
            raise ValueError("UF inválida.")
        if type(self.modelo) is not int or self.modelo not in (55, 65):
            raise ValueError("Este recorte aceita somente NF-e/NFC-e de mercadoria.")
        if not isinstance(self.itens, tuple) or not 1 <= len(self.itens) <= MAX_ITENS:
            raise ValueError("Quantidade de itens fora do limite do laboratório.")
        itens = [item._payload(self.fato_gerador.year) for item in self.itens]
        if len({i["numero"] for i in itens}) != len(itens):
            raise ValueError("Número de item duplicado.")
        return {
            "id": uuid.uuid4().hex,
            "versao": "1.0.0",
            "dhFatoGerador": self.fato_gerador.isoformat(),
            "municipio": self.municipio,
            "uf": self.uf,
            "tpDoc": self.modelo,
            "itens": itens,
        }


@dataclass(frozen=True)
class ResultadoItemRTC:
    numero: int
    estado: str
    codigos_erro: tuple[str, ...]


@dataclass(frozen=True)
class EvidenciaComparacaoRTC:
    """Evidência imutável para o laboratório; nunca um lançamento autorizado."""

    fonte: str
    revisao_fonte: str
    versao_app: str
    versao_db: str
    data_db: str
    registrado_em: str
    entrada_sha256: str
    retorno_sha256: str
    entrada_json: str = field(repr=False)
    retorno_json: str = field(repr=False)
    itens: tuple[ResultadoItemRTC, ...]
    aviso_simulado: str | None
    transicao_jan_fev_2027: bool
    aliquotas_nominais_informadas: bool

    @property
    def todos_itens_calculados(self) -> bool:
        return all(i.estado in _ESTADOS_OK for i in self.itens)

    @property
    def simulacao(self) -> bool:
        return (
            self.aviso_simulado is not None
            or self.aliquotas_nominais_informadas
            or self.transicao_jan_fev_2027
            or any(i.estado == "CALCULO_SIMULADO" for i in self.itens)
        )


class CalculadoraRTCLab:
    """Inativo por omissão: chamada explícita em cenário sintético local."""

    def __init__(
        self,
        *,
        versao_exata: str,
        porta: int = 8080,
        habilitar_lab: bool = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if habilitar_lab is not True:
            raise CalculadoraRTCError("Comparação RTC desabilitada.")
        # O serviço pode incluir sufixo de build na versão. O operador precisa
        # confirmar o EXATO valor de build inspecionado; não é prova de digest.
        if not isinstance(versao_exata, str) or not re.fullmatch(
            r"1\.7\.3(?:-[a-f0-9]{8,40})?", versao_exata
        ):
            raise CalculadoraRTCError("Versão do motor fora da revisão auditada.")
        if type(porta) is not int or not 1 <= porta <= 65535:
            raise ValueError("Porta local inválida.")
        self._base = f"http://127.0.0.1:{porta}/api/calculadora"
        self._versao_exata = versao_exata
        self._transport = transport

    @staticmethod
    def _json_response(
        client: httpx.Client, metodo: str, url: str, *, content: bytes | None = None
    ) -> tuple[dict[str, Any], str, httpx.Headers]:
        headers = {"Accept": "application/json"}
        if content is not None:
            headers["Content-Type"] = "application/json"
        try:
            with client.stream(metodo, url, content=content, headers=headers) as response:
                # Não segue redirecionamento nem devolve o corpo da falha ao chamador.
                if response.status_code != 200:
                    raise CalculadoraRTCError(f"Calculadora local respondeu HTTP {response.status_code}.")
                if response.headers.get("content-type", "").split(";")[0].strip() != "application/json":
                    raise CalculadoraRTCError("Resposta local não é JSON.")
                # Não solicitar/aceitar compactação: limita bytes recebidos antes de parsear.
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise CalculadoraRTCError("Compactação da resposta não admitida.")
                partes = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    if len(partes) + len(chunk) > MAX_BYTES:
                        raise CalculadoraRTCError("Resposta ultrapassou o limite do laboratório.")
                    partes.extend(chunk)
                raw = bytes(partes).decode("utf-8")
                data = json.loads(
                    raw, parse_float=Decimal, parse_constant=_nao_finito,
                    object_pairs_hook=_sem_duplicatas,
                )
                if not isinstance(data, dict):
                    raise CalculadoraRTCError("Contrato da resposta local inválido.")
                return data, raw, response.headers
        except (httpx.HTTPError, ValueError, RecursionError):
            raise CalculadoraRTCError("Falha de comunicação ou JSON inválido na calculadora local.") from None

    def _confirmar_versao(self, client: httpx.Client) -> None:
        data, _, _ = self._json_response(client, "GET", self._base + "/dados-abertos/versao")
        if (
            data.get("versaoApp") != self._versao_exata
            or data.get("versaoDb") != VERSAO_DB
            or data.get("dataVersaoDb") != DATA_DB
            or data.get("ambiente") != "offline"
        ):
            raise CalculadoraRTCError("Motor, base ou ambiente não correspondem à revisão offline auditada.")

    def comparar(self, operacao: OperacaoComparacaoRTC) -> EvidenciaComparacaoRTC:
        """Executa observabilidade local e conserva as memórias de cálculo retornadas.

        A decisão fiscal NÃO altera o comportamento do ERP; mesmo CALCULADO
        significa somente que a calculadora auditada processou o cenário.
        """
        payload = operacao._payload()
        entrada = _json_exato(payload)
        corpo = entrada.encode("utf-8")
        with httpx.Client(
            transport=self._transport, trust_env=False, follow_redirects=False,
            timeout=httpx.Timeout(15.0, connect=2.0),
            headers={"Accept-Encoding": "identity"},
        ) as client:
            self._confirmar_versao(client)
            data, raw, headers = self._json_response(
                client, "POST", self._base + "/observabilidade/regime-geral", content=corpo
            )
            if (
                headers.get("x-calc-app-version") != self._versao_exata
                or headers.get("x-calc-db-version") != VERSAO_DB
            ):
                raise CalculadoraRTCError("Versão da resposta não corresponde à revisão verificada.")
            self._confirmar_versao(client)
        objetos = data.get("objetos")
        if not isinstance(objetos, list) or len(objetos) != len(operacao.itens):
            raise CalculadoraRTCError("Resposta sem correspondência exata dos itens enviados.")
        solicitados = {i.numero: i for i in operacao.itens}
        resultados = {}
        ano = operacao.fato_gerador.year
        aviso = headers.get("x-warning-dados-simulados")
        for obj in objetos:
            if not isinstance(obj, dict):
                raise CalculadoraRTCError("Objeto de cálculo inválido.")
            numero, estado = obj.get("nObj"), obj.get("estadoItem")
            if type(numero) is not int or numero not in solicitados or numero in resultados:
                raise CalculadoraRTCError("Item não solicitado ou duplicado na resposta.")
            if not isinstance(estado, str) or estado not in _ESTADOS_OK | _ESTADOS_ERRO:
                raise CalculadoraRTCError("Estado do item não reconhecido.")
            codigos = ()
            if estado in _ESTADOS_OK:
                trib = obj.get("tribCalc")
                ibscbs = trib.get("IBSCBS") if isinstance(trib, dict) else None
                original = solicitados[numero]
                if (
                    not isinstance(ibscbs, dict)
                    or ibscbs.get("CST") != original.cst
                    or ibscbs.get("cClassTrib") != original.cclass_trib
                    or obj.get("erros")
                    or trib.get("IS") is not None
                ):
                    raise CalculadoraRTCError("Resultado tributário incompatível com o item.")
                memoria = ibscbs.get("memoriaCalculo")
                if not isinstance(memoria, dict) or not any(
                    isinstance(memoria.get(k), str) and memoria[k].strip()
                    for k in ("cbs", "ibsUF", "ibsMun")
                ):
                    raise CalculadoraRTCError("Resposta sem memória de cálculo para comparação.")
                if ano >= 2027 and (estado != "CALCULO_SIMULADO" or not aviso):
                    raise CalculadoraRTCError("Resultado de 2027 sem identificação de simulação.")
            else:
                erros = obj.get("erros")
                if not isinstance(erros, list) or not erros:
                    raise CalculadoraRTCError("Falha de item sem diagnóstico.")
                if any(
                    not isinstance(e, dict) or not isinstance(e.get("code"), str)
                    or not re.fullmatch(r"[A-Z0-9-]{1,32}", e["code"])
                    for e in erros
                ):
                    raise CalculadoraRTCError("Diagnóstico de item fora do contrato.")
                codigos = tuple(e["code"] for e in erros)
            resultados[numero] = ResultadoItemRTC(numero, estado, codigos)
        if all(r.estado in _ESTADOS_OK for r in resultados.values()) and not isinstance(data.get("total"), dict):
            raise CalculadoraRTCError("Resposta completa sem totalização.")
        return EvidenciaComparacaoRTC(
            fonte=FONTE, revisao_fonte=REVISAO_FONTE,
            versao_app=self._versao_exata, versao_db=VERSAO_DB, data_db=DATA_DB,
            registrado_em=datetime.now(UTC).isoformat(),
            entrada_sha256=hashlib.sha256(corpo).hexdigest(),
            retorno_sha256=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            entrada_json=entrada, retorno_json=raw,
            itens=tuple(resultados[i.numero] for i in operacao.itens),
            aviso_simulado=aviso,
            transicao_jan_fev_2027=ano == 2027 and operacao.fato_gerador.month <= 2,
            aliquotas_nominais_informadas=ano >= 2027,
        )

