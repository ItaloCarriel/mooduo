"""CIOT pela API de integração da ANTT (PEF — "Documento de Contrato de Serviço, versão Piso Mínimo de Frete 1.2").

Fonte: https://www.gov.br/antt/pt-br/assuntos/cargas/ciot-para-todos-1/dcs_pef_v1-2.pdf (lido em 20/11/2026).
REST/JSON sobre TLS 1.2 com autenticação mútua (certificado A1/A3 da empresa, CNPJ no certificado), serviços POST em
``<base>/{nomeDoServico}``. Homologação e produção têm hosts separados; homologação não gera CIOT válido.

Quem pode usar: a ETC que ela mesma realiza o transporte (veículo da própria frota no RNTRC). Contratação de TAC ou
de TAC equiparado (e subcontratação) é pela instituição de pagamento: o código é informado na viagem à mão.

GERAÇÃO DO IDENTIFICADOR (12 posições): a ANTT distribui o "GeradorCIOT" (DLL .NET) que NÃO calcula nada localmente: ele
chama um serviço da própria ANTT (API Gateway), em dois passos, lidos do IL da DLL oficial (nada foi executado):
  1) POST <base>/token   cabeçalho ``chave: <chave de API>``, corpo ``{}``        -> JSON ``{"token": ...}`` (vale ~1 h)
  2) POST <base>/gerar   cabeçalho ``Authorization: Bearer <token>``, corpo ``{"cpfCnpj": "<CPF/CNPJ>"}``
                         -> JSON com ``dados.ciot`` (ou ``Dados.CIOT``)
A chave de API NÃO está no código: fica na configuração da empresa (Configurações › Frete › CIOT). Ela é a mesma
embutida no gerador oficial. A DLL desliga a verificação do certificado do servidor; aqui a verificação fica LIGADA.
O serviço só tem endereço de produção (não há homologação do gerador): gerar é uma ação real, pede confirmação.

A CONFERIR NA HOMOLOGAÇÃO: unidade de ``PesoCarga`` (enviado em kg), nome do campo de peso no encerramento (a tabela diz
``PesoCarga`` e o exemplo JSON ``DadosCarga.PesoTotalCarga``; segue o exemplo) e a tabela de ``CodigoNaturezaCarga``.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal, ROUND_HALF_UP

from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroFiscal
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteRest

BASES = {1: "https://appservices.antt.gov.br/pefServices/api", 2: "https://appservices-hml.antt.gov.br/pefServices/api"}
SUCESSO = {"110", "111"}            # 110 dados inseridos com sucesso; 111 consulta realizada com sucesso
TIPOS_PAGAMENTO_PIX = 6


class ErroCiot(ErroFiscal):
    codigo = "ciot"

    def __init__(self, cstat, motivo: str, detalhe: str = ""):
        super().__init__(f"CIOT recusado pela ANTT ({cstat}): {motivo}")
        self.cstat, self.motivo, self.detalhe = cstat, motivo, detalhe


def _digitos(v) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


def _num(v, casas=2) -> float:
    # meio para cima, como o resto do fiscal (dinheiro do NFe/CT-e); o padrão do Decimal é meio para o par
    return float(Decimal(str(v or 0)).quantize(Decimal(1).scaleb(-casas), rounding=ROUND_HALF_UP))


class ClienteAntt:
    def __init__(self, sessao, ambiente: int, *, permitir_producao: bool = False):
        if ambiente == 1 and not permitir_producao:
            raise ErroConfiguracao("CIOT em PRODUÇÃO bloqueado: passe permitir_producao=True só após confirmação "
                                   "explícita do responsável.")
        self.rest = ClienteRest(sessao, BASES[ambiente])

    def chamar(self, servico: str, corpo: dict) -> dict:
        status, texto, _n = self.rest.post_json(servico, corpo)
        try:
            dados = json.loads(texto)
        except ValueError:
            raise ErroCiot(status, f"resposta da ANTT não é JSON (HTTP {status})", (texto or "")[:300]) from None
        codigo = str(dados.get("Codigo") or dados.get("codigo") or "")
        if codigo not in SUCESSO:
            raise ErroCiot(codigo or status, str(dados.get("Mensagem") or dados.get("mensagem") or "sem mensagem"),
                           texto[:500])
        return dados

    def consultar_transportador(self, interessado: str, transportador: str, rntrc: str) -> dict:
        return self.chamar("ConsultarSituacaoTransportador", {
            "CpfCnpjInteressado": _digitos(interessado), "CpfCnpjTransportador": _digitos(transportador),
            "RNTRCTransportador": _digitos(rntrc).zfill(9)})

    def consultar_frota(self, interessado: str, transportador: str, rntrc: str, placas: list[str]) -> dict:
        return self.chamar("ConsultarFrotaTransportador", {
            "CpfCnpjInteressado": _digitos(interessado), "CpfCnpjTransportador": _digitos(transportador),
            "RNTRCTransportador": _digitos(rntrc).zfill(9), "Placas": [p.upper() for p in placas]})

    def declarar(self, corpo: dict) -> dict:
        return self.chamar("DeclaracaoOperacaoTransporte", corpo)

    def cancelar(self, ciot16: str, motivo: str) -> dict:
        return self.chamar("CancelamentoOperacaoTransporte", {"CodigoIdentificacaoOperacao": ciot16,
                                                              "MotivoCancelamento": motivo.strip()[:500]})

    def encerrar(self, ciot16: str, peso: Decimal) -> dict:
        return self.chamar("EncerramentoOperacaoTransporte", {
            "CodigoIdentificacaoOperacao": ciot16, "DadosCarga": {"PesoTotalCarga": _num(peso)}})

    def consultar(self, id_operacao: str, ano: int | None = None) -> dict:
        corpo = {"CodigoIdentificacaoOperacao": id_operacao}
        if ano:
            corpo["AnoDeclaracao"] = ano
        return self.chamar("ConsultarCIOTGerado", corpo)


GERADOR_BASE = "https://mtcuybq605.execute-api.sa-east-1.amazonaws.com/api-ciot-prd/GeradorCIOT"


class GeradorCiot:
    """Cliente do gerador de identificador da ANTT (``/token`` e ``/gerar``)."""

    def __init__(self, sessao, chave_api: str, *, base: str = GERADOR_BASE):
        if not (chave_api or "").strip():
            raise ErroConfiguracao("Informe a chave de API do gerador de CIOT em Configurações › Frete › CIOT.")
        self.sessao, self.chave, self.base = sessao, chave_api.strip(), base.rstrip("/")
        self._token: str | None = None

    def _post(self, caminho: str, **kw):
        try:
            return self.sessao.post(self.base + caminho, timeout=30, **kw)
        except Exception as erro:  # noqa: BLE001
            raise ErroCiot("rede", f"falha ao chamar o gerador de CIOT da ANTT: {erro}") from erro

    def token(self) -> str:
        r = self._post("/token", headers={"chave": self.chave, "Accept": "application/json"}, json={})
        if r.status_code >= 400:
            raise ErroCiot(r.status_code, "o gerador recusou a chave de API", r.text[:300])
        try:
            self._token = r.json()["token"]
        except (ValueError, KeyError, TypeError):
            raise ErroCiot(r.status_code, "resposta do gerador sem token", r.text[:300]) from None
        return self._token

    def gerar(self, cpf_cnpj: str) -> str:
        doc = _digitos(cpf_cnpj)
        if len(doc) not in (11, 14):
            raise ValueError("CPF/CNPJ de quem gera o CIOT inválido")
        token = self._token or self.token()
        r = self._post("/gerar", headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                       json={"cpfCnpj": doc})
        if r.status_code >= 400:
            raise ErroCiot(r.status_code, "o gerador não devolveu o CIOT", r.text[:300])
        try:
            dados = r.json()
        except ValueError:
            dados = None
        codigo = None
        if isinstance(dados, dict):
            bloco = dados.get("dados") or dados.get("Dados") or {}
            codigo = bloco.get("ciot") or bloco.get("CIOT") if isinstance(bloco, dict) else None
        else:
            codigo = (r.text or "").strip().strip('"')
        codigo = _digitos(codigo)
        if len(codigo) != 12:
            raise ErroCiot(r.status_code, "o gerador não devolveu um identificador de 12 números", r.text[:300])
        return codigo


def montar_declaracao(*, id_operacao: str, contratado: str, rntrc_contratado: str, contratante: str, destinatario: str,
                      valor_frete: Decimal, agora: dt.datetime, inicio: dt.date, fim: dt.date, veiculos: list[dict],
                      origem_ibge: str, destino_ibge: str, distancia_km: int, natureza: str, peso_kg: Decimal,
                      tipo_carga: int, pagamento: dict, composicao: bool, rntrc_contratante: str = "") -> dict:
    """Corpo de ``DeclaracaoOperacaoTransporte`` para carga lotação (tipo 1), fora de contingência.
    Datas: ``yyyy-MM-ddTHH:mm:ss`` (hora de Brasília) e ``yyyy-MM-dd`` (regra B4)."""
    ident = _digitos(id_operacao)
    if len(ident) != 12:
        raise ValueError("o identificador da operação (CIOT) tem 12 números, gerado com o GeradorCIOT da ANTT")
    corpo = {
        "IdOperacaoTransporte": ident, "TipoOperacao": 1,
        "CpfCnpjContratado": _digitos(contratado), "RNTRCContratado": _digitos(rntrc_contratado).zfill(9),
        "CpfCnpjContratante": _digitos(contratante), "CpfCnpjDestinatario": _digitos(destinatario),
        "ValorFrete": _num(valor_frete), "DataDeclaracao": agora.strftime("%Y-%m-%dT%H:%M:%S"),
        "IndContingencia": False, "DataInicioViagem": inicio.isoformat(), "DataFimViagem": fim.isoformat(),
        "Veiculos": veiculos,
        "OrigemDestino": [{"Origem": {"CodigoMunicipioOrigem": int(origem_ibge)},
                           "Destino": {"CodigoMunicipioDestino": int(destino_ibge)},
                           "DistanciaPercorrida": int(distancia_km)}],
        "DadosCarga": {"CodigoNaturezaCarga": int(_digitos(natureza)), "PesoCarga": _num(peso_kg),
                       "CodigoTipoCarga": int(tipo_carga)},
        "InfPagamento": [pagamento],
        "InfIndicadoresOperacionais": {"IndAltoDesempenho": False, "IndRetornoVazio": False,
                                       "ComposicaoVeicular": bool(composicao)},
    }
    if rntrc_contratante:
        corpo["RNTRCContratante"] = _digitos(rntrc_contratante).zfill(9)
    return corpo


def montar_pagamento(*, creditado: str, pix: str, a_prazo: bool, parcelas: list[tuple[int, dt.date, Decimal]]) -> dict:
    p = {"TipoPagamento": TIPOS_PAGAMENTO_PIX, "ChavePix": pix, "CpfCnpjCreditado": _digitos(creditado),
         "IndPagamento": 1 if a_prazo else 0}
    if a_prazo:
        # o leiaute repete NumeroParcela/DataVencimento/ValorParcela dentro de InfPagamento; uma parcela por item
        n, venc, valor = parcelas[0]
        p.update({"NumeroParcela": n, "DataVencimento": venc.isoformat(), "ValorParcela": _num(valor)})
    return p
