"""CIOT pela API da ANTT (PEF): corpo da declaração conforme o contrato de serviço v1.2, mTLS simulado, regras de quem
pode usar a API direta e o ciclo declarar -> encerrar/cancelar. A ANTT é simulada com MockTransport."""

from __future__ import annotations

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import datetime as dt
import json
from decimal import Decimal as D

import httpx
import pytest

from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao
from mooduo.addons.mooduo_frete import ciot as C
from mooduo.addons.mooduo_frete import servico as FR

from mooduo.orm import Filter

from .test_fiscal_nfe import assinador  # noqa: F401
from .test_frete import preparar

AGORA = dt.datetime(2026, 11, 22, 9, 0)


def antt(comportamento):
    chamadas = []

    def h(req):
        servico = req.url.path.rsplit("/", 1)[-1]
        corpo = json.loads(req.content)
        chamadas.append((servico, corpo))
        return httpx.Response(200, json=comportamento(servico, corpo))

    return httpx.Client(transport=httpx.MockTransport(h)), chamadas


def ok(servico, corpo):
    if servico == "ConsultarFrotaTransportador":
        return {"Codigo": "111", "Mensagem": "Consulta realizada com sucesso!",
                "Frota": [{"PlacaVeiculo": p, "SituacaoVeiculoFrotaTransportador": True} for p in corpo["Placas"]]}
    if servico == "DeclaracaoOperacaoTransporte":
        return {"Codigo": "110", "Mensagem": "Dados inseridos com sucesso!", "Protocolo": "P123",
                "CodigoVerificador": "4321", "IdOperacaoTransporte": corpo["IdOperacaoTransporte"],
                "AvisoTransportador": "Aviso da ANTT"}
    return {"Codigo": "110", "Mensagem": "ok", "Protocolo": "P9"}


def viagem_ciot(env):
    contratante = env["core.parceiro"].create({"nome": "Contratante SA", "cpf_cnpj": "55666777000181",
                                               "tipo_pessoa": "juridica", "estado": "RO"})
    v, tracao = preparar(env, tp_emit="1", tp_transp="1", rntrc="12345678", ciot="123456789012",
                         contratante_id=contratante.id, valor_frete=D("1000"), pix="69999999999",
                         ciot_destinatario="98765432000198", ciot_natureza="0001", ciot_distancia=1500,
                         ciot_fim_viagem=dt.date(2026, 11, 28), inicio_viagem=dt.datetime(2026, 11, 22, 10))
    tracao.write({"n_eixos": 3})
    env["frete.veiculo"].browse([v.reboque_id]).write({"n_eixos": 2})
    return v


def ctx(monkeypatch, assinador, sessao, ambiente=2):
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, sessao, ambiente, None))


def test_declaracao_monta_o_corpo_do_contrato_da_antt(make_env, monkeypatch, assinador):
    sessao, chamadas = antt(ok)
    ctx(monkeypatch, assinador, sessao)
    with make_env("A") as env:
        v = viagem_ciot(env)
        r = FR.declarar_ciot(env, v.id, agora=AGORA)
        assert r["CodigoVerificador"] == "4321"
        servicos = [c[0] for c in chamadas]
        assert servicos == ["ConsultarFrotaTransportador", "DeclaracaoOperacaoTransporte"]
        corpo = chamadas[1][1]
        assert corpo["IdOperacaoTransporte"] == "123456789012" and corpo["TipoOperacao"] == 1
        assert corpo["CpfCnpjContratado"] == "12345678000195" and corpo["RNTRCContratado"] == "012345678"
        assert corpo["CpfCnpjContratante"] == "55666777000181" and corpo["CpfCnpjDestinatario"] == "98765432000198"
        assert corpo["ValorFrete"] == 1000.0 and corpo["DataDeclaracao"] == "2026-11-22T09:00:00"
        assert corpo["DataInicioViagem"] == "2026-11-22" and corpo["DataFimViagem"] == "2026-11-28"
        assert corpo["IndContingencia"] is False and corpo["InfIndicadoresOperacionais"]["ComposicaoVeicular"] is True
        assert [x["Placa"] for x in corpo["Veiculos"]] == ["ABC1D23", "XYZ9K88"]
        assert corpo["OrigemDestino"][0]["Origem"]["CodigoMunicipioOrigem"] == 1100205
        assert corpo["OrigemDestino"][0]["Destino"]["CodigoMunicipioDestino"] == 1200401
        assert corpo["OrigemDestino"][0]["DistanciaPercorrida"] == 1500
        assert corpo["DadosCarga"]["PesoCarga"] == 820.5 and corpo["DadosCarga"]["CodigoTipoCarga"] == 5
        assert corpo["InfPagamento"][0]["TipoPagamento"] == 6 and corpo["InfPagamento"][0]["ChavePix"] == "69999999999"
        v = env["frete.viagem"].browse([v.id])
        assert v.ciot_estado == "declarado" and v.ciot_verificador == "4321" and v.ciot_aviso == "Aviso da ANTT"
        with pytest.raises(FR.FreteErro, match="já foi declarado"):
            FR.declarar_ciot(env, v.id, agora=AGORA)


def test_encerra_e_cancela_com_o_codigo_de_16_posicoes(make_env, monkeypatch, assinador):
    sessao, chamadas = antt(ok)
    ctx(monkeypatch, assinador, sessao)
    with make_env("A") as env:
        v = viagem_ciot(env)
        FR.declarar_ciot(env, v.id, agora=AGORA)
        FR.encerrar_ciot(env, v.id)
        nome, corpo = chamadas[-1]
        assert nome == "EncerramentoOperacaoTransporte" and corpo["CodigoIdentificacaoOperacao"] == "1234567890124321"
        assert corpo["DadosCarga"]["PesoTotalCarga"] == 820.5
        assert env["frete.viagem"].browse([v.id]).ciot_estado == "encerrado"
        v2 = viagem_ciot_cancelavel(env)
        FR.cancelar_ciot(env, v2.id, "Operacao cancelada pelo contratante")
        assert chamadas[-1][0] == "CancelamentoOperacaoTransporte"
        assert env["frete.viagem"].browse([v2.id]).ciot_estado == "cancelado"


def viagem_ciot_cancelavel(env):
    v = env["frete.viagem"].create({"tp_emit": "1", "tp_transp": "1", "ciot": "999999999999", "ciot_estado": "declarado",
                                    "ciot_verificador": "1111", "peso_carga": D("10")})
    return v


def test_rejeicao_da_antt_sobe_com_codigo_e_mensagem(make_env, monkeypatch, assinador):
    def rej(servico, corpo):
        if servico == "ConsultarFrotaTransportador":
            return ok(servico, corpo)
        return {"Codigo": "B80", "Mensagem": "Rejeição: O valor do frete informado é menor do que o valor mínimo"}

    sessao, _ = antt(rej)
    ctx(monkeypatch, assinador, sessao)
    with make_env("A") as env:
        v = viagem_ciot(env)
        with pytest.raises(C.ErroCiot) as e:
            FR.declarar_ciot(env, v.id, agora=AGORA)
        assert e.value.cstat == "B80" and "valor mínimo" in e.value.motivo
        assert env["frete.viagem"].browse([v.id]).ciot_estado in (None, "")


def test_veiculo_fora_da_frota_barra_a_api_direta(make_env, monkeypatch, assinador):
    def fora(servico, corpo):
        r = ok(servico, corpo)
        if servico == "ConsultarFrotaTransportador":
            r["Frota"][0]["SituacaoVeiculoFrotaTransportador"] = False
        return r

    sessao, chamadas = antt(fora)
    ctx(monkeypatch, assinador, sessao)
    with make_env("A") as env:
        v = viagem_ciot(env)
        with pytest.raises(FR.FreteErro, match="não pertence à frota"):
            FR.declarar_ciot(env, v.id, agora=AGORA)
        assert [c[0] for c in chamadas] == ["ConsultarFrotaTransportador"]


def test_contratado_terceiro_vai_pela_instituicao_de_pagamento(make_env, monkeypatch, assinador):
    sessao, chamadas = antt(ok)
    ctx(monkeypatch, assinador, sessao)
    with make_env("A") as env:
        v = viagem_ciot(env)
        autonomo = env["core.parceiro"].create({"nome": "Autonomo", "cpf_cnpj": "39053344705", "tipo_pessoa": "fisica"})
        env["frete.viagem"].browse([v.id]).write({"contratado_id": autonomo.id})
        with pytest.raises(FR.FreteErro, match="instituição de pagamento"):
            FR.declarar_ciot(env, v.id, agora=AGORA)
        assert chamadas == []


@pytest.mark.parametrize("campo, valor, trecho", [("ciot", "123", "12 números"), ("ciot_distancia", 0, "distância"),
                                                  ("ciot_destinatario", "", "destinatário"), ("pix", "", "PIX"),
                                                  ("ciot_fim_viagem", None, "fim da viagem")])
def test_o_que_falta_e_dito_antes_de_chamar_a_antt(make_env, monkeypatch, assinador, campo, valor, trecho):
    sessao, chamadas = antt(ok)
    ctx(monkeypatch, assinador, sessao)
    with make_env("A") as env:
        v = viagem_ciot(env)
        env["frete.viagem"].browse([v.id]).write({campo: valor})
        with pytest.raises(FR.FreteErro, match=trecho):
            FR.declarar_ciot(env, v.id, agora=AGORA)
        assert chamadas == []


def test_producao_exige_permissao_e_os_hosts_sao_os_do_contrato():
    assert C.BASES[1] == "https://appservices.antt.gov.br/pefServices/api"
    assert C.BASES[2] == "https://appservices-hml.antt.gov.br/pefServices/api"
    with pytest.raises(ErroConfiguracao, match="PRODUÇÃO"):
        C.ClienteAntt(httpx.Client(), 1)


def test_resposta_que_nao_e_json_vira_erro_claro():
    cliente = C.ClienteAntt(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html/>"))), 2)
    with pytest.raises(C.ErroCiot, match="não é JSON"):
        cliente.consultar("123456789012")


# --------------------------------------------------------------------------- gerador do identificador (ANTT)
def gerador(comportamento):
    chamadas = []

    def h(req):
        corpo = json.loads(req.content) if req.content else None
        chamadas.append((req.url.path.rsplit("/", 1)[-1], dict(req.headers), corpo))
        return comportamento(req.url.path.rsplit("/", 1)[-1], req.headers, corpo)

    return httpx.Client(transport=httpx.MockTransport(h)), chamadas


def gerador_ok(caminho, cab, corpo):
    if caminho == "token":
        return httpx.Response(200, json={"token": "TOKEN123"})
    return httpx.Response(200, json={"dados": {"ciot": "112233445566"}})


def test_gerador_segue_o_fluxo_token_e_gerar_da_dll_da_antt():
    sessao, chamadas = gerador(gerador_ok)
    cod = C.GeradorCiot(sessao, "CHAVE-TESTE").gerar("12.345.678/0001-95")
    assert cod == "112233445566"
    (n1, cab1, c1), (n2, cab2, c2) = chamadas
    assert n1 == "token" and cab1["chave"] == "CHAVE-TESTE" and c1 == {}
    assert n2 == "gerar" and cab2["authorization"] == "Bearer TOKEN123" and c2 == {"cpfCnpj": "12345678000195"}


def test_gerador_aceita_resposta_em_maiusculas_e_recusa_o_que_nao_e_ciot():
    sessao, _ = gerador(lambda c, h, b: httpx.Response(200, json={"token": "T"}) if c == "token"
                        else httpx.Response(200, json={"Dados": {"CIOT": "998877665544"}}))
    assert C.GeradorCiot(sessao, "K").gerar("12345678000195") == "998877665544"
    ruim, _ = gerador(lambda c, h, b: httpx.Response(200, json={"token": "T"}) if c == "token"
                      else httpx.Response(200, json={"dados": {"ciot": "123"}}))
    with pytest.raises(C.ErroCiot, match="12 números"):
        C.GeradorCiot(ruim, "K").gerar("12345678000195")
    negado, _ = gerador(lambda c, h, b: httpx.Response(401, text="Forbidden"))
    with pytest.raises(C.ErroCiot, match="recusou a chave"):
        C.GeradorCiot(negado, "K").gerar("12345678000195")
    with pytest.raises(ErroConfiguracao, match="chave de API"):
        C.GeradorCiot(httpx.Client(), "  ")


def test_gerar_pela_viagem_guarda_o_ciot_e_quem_gerou(make_env, monkeypatch):
    from mooduo.addons.mooduo_settings import models as SM

    monkeypatch.setattr(SM, "get_values", lambda env, chaves: {"frete.ciot_chave_gerador": "CHAVE-TESTE"})
    sessao, chamadas = gerador(gerador_ok)
    with make_env("A") as env:
        v, _ = preparar(env, tp_emit="1", tp_transp="1", rntrc="12345678")
        assert FR.gerar_ciot_id(env, v.id, sessao=sessao) == "112233445566"
        v = env["frete.viagem"].browse([v.id])
        assert v.ciot == "112233445566" and v.ciot_responsavel == "12345678000195"
        with pytest.raises(FR.FreteErro, match="já tem um CIOT"):
            FR.gerar_ciot_id(env, v.id, sessao=sessao)
        proprio, _ = preparar_outra(env)
        with pytest.raises(FR.FreteErro, match="não exige"):
            FR.gerar_ciot_id(env, proprio.id, sessao=sessao)


def preparar_outra(env):
    return env["frete.viagem"].create({"tp_emit": "2"}), None


# --------------------------------------------------------------------------- preenchimento ao selecionar
def test_veiculo_de_terceiro_preenche_dono_e_rntrc_e_so_isso(make_env):
    with make_env("A") as env:
        dono = env["core.parceiro"].create({"nome": "Dono Terceiro", "cpf_cnpj": "98765432000198", "tipo_pessoa": "juridica",
                                            "estado": "RO"})
        ve = env["frete.veiculo"].create({"placa": "DEF4G56", "tipo": "tracao", "tara": 7000, "proprio": False,
                                          "prop_parceiro_id": dono.id, "prop_rntrc": "87654321"})
        s = FR.sugestoes(env, "frete.viagem", "veiculo_id", ve.id, {})
        assert s["contratado_id"]["valor"] == str(dono.id) and "Dono Terceiro" in s["contratado_id"]["label"]
        assert s["rntrc"]["valor"] == "87654321"
        proprio = env["frete.veiculo"].create({"placa": "GHI7J89", "tipo": "tracao", "tara": 7000})
        assert FR.sugestoes(env, "frete.viagem", "veiculo_id", proprio.id, {}) == {}


def test_cidade_de_carga_preenche_a_uf_e_tipo_prestador_sugere_etc(make_env):
    with make_env("A") as env:
        pvh = env["clientes.cidade"].search(Filter.eq("codigo_ibge", "1100205"), limit=1)
        assert FR.sugestoes(env, "frete.viagem", "cidade_carga_id", pvh.id, {})["uf_ini"]["valor"] == "RO"
        assert FR.sugestoes(env, "frete.viagem", "tp_emit", "1", {})["tp_transp"]["valor"] == "1"
        assert FR.sugestoes(env, "frete.viagem", "tp_emit", "2", {}) == {}


def test_cfop_do_frete_sai_da_ufs_do_remetente_e_do_destinatario(make_env):
    with make_env("A") as env:
        a = env["core.parceiro"].create({"nome": "Rem RO", "cpf_cnpj": "11222333000181", "tipo_pessoa": "juridica", "estado": "RO"})
        b = env["core.parceiro"].create({"nome": "Dest RO", "cpf_cnpj": "55666777000181", "tipo_pessoa": "juridica", "estado": "RO"})
        c = env["core.parceiro"].create({"nome": "Dest AC", "cpf_cnpj": "98765432000198", "tipo_pessoa": "juridica", "estado": "AC"})
        assert FR.sugestoes(env, "frete.conhecimento", "destinatario_id", b.id, {"remetente_id": str(a.id)})["cfop_id"]["label"].startswith("5.353")
        assert FR.sugestoes(env, "frete.conhecimento", "destinatario_id", c.id, {"remetente_id": str(a.id)})["cfop_id"]["label"].startswith("6.353")
        assert FR.sugestoes(env, "frete.conhecimento", "destinatario_id", c.id, {}) == {}


def test_rota_de_preenchimento_e_o_script_carregado():
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        r = c.post("/frete/api/preencher", json={"modelo": "frete.viagem", "campo": "tp_emit", "valor": "1", "atuais": {}})
        assert r.status_code == 200 and r.json()["preencher"]["tp_transp"]["valor"] == "1"
        assert c.post("/frete/api/preencher", json={"modelo": "outro.modelo", "campo": "x", "valor": "1"}).json() == {"preencher": {}}
        assert "/static/frete.js" in c.get("/frete/viagens/novo").text
        assert c.get("/static/frete.js").status_code == 200
