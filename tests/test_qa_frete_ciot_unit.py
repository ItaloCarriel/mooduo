"""QA — CIOT (mooduo_frete/ciot.py), parte pura: cliente da ANTT, gerador do identificador e montagem do corpo.

A ANTT é sempre simulada com ``httpx.MockTransport`` (nunca rede real). Casos listados em docs/qa/frete.md.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal as D

import httpx
import pytest

from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroFiscal
from mooduo.addons.mooduo_frete import ciot as C


def _sessao(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def _antt(resposta, registro=None):
    def h(req):
        if registro is not None:
            registro.append((req.url.path.rsplit("/", 1)[-1], json.loads(req.content)))
        return resposta(req) if callable(resposta) else httpx.Response(200, json=resposta)

    return C.ClienteAntt(_sessao(h), 2)


# --------------------------------------------------------------------------- helpers
@pytest.mark.parametrize("entrada, esperado", [("12.345.678/0001-95", "12345678000195"), (None, ""), ("", ""), (123, "123"),
                                               ("abc", "")])
def test_digitos_deve_manter_so_numeros(entrada, esperado):
    assert C._digitos(entrada) == esperado


@pytest.mark.parametrize("entrada, esperado", [("10", 10.0), (None, 0.0), (0, 0.0), (D("820.555"), 820.56), (D("1.234"), 1.23),
                                               (D("-5.5"), -5.5)])
def test_num_deve_arredondar_para_duas_casas(entrada, esperado):
    assert C._num(entrada) == esperado


@pytest.mark.xfail(strict=True, reason="BUG-FRETE-01 (docs/qa/BUGS_frete_fiscal_web.md)")
@pytest.mark.parametrize("entrada, esperado", [(D("1.005"), 1.01), (D("0.125"), 0.13), (D("2.665"), 2.67)])
def test_num_deve_arredondar_meio_para_cima_como_o_resto_do_fiscal(entrada, esperado):
    # o resto do emissor usa ROUND_HALF_UP; _num usa o arredondamento padrão do Decimal (meio para o par)
    assert C._num(entrada) == esperado


def test_erro_ciot_guarda_codigo_motivo_e_detalhe():
    e = C.ErroCiot("205", "Placa invalida", "detalhe bruto")
    assert isinstance(e, ErroFiscal) and e.cstat == "205" and e.motivo == "Placa invalida" and e.detalhe == "detalhe bruto"
    assert "205" in str(e) and e.codigo == "ciot"


# --------------------------------------------------------------------------- ClienteAntt
def test_producao_bloqueada_sem_permissao_explicita():
    with pytest.raises(ErroConfiguracao, match="PRODUÇÃO"):
        C.ClienteAntt(httpx.Client(), 1)
    # com a permissão, constrói (não faz nenhuma chamada)
    assert C.ClienteAntt(httpx.Client(), 1, permitir_producao=True).rest.base == C.BASES[1]


def test_homologacao_nao_exige_permissao():
    assert C.ClienteAntt(httpx.Client(), 2).rest.base == C.BASES[2]


@pytest.mark.parametrize("codigo", ["110", "111"])
def test_codigos_de_sucesso_devolvem_o_corpo(codigo):
    r = _antt({"Codigo": codigo, "Mensagem": "ok", "X": 1}).consultar("123456789012")
    assert r["X"] == 1


def test_codigo_em_minusculas_tambem_vale():
    assert _antt({"codigo": "111", "mensagem": "ok"}).consultar("1")["codigo"] == "111"


def test_codigo_de_erro_vira_erro_ciot_com_mensagem_da_antt():
    cli = _antt({"Codigo": "205", "Mensagem": "Veiculo fora da frota"})
    with pytest.raises(C.ErroCiot) as e:
        cli.consultar("1")
    assert e.value.cstat == "205" and e.value.motivo == "Veiculo fora da frota"


def test_resposta_sem_codigo_nem_mensagem_usa_status_http_e_texto_padrao():
    cli = _antt({"qualquer": "coisa"})
    with pytest.raises(C.ErroCiot) as e:
        cli.consultar("1")
    assert e.value.cstat == 200 and e.value.motivo == "sem mensagem"


def test_resposta_nao_json_vira_erro_com_trecho_do_corpo():
    cli = _antt(lambda r: httpx.Response(200, text="<html>gateway</html>"))
    with pytest.raises(C.ErroCiot, match="não é JSON") as e:
        cli.consultar("1")
    assert "gateway" in e.value.detalhe


def test_consultar_transportador_completa_rntrc_com_9_digitos_e_limpa_documentos():
    reg = []
    _antt({"Codigo": "111"}, reg).consultar_transportador("12.345.678/0001-95", "98.765.432/0001-98", "1234567")
    servico, corpo = reg[0]
    assert servico == "ConsultarSituacaoTransportador"
    assert corpo == {"CpfCnpjInteressado": "12345678000195", "CpfCnpjTransportador": "98765432000198",
                     "RNTRCTransportador": "001234567"}


def test_consultar_frota_deixa_placas_em_maiusculas():
    reg = []
    _antt({"Codigo": "111"}, reg).consultar_frota("12345678000195", "12345678000195", "123456789", ["abc1d23", "xyz9k88"])
    assert reg[0][0] == "ConsultarFrotaTransportador" and reg[0][1]["Placas"] == ["ABC1D23", "XYZ9K88"]


def test_declarar_envia_o_corpo_como_veio():
    reg = []
    _antt({"Codigo": "110"}, reg).declarar({"IdOperacaoTransporte": "123456789012"})
    assert reg[0] == ("DeclaracaoOperacaoTransporte", {"IdOperacaoTransporte": "123456789012"})


def test_cancelar_corta_o_motivo_em_500_e_tira_espacos():
    reg = []
    _antt({"Codigo": "110"}, reg).cancelar("1234567890123456", "  " + "m" * 600 + "  ")
    assert reg[0][0] == "CancelamentoOperacaoTransporte" and len(reg[0][1]["MotivoCancelamento"]) == 500
    assert reg[0][1]["CodigoIdentificacaoOperacao"] == "1234567890123456"


def test_encerrar_envia_peso_total_com_duas_casas():
    reg = []
    _antt({"Codigo": "110"}, reg).encerrar("1234567890123456", D("820.555"))
    assert reg[0][1]["DadosCarga"] == {"PesoTotalCarga": 820.56}


def test_consultar_envia_ano_so_quando_informado():
    reg = []
    cli = _antt({"Codigo": "111"}, reg)
    cli.consultar("1234567890123456")
    cli.consultar("1234567890123456", 2026)
    assert "AnoDeclaracao" not in reg[0][1] and reg[1][1]["AnoDeclaracao"] == 2026


def test_erro_de_rede_da_antt_sobe_como_erro_de_transporte():
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroTransporte

    def cai(req):
        raise httpx.ConnectError("sem rota")

    cli = C.ClienteAntt(_sessao(cai), 2)
    cli.rest.politica = type("P", (), {"tentativas": 1, "espera": lambda self, n: 0})()
    with pytest.raises(ErroTransporte):
        cli.consultar("1")


# --------------------------------------------------------------------------- GeradorCiot
def _gerador(roteiro, registro=None):
    def h(req):
        caminho = req.url.path.rsplit("/", 1)[-1]
        if registro is not None:
            registro.append((caminho, req.headers, json.loads(req.content) if req.content else None))
        return roteiro(caminho, req)

    return _sessao(h)


def _ok_token(c, r):
    return httpx.Response(200, json={"token": "TK"}) if c == "token" else httpx.Response(200, json={"dados": {"ciot": "112233445566"}})


def test_gerador_exige_chave_de_api():
    for ruim in ("", "   ", None):
        with pytest.raises(ErroConfiguracao, match="chave de API"):
            C.GeradorCiot(httpx.Client(), ruim)


def test_gerador_base_perde_barra_final_e_chave_perde_espacos():
    g = C.GeradorCiot(httpx.Client(), "  K  ", base="https://x.test/api/")
    assert g.base == "https://x.test/api" and g.chave == "K"


def test_gerador_reaproveita_o_token_entre_duas_geracoes():
    reg = []
    g = C.GeradorCiot(_gerador(_ok_token, reg), "K")
    g.gerar("12345678000195")
    g.gerar("12345678909")
    assert [c for c, _h, _b in reg] == ["token", "gerar", "gerar"]
    assert reg[2][2] == {"cpfCnpj": "12345678909"}


@pytest.mark.parametrize("doc", ["123", "", "1234567890123", "123456789012345"])
def test_gerador_recusa_documento_com_tamanho_invalido_antes_de_chamar(doc):
    reg = []
    with pytest.raises(ValueError, match="CPF/CNPJ"):
        C.GeradorCiot(_gerador(_ok_token, reg), "K").gerar(doc)
    assert reg == []


def test_gerador_cpf_com_11_digitos_e_aceito():
    assert C.GeradorCiot(_gerador(_ok_token), "K").gerar("123.456.789-09") == "112233445566"


def test_gerador_token_recusado_vira_erro_com_status():
    g = C.GeradorCiot(_gerador(lambda c, r: httpx.Response(403, text="negado")), "K")
    with pytest.raises(C.ErroCiot, match="recusou a chave") as e:
        g.token()
    assert e.value.cstat == 403


@pytest.mark.parametrize("corpo", [{"semtoken": 1}, [1, 2], "texto"])
def test_gerador_resposta_do_token_sem_campo_token(corpo):
    g = C.GeradorCiot(_gerador(lambda c, r: httpx.Response(200, json=corpo)), "K")
    with pytest.raises(C.ErroCiot, match="sem token"):
        g.token()


def test_gerador_resposta_do_token_nao_json():
    g = C.GeradorCiot(_gerador(lambda c, r: httpx.Response(200, text="<x/>")), "K")
    with pytest.raises(C.ErroCiot, match="sem token"):
        g.token()


def test_gerador_erro_http_no_gerar_vira_erro_ciot():
    def rot(c, r):
        return httpx.Response(200, json={"token": "T"}) if c == "token" else httpx.Response(500, text="falha interna")

    with pytest.raises(C.ErroCiot, match="não devolveu o CIOT") as e:
        C.GeradorCiot(_gerador(rot), "K").gerar("12345678000195")
    assert e.value.cstat == 500


def test_gerador_aceita_resposta_em_texto_puro_com_aspas():
    def rot(c, r):
        return httpx.Response(200, json={"token": "T"}) if c == "token" else httpx.Response(200, text='"998877665544"')

    # corpo "998877665544" é JSON válido (string): dados não é dict -> usa o texto sem aspas
    assert C.GeradorCiot(_gerador(rot), "K").gerar("12345678000195") == "998877665544"


def test_gerador_resposta_nao_json_no_gerar_com_texto_de_12_digitos():
    def rot(c, r):
        return httpx.Response(200, json={"token": "T"}) if c == "token" else httpx.Response(200, text="998877665544")

    assert C.GeradorCiot(_gerador(rot), "K").gerar("12345678000195") == "998877665544"


@pytest.mark.parametrize("bloco", [{"dados": None}, {"dados": "x"}, {"dados": {}}, {"dados": {"ciot": "12345"}},
                                   {"dados": {"ciot": "1234567890123"}}])
def test_gerador_recusa_o_que_nao_e_identificador_de_12_numeros(bloco):
    def rot(c, r):
        return httpx.Response(200, json={"token": "T"}) if c == "token" else httpx.Response(200, json=bloco)

    with pytest.raises(C.ErroCiot, match="12 números"):
        C.GeradorCiot(_gerador(rot), "K").gerar("12345678000195")


def test_gerador_falha_de_rede_vira_erro_ciot_com_codigo_rede():
    def cai(req):
        raise httpx.ConnectError("sem rota")

    with pytest.raises(C.ErroCiot) as e:
        C.GeradorCiot(_sessao(cai), "K").token()
    assert e.value.cstat == "rede" and "sem rota" in e.value.motivo


# --------------------------------------------------------------------------- montar_declaracao / montar_pagamento
def _decl(**kw):
    args = dict(id_operacao="123456789012", contratado="12.345.678/0001-95", rntrc_contratado="1234567",
                contratante="55.666.777/0001-81", destinatario="98765432000198", valor_frete=D("1000.004"),
                agora=dt.datetime(2026, 11, 22, 9, 5, 7), inicio=dt.date(2026, 11, 22), fim=dt.date(2026, 11, 28),
                veiculos=[{"Placa": "ABC1D23"}], origem_ibge="1100205", destino_ibge="1200401", distancia_km=1500,
                natureza="0001", peso_kg=D("820.5"), tipo_carga=5, pagamento={"TipoPagamento": 6}, composicao=True)
    args.update(kw)
    return C.montar_declaracao(**args)


def test_declaracao_deve_formatar_datas_valores_e_documentos():
    c = _decl()
    assert c["IdOperacaoTransporte"] == "123456789012" and c["TipoOperacao"] == 1 and c["IndContingencia"] is False
    assert c["CpfCnpjContratado"] == "12345678000195" and c["RNTRCContratado"] == "001234567"
    assert c["ValorFrete"] == 1000.0 and c["DataDeclaracao"] == "2026-11-22T09:05:07"
    assert c["DataInicioViagem"] == "2026-11-22" and c["DataFimViagem"] == "2026-11-28"
    assert c["OrigemDestino"][0]["Origem"]["CodigoMunicipioOrigem"] == 1100205
    assert c["OrigemDestino"][0]["DistanciaPercorrida"] == 1500
    assert c["DadosCarga"] == {"CodigoNaturezaCarga": 1, "PesoCarga": 820.5, "CodigoTipoCarga": 5}
    assert c["InfIndicadoresOperacionais"] == {"IndAltoDesempenho": False, "IndRetornoVazio": False, "ComposicaoVeicular": True}
    assert "RNTRCContratante" not in c


def test_declaracao_com_rntrc_do_contratante_completa_9_digitos():
    assert _decl(rntrc_contratante="12345")["RNTRCContratante"] == "000012345"


@pytest.mark.parametrize("ident", ["", "12345", "1234567890123", "abc"])
def test_declaracao_recusa_identificador_que_nao_tem_12_numeros(ident):
    with pytest.raises(ValueError, match="12 números"):
        _decl(id_operacao=ident)


def test_declaracao_com_identificador_formatado_e_aceita():
    assert _decl(id_operacao="1234-5678-9012")["IdOperacaoTransporte"] == "123456789012"


def test_declaracao_valor_zero_e_distancia_zero_nao_quebram():
    c = _decl(valor_frete=D("0"), distancia_km=0, peso_kg=D("0"))
    assert c["ValorFrete"] == 0.0 and c["OrigemDestino"][0]["DistanciaPercorrida"] == 0 and c["DadosCarga"]["PesoCarga"] == 0.0


def test_pagamento_a_vista_so_leva_o_basico():
    p = C.montar_pagamento(creditado="12.345.678/0001-95", pix="chave@pix", a_prazo=False, parcelas=[])
    assert p == {"TipoPagamento": 6, "ChavePix": "chave@pix", "CpfCnpjCreditado": "12345678000195", "IndPagamento": 0}


def test_pagamento_a_prazo_leva_a_primeira_parcela():
    p = C.montar_pagamento(creditado="12345678000195", pix="x", a_prazo=True,
                           parcelas=[(2, dt.date(2026, 12, 20), D("500.555")), (3, dt.date(2027, 1, 20), D("1"))])
    assert p["IndPagamento"] == 1 and p["NumeroParcela"] == 2 and p["DataVencimento"] == "2026-12-20"
    assert p["ValorParcela"] == 500.56


def test_pagamento_a_prazo_sem_parcelas_deve_falhar():
    with pytest.raises(IndexError):
        C.montar_pagamento(creditado="1", pix="x", a_prazo=True, parcelas=[])
