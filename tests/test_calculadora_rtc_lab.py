from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import datetime
from decimal import Decimal

import httpx
import pytest

from mooduo.integrations.calculadora_rtc_lab import (
    MAX_BYTES,
    REVISAO_FONTE,
    AliquotasNominais,
    CalculadoraRTCError,
    CalculadoraRTCLab,
    ItemComparacaoRTC,
    OperacaoComparacaoRTC,
)

BUILD = "1.7.3-0d4b073d"
VERSAO = {"versaoApp": BUILD, "versaoDb": "V0074", "dataVersaoDb": "2026-11-26", "ambiente": "offline"}
CABECALHOS = {"x-calc-app-version": BUILD, "x-calc-db-version": "V0074", "x-warning-dados-simulados": "1"}


def item(numero=1, aliquotas=None):
    return ItemComparacaoRTC(
        numero=numero, ncm="10063021", cst="200", cclass_trib="200003",
        base_calculo=Decimal("100.01"), quantidade=Decimal("20.0000"), unidade="KG",
        aliquotas=aliquotas,
    )


def operacao(ano=2027, mes=3, itens=None):
    if itens is None:
        aliquotas = AliquotasNominais(Decimal("10.4"), Decimal("0.05"), Decimal("0.05")) if ano >= 2027 else None
        itens = (item(aliquotas=aliquotas),)
    return OperacaoComparacaoRTC(
        datetime.fromisoformat(f"{ano}-{mes:02d}-10T10:00:00-04:00"),
        1100205, "RO", 55, itens,
    )


def sucesso(numero=1, estado="CALCULO_SIMULADO"):
    return {
        "nObj": numero, "estadoItem": estado,
        "tribCalc": {"IBSCBS": {"CST": "200", "cClassTrib": "200003",
                     "memoriaCalculo": {"cbs": "Memória sintética", "ibsUF": "UF", "ibsMun": "Mun"}}},
    }


def resposta(*objetos):
    return {"objetos": list(objetos), "total": {"tribCalc": {"IBSCBSTot": {}}}}


def cliente(handler):
    return CalculadoraRTCLab(
        versao_exata=BUILD, habilitar_lab=True, transport=httpx.MockTransport(handler)
    )


def roteiro(data, *, versao=VERSAO, headers=CABECALHOS, capturar=None):
    def handler(request):
        if capturar is not None:
            capturar.append(request)
        assert request.url.host == "127.0.0.1"
        assert request.headers["accept-encoding"] == "identity"
        if request.method == "GET":
            assert request.url.path == "/api/calculadora/dados-abertos/versao"
            return httpx.Response(200, json=versao)
        assert request.method == "POST"
        assert request.url.path == "/api/calculadora/observabilidade/regime-geral"
        assert request.headers["content-type"] == "application/json"
        return httpx.Response(200, json=data, headers=headers)
    return handler


def test_comparacao_2027_contrato_e_memoria_sem_arredondar():
    reqs = []
    resultado = cliente(roteiro(resposta(sucesso()), capturar=reqs)).comparar(operacao())
    assert len(reqs) == 3
    assert [r.method for r in reqs] == ["GET", "POST", "GET"]
    request = reqs[1]
    entrada = json.loads(request.content, parse_float=Decimal)
    assert len(entrada["id"]) == 32 and entrada["versao"] == "1.0.0"
    assert entrada["dhFatoGerador"] == "2027-03-10T10:00:00-04:00"
    assert entrada["tpDoc"] == 55 and entrada["uf"] == "RO" and entrada["municipio"] == 1100205
    assert entrada["itens"] == [{
        "numero": 1, "ncm": "10063021", "cst": "200", "cClassTrib": "200003",
        "baseCalculo": Decimal("100.01"), "quantidade": Decimal("20.0000"), "unidade": "KG",
        "aliquotasNominais": {"cbs": Decimal("10.4"), "ibsEstadual": Decimal("0.05"), "ibsMunicipal": Decimal("0.05")},
    }]
    assert b'"quantidade":20.0000' in request.content
    assert "authorization" not in request.headers
    assert resultado.revisao_fonte == REVISAO_FONTE
    assert resultado.versao_db == "V0074"
    assert resultado.entrada_sha256 == hashlib.sha256(request.content).hexdigest()
    assert resultado.retorno_sha256 == hashlib.sha256(resultado.retorno_json.encode()).hexdigest()
    assert json.loads(resultado.retorno_json)["objetos"][0]["tribCalc"]["IBSCBS"]["memoriaCalculo"]["cbs"] == "Memória sintética"
    assert resultado.todos_itens_calculados and resultado.simulacao
    assert not resultado.transicao_jan_fev_2027


@pytest.mark.parametrize("mes", [1, 2])
def test_transicao_nao_e_calculo_operacional(mes):
    resultado = cliente(roteiro(resposta(sucesso()))).comparar(operacao(mes=mes))
    assert resultado.transicao_jan_fev_2027 and resultado.simulacao


def test_2026_nao_envia_aliquotas_nominais():
    reqs = []
    resultado = cliente(roteiro(
        resposta(sucesso(estado="CALCULADO")),
        headers={"x-calc-app-version": BUILD, "x-calc-db-version": "V0074"}, capturar=reqs,
    )).comparar(operacao(ano=2026))
    assert "aliquotasNominais" not in json.loads(reqs[1].content)["itens"][0]
    assert resultado.todos_itens_calculados
    assert not resultado.simulacao


def test_erro_parcial_http200_nao_e_totalidade_e_retencao_codigo():
    it = operacao().itens[0]
    data = resposta(
        {"nObj": 2, "estadoItem": "INCONSISTENCIA_ENTRADA", "erros": [{"code": "REG-011", "detail": "Erro sintético"}]},
        sucesso(),
    )
    out = cliente(roteiro(data)).comparar(operacao(itens=(it, replace(it, numero=2))))
    assert not out.todos_itens_calculados
    assert out.itens[1].codigos_erro == ("REG-011",)
    assert out.simulacao


@pytest.mark.parametrize("campo,valor", [
    ("versaoApp", "1.7.4-new"), ("versaoDb", "V0073"),
    ("dataVersaoDb", "2026-11-25"), ("ambiente", "online"),
])
def test_metadados_divergentes_bloqueiam_antes_do_post(campo, valor):
    reqs = []
    with pytest.raises(CalculadoraRTCError, match="revisão offline"):
        cliente(roteiro(resposta(sucesso()), versao={**VERSAO, campo: valor}, capturar=reqs)).comparar(operacao())
    assert len(reqs) == 1


def test_versao_muda_entre_calculo_e_confirmacao():
    contador = 0

    def handler(req):
        nonlocal contador
        if req.method == "GET":
            contador += 1
            return httpx.Response(200, json={**VERSAO, "versaoDb": "V0075" if contador == 2 else "V0074"})
        return httpx.Response(200, json=resposta(sucesso()), headers=CABECALHOS)

    with pytest.raises(CalculadoraRTCError, match="revisão offline"):
        cliente(handler).comparar(operacao())


@pytest.mark.parametrize("headers", [
    {"x-calc-app-version": BUILD}, {**CABECALHOS, "x-calc-db-version": "V0075"},
    {"x-calc-app-version": BUILD, "x-calc-db-version": "V0074"},
])
def test_headers_de_calculo_obrigatorios(headers):
    with pytest.raises(CalculadoraRTCError):
        cliente(roteiro(resposta(sucesso()), headers=headers)).comparar(operacao())


@pytest.mark.parametrize("data", [
    resposta(sucesso(numero=2)),
    resposta(sucesso(), sucesso()),
    {"objetos": []},
    resposta({"nObj": 1, "estadoItem": "DESCONHECIDO"}),
    resposta({"nObj": 1, "estadoItem": "FALHA_TECNICA", "erros": []}),
    resposta(sucesso(estado="CALCULADO")),
    resposta({"nObj": 1, "estadoItem": "CALCULO_SIMULADO", "tribCalc": {}}),
    {"objetos": [sucesso()]},
    resposta({"nObj": 1, "estadoItem": "CALCULO_SIMULADO",
              "tribCalc": {"IBSCBS": {"CST": "200", "cClassTrib": "200003"}}}),
    resposta({"nObj": 1, "estadoItem": "CALCULO_SIMULADO",
              "tribCalc": {**sucesso()["tribCalc"], "IS": {}}}),
])
def test_resposta_inconsistente_nao_e_aceita(data):
    with pytest.raises(CalculadoraRTCError):
        cliente(roteiro(data)).comparar(operacao())


@pytest.mark.parametrize("alterado", [
    {"ncm": "00000000"}, {"cst": "000"}, {"cclass_trib": "20003"},
    {"base_calculo": Decimal("10.001")}, {"base_calculo": Decimal("NaN")},
    {"base_calculo": 10.0}, {"base_calculo": Decimal("-1")},
    {"quantidade": Decimal("0")}, {"numero": True}, {"unidade": "KG\n"},
    {"aliquotas": None}, {"aliquotas": AliquotasNominais(Decimal("101"), Decimal("0"), Decimal("0"))},
])
def test_entrada_invalida_nao_chama_motor(alterado):
    reqs = []
    op = operacao()
    with pytest.raises(ValueError):
        cliente(roteiro(resposta(sucesso()), capturar=reqs)).comparar(
            replace(op, itens=(replace(op.itens[0], **alterado),))
        )
    assert reqs == []


def test_duplicidade_itens_e_modelo_nao_admitido():
    op = operacao()
    c = cliente(lambda _: pytest.fail("não deve chamar"))
    for ruim in (replace(op, itens=op.itens * 2), replace(op, modelo=57)):
        with pytest.raises(ValueError):
            c.comparar(ruim)


def test_desabilitado_por_padrao_e_revisao_nao_aprovada():
    with pytest.raises(CalculadoraRTCError, match="desabilitada"):
        CalculadoraRTCLab(versao_exata=BUILD)
    with pytest.raises(CalculadoraRTCError, match="revisão auditada"):
        CalculadoraRTCLab(versao_exata="1.8.0", habilitar_lab=True)


def test_redirecionamento_nunca_seguido():
    reqs = []
    def handler(req):
        reqs.append(req)
        return httpx.Response(302, headers={"location": "https://consumo.tributos.gov.br/"})
    with pytest.raises(CalculadoraRTCError, match="HTTP 302"):
        cliente(handler).comparar(operacao())
    assert len(reqs) == 1


@pytest.mark.parametrize("body", [b'{"versaoApp":1,"versaoApp":2}', b'{"a":NaN}', b'[' + b" " * MAX_BYTES + b"]"])
def test_json_invalido_ou_excedente_falha(body):
    with pytest.raises(CalculadoraRTCError):
        cliente(lambda _: httpx.Response(200, content=body, headers={"content-type": "application/json"})).comparar(operacao())


def test_timeout_nao_repassa_dados_da_excecao():
    def handler(_):
        raise httpx.ReadTimeout("não deve expor segredo interno")
    with pytest.raises(CalculadoraRTCError) as exc:
        cliente(handler).comparar(operacao())
    assert "segredo" not in str(exc.value)



def test_todos_itens_em_erro_em_2027_continuam_simulacao():
    data = {"objetos": [{"nObj": 1, "estadoItem": "NAO_IMPLEMENTADO",
                        "erros": [{"code": "REG-011"}]}]}
    headers = {"x-calc-app-version": BUILD, "x-calc-db-version": "V0074"}
    out = cliente(roteiro(data, headers=headers)).comparar(operacao())
    assert not out.todos_itens_calculados
    assert out.simulacao
