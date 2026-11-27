"""QA — regras do frete (mooduo_frete/servico.py): ganchos de gravação, montagem do MDF-e/CT-e, CIOT e sugestões.

Banco real em transação desfeita (``make_env("A")``); SEFAZ/ANTT sempre simuladas (nenhuma rede). Reaproveita o preparo
de dados de ``tests/test_frete.py``. Casos listados em docs/qa/frete.md.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from decimal import Decimal as D

import httpx
import pytest

from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroFiscal
from mooduo.addons.mooduo_frete import ciot as CI
from mooduo.addons.mooduo_frete import servico as FR
from mooduo.orm import Filter

from .test_frete import CH_CTE, CH_NFE, CH_NFE2, preparar

AGORA = dt.datetime(2026, 11, 22, 9, 0)


def _antt(roteiro, registro=None):
    def h(req):
        servico = req.url.path.rsplit("/", 1)[-1]
        corpo = json.loads(req.content)
        if registro is not None:
            registro.append((servico, corpo))
        return httpx.Response(200, json=roteiro(servico, corpo))

    return httpx.Client(transport=httpx.MockTransport(h))


def _ok(servico, corpo):
    if servico == "ConsultarFrotaTransportador":
        return {"Codigo": "111", "Mensagem": "ok", "Frota": [{"PlacaVeiculo": p, "SituacaoVeiculoFrotaTransportador": True}
                                                              for p in corpo["Placas"]]}
    if servico == "DeclaracaoOperacaoTransporte":
        return {"Codigo": "110", "Mensagem": "Dados inseridos com sucesso!", "Protocolo": "P1", "CodigoVerificador": "4321",
                "AvisoTransportador": "aviso"}
    return {"Codigo": "110", "Mensagem": "ok"}


def _ctx(monkeypatch, sessao, ambiente=2):
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(None, sessao, ambiente, None))


# =========================================================================== ganchos de gravação
def test_carga_propria_zera_o_tipo_de_transportador_informado(make_env):
    with make_env("A") as env:
        v = env["frete.viagem"].create({"tp_emit": "2", "tp_transp": "1"})
        assert not v.tp_transp


def test_prestador_mantem_o_tipo_de_transportador(make_env):
    with make_env("A") as env:
        v = env["frete.viagem"].create({"tp_emit": "1", "tp_transp": "2"})
        assert v.tp_transp == "2"


def test_numeros_de_viagem_sao_unicos_e_crescentes(make_env):
    with make_env("A") as env:
        nomes = [env["frete.viagem"].create({}).nome for _ in range(3)]
        assert len(set(nomes)) == 3 and nomes == sorted(nomes)


def test_viagem_emitida_so_aceita_gravar_campos_liberados(make_env):
    with make_env("A") as env:
        v, _ = preparar(env)
        v.write({"estado": "emitida", "mdfe_chave": CH_NFE})                      # campos liberados
        v = env["frete.viagem"].browse([v.id])
        v.write({"ciot_estado": "declarado"})                                        # CIOT também é liberado
        with pytest.raises(FR.FreteErro, match="não pode mais ser alterada"):
            v.write({"produto": "Outro"})


def test_ficha_emitida_so_aceita_gravar_campos_do_cte(make_env):
    with make_env("A") as env:
        f = env["frete.conhecimento"].create({})
        assert f.nome and f.estado == "rascunho"
        f.write({"estado": "emitido", "cte_chave": CH_CTE})
        f = env["frete.conhecimento"].browse([f.id])
        with pytest.raises(FR.FreteErro, match="CT-e já foi emitido"):
            f.write({"cfop_id": None})                       # o CFOP agora é relação (entrada.cfop)


# =========================================================================== documento transportado
def test_dados_do_documento_vazio_devolve_dicionario_vazio():
    assert FR.dados_do_documento("", "nfe") == {} and FR.dados_do_documento(None, "cte") == {}


def test_dados_do_documento_nfe_soma_pesos_e_le_destino():
    xml = ('<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe><dest><enderDest><cMun>1200401</cMun>'
           '<xMun>Rio Branco</xMun></enderDest></dest><total><ICMSTot><vNF>10.50</vNF></ICMSTot></total>'
           '<transp><vol><pesoB>1.5</pesoB></vol><vol><pesoB>2.25</pesoB></vol></transp></infNFe></NFe></nfeProc>')
    d = FR.dados_do_documento(xml, "nfe")
    assert d["valor"] == "10.50" and d["peso"] == D("3.75") and d["cod_municipio"] == "1200401" and d["municipio"] == "Rio Branco"


def test_dados_do_documento_nfe_sem_volumes_nao_inventa_peso():
    xml = '<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe><total><ICMSTot><vNF>1</vNF></ICMSTot></total></infNFe></NFe></nfeProc>'
    d = FR.dados_do_documento(xml.encode(), "nfe")
    assert d["peso"] is None and d["cod_municipio"] is None


def test_dados_do_documento_cte_le_valor_da_carga_e_destino():
    xml = ('<cteProc xmlns="http://www.portalfiscal.inf.br/cte"><CTe><infCte><dest><enderDest><cMun>1200401</cMun><xMun>RB</xMun>'
           '</enderDest></dest><infCTeNorm><infCarga><vCarga>77.00</vCarga></infCarga></infCTeNorm></infCte></CTe></cteProc>')
    d = FR.dados_do_documento(xml, "cte")
    assert d["valor"] == "77.00" and d["cod_municipio"] == "1200401" and "peso" not in d


def test_chave_do_documento_e_limpa_e_o_tipo_vem_do_modelo(make_env):
    with make_env("A") as env:
        v, _ = preparar(env, com_docs=False)
        nfe = env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": " ".join([CH_NFE[:20], CH_NFE[20:]]),
                                              "cod_municipio": "1200-401"})
        assert nfe.chave == CH_NFE and nfe.tipo == "nfe" and nfe.cod_municipio == "1200401"
        assert env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": CH_CTE}).tipo == "cte"


def test_documento_com_emitido_inexistente_nao_quebra_e_mantem_a_chave_digitada(make_env):
    with make_env("A") as env:
        v, _ = preparar(env, com_docs=False)
        doc = env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": CH_NFE2, "tipo": "nfe"})
        assert doc.chave == CH_NFE2


def test_documento_do_fiscal_nao_sobrescreve_o_que_foi_digitado(make_env):
    xml = ('<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe><dest><enderDest><cMun>1200401</cMun>'
           '<xMun>Rio Branco</xMun></enderDest></dest><total><ICMSTot><vNF>321.50</vNF></ICMSTot></total></infNFe></NFe></nfeProc>')
    with make_env("A") as env:
        v, _ = preparar(env, com_docs=False)
        e = env["fiscal.emitido"].create({"documento": "nfe", "chave": CH_NFE, "ambiente": 2, "situacao": "autorizada",
                                          "xml_autorizado": xml})
        doc = env["frete.viagem_doc"].create({"viagem_id": v.id, "emitido_id": e.id, "valor": D("1.00")})
        assert doc.valor == D("1.00") and doc.cod_municipio == "1200401"


# =========================================================================== montar_mdfe
def test_viagem_inexistente_vira_mensagem_clara(make_env):
    with make_env("A") as env:
        with pytest.raises(FR.FreteErro, match="não encontrada"):
            FR.montar_mdfe(env, uuid.uuid4())


@pytest.mark.parametrize("campo, trecho", [("uf_fim", "UF de fim"), ("veiculo_id", "veículo de tração"),
                                           ("condutor_id", "o condutor"), ("cidade_carga_id", "município de carregamento")])
def test_campo_obrigatorio_da_viagem_vira_mensagem(make_env, campo, trecho):
    with make_env("A") as env:
        v, _ = preparar(env)
        v.write({campo: None})
        with pytest.raises(FR.FreteErro, match=trecho):
            FR.montar_mdfe(env, v.id)


def test_documento_sem_municipio_de_descarga_e_barrado(make_env):
    with make_env("A") as env:
        v, _ = preparar(env, com_docs=False, valor_carga=D("10"))
        env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": CH_NFE})
        with pytest.raises(FR.FreteErro, match="município de descarga"):
            FR.montar_mdfe(env, v.id)


def test_carga_sem_valor_e_sem_peso_nos_documentos_e_barrada(make_env):
    with make_env("A") as env:
        v, _ = preparar(env, com_docs=False, peso_carga=D("5"))
        env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": CH_NFE, "cod_municipio": "1200401"})
        with pytest.raises(FR.FreteErro, match="valor e o peso"):
            FR.montar_mdfe(env, v.id)


def test_empresa_sem_endereco_completo_e_barrada(make_env):
    with make_env("A") as env:
        v, _ = preparar(env)
        env.conn.execute("UPDATE core_company SET bairro=NULL WHERE id=%s", (env.company_id,))
        env.invalidate_all() if hasattr(env, "invalidate_all") else None
        with pytest.raises(FR.FreteErro, match="cadastro da empresa está incompleto"):
            FR.montar_mdfe(env, v.id)


def test_documentos_em_municipios_diferentes_viram_descargas_separadas_e_somam_totais(make_env):
    with make_env("A") as env:
        v, _ = preparar(env, com_docs=False)
        env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": CH_NFE, "cod_municipio": "1200401", "municipio": "Rio Branco",
                                        "valor": D("100.10"), "peso": D("10.5")})
        env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": CH_NFE2, "cod_municipio": "1100205", "municipio": "Porto Velho",
                                        "valor": D("200.20"), "peso": D("20")})
        v.write({"peso_carga": None})
        m = FR.montar_mdfe(env, v.id)
        assert {g.local.cod_municipio for g in m.descargas} == {"1200401", "1100205"}
        assert m.valor_carga == D("300.30") and m.peso_carga == D("30.5")


def test_unidade_toneladas_e_dois_condutores_e_seguro_so_com_apolice(make_env):
    with make_env("A") as env:
        c2 = env["frete.condutor"].create({"nome": "Maria", "cpf": "98765432100"})
        v, _ = preparar(env, unidade="02", condutor2_id=c2.id, apolice="AP-9", produto="Soja", ncm="12019000", tp_carga="01")
        m = FR.montar_mdfe(env, v.id)
        assert m.unidade == "02" and [c.nome for c in m.condutores] == ["João da Silva", "Maria"]
        assert m.seguros[0].apolice == "AP-9" and m.seguros[0].averbacoes == []
        assert m.produto == {"tp_carga": "01", "descricao": "Soja", "ncm": "12019000"}


def test_prestador_dispensado_de_ciot_passa_sem_o_codigo(make_env):
    with make_env("A") as env:
        v, _ = preparar(env, tp_emit="1", tp_transp="1", rntrc="12345678", ciot_dispensado=True)
        m = FR.montar_mdfe(env, v.id)
        assert m.ciots == [] and m.tp_emit == 1


def test_ciot_usa_o_responsavel_informado_ou_o_cnpj_da_empresa(make_env):
    with make_env("A") as env:
        v, _ = preparar(env, tp_emit="1", tp_transp="1", rntrc="12345678", ciot="123456789012")
        assert FR.montar_mdfe(env, v.id).ciots[0].responsavel == "12345678000195"
        v.write({"ciot_responsavel": "98.765.432/0001-10"})
        assert FR.montar_mdfe(env, v.id).ciots[0].responsavel == "98765432000110"


def test_pagamento_a_prazo_sem_vencimento_e_sem_pix_sao_barrados(make_env):
    with make_env("A") as env:
        dono = env["core.parceiro"].create({"nome": "Autônomo", "cpf_cnpj": "98765432000110", "tipo_pessoa": "juridica",
                                            "estado": "RO"})
        v, _ = preparar(env, tp_emit="1", tp_transp="1", rntrc="12345678", ciot="123456789012", valor_frete=D("500"),
                        contratado_id=dono.id)
        with pytest.raises(FR.FreteErro, match="PIX"):
            FR.montar_mdfe(env, v.id)
        v.write({"pix": "chave", "a_prazo": True})
        with pytest.raises(FR.FreteErro, match="vencimento"):
            FR.montar_mdfe(env, v.id)
        v.write({"vencimento": dt.date(2026, 12, 20), "adiantamento": D("100")})
        m = FR.montar_mdfe(env, v.id)
        assert m.pagamentos[0].adiantamento == D("100") and m.pagamentos[0].parcelas[0].valor == D("400")


def test_numero_do_mdfe_e_reaproveitado_em_nova_montagem_sem_emitir(make_env):
    with make_env("A") as env:
        v, _ = preparar(env)
        a = FR.montar_mdfe(env, v.id)
        b = FR.montar_mdfe(env, v.id)
        assert (a.numero, a.serie) == (b.numero, b.serie) and a.codigo_numerico == b.codigo_numerico


# =========================================================================== eventos sem MDF-e autorizado
@pytest.mark.parametrize("acao", ["encerrar", "cancelar", "condutor"])
def test_evento_so_vale_para_viagem_com_mdfe_autorizado(make_env, acao):
    with make_env("A") as env:
        v, _ = preparar(env)
        with pytest.raises(FR.FreteErro, match="MDF-e autorizado"):
            {"encerrar": lambda: FR.encerrar_viagem(env, v.id),
             "cancelar": lambda: FR.cancelar_viagem(env, v.id, "Justificativa longa o bastante"),
             "condutor": lambda: FR.incluir_condutor(env, v.id, uuid.uuid4())}[acao]()


def test_encerrar_sem_municipio_conhecido_pede_o_codigo_ibge(make_env, monkeypatch):
    _ctx(monkeypatch, httpx.Client())
    with make_env("A") as env:
        v, _ = preparar(env, com_docs=False)
        env.conn.execute("UPDATE frete_viagem SET estado='emitida', mdfe_chave=%s, mdfe_protocolo='1' WHERE id=%s", (CH_NFE, v.id))
        with pytest.raises(FR.FreteErro, match="município"):
            FR.encerrar_viagem(env, v.id)


def test_incluir_condutor_inexistente_e_barrado(make_env, monkeypatch):
    _ctx(monkeypatch, httpx.Client())
    with make_env("A") as env:
        v, _ = preparar(env)
        env.conn.execute("UPDATE frete_viagem SET estado='emitida', mdfe_chave=%s, mdfe_protocolo='1' WHERE id=%s", (CH_NFE, v.id))
        with pytest.raises(FR.FreteErro, match="Condutor não encontrado"):
            FR.incluir_condutor(env, v.id, uuid.uuid4())


# =========================================================================== ficha de frete / CT-e
def test_ficha_so_nasce_de_fatura_de_cliente_existente(make_env):
    with make_env("A") as env:
        with pytest.raises(FR.FreteErro, match="fatura de cliente"):
            FR.ficha_da_fatura(env, uuid.uuid4())


def test_ficha_do_carrinho_inexistente_e_barrada(make_env):
    with make_env("A") as env:
        with pytest.raises(FR.FreteErro, match="carrinho de uma venda"):
            FR.ficha_do_carrinho(env, uuid.uuid4())


def test_montar_cte_ficha_inexistente_e_ja_emitida(make_env):
    with make_env("A") as env:
        with pytest.raises(FR.FreteErro, match="não encontrada"):
            FR.montar_cte(env, uuid.uuid4())
        f = env["frete.conhecimento"].create({})
        f.write({"estado": "emitido", "cte_chave": CH_CTE})
        with pytest.raises(FR.FreteErro, match="já foi emitido"):
            FR.montar_cte(env, f.id)


def test_montar_cte_sem_remetente_pede_o_remetente(make_env):
    with make_env("A") as env:
        f = env["frete.conhecimento"].create({})
        with pytest.raises(FR.FreteErro, match="remetente"):
            FR.montar_cte(env, f.id)


def test_cancelar_cte_so_vale_para_ficha_emitida(make_env):
    with make_env("A") as env:
        f = env["frete.conhecimento"].create({})
        with pytest.raises(FR.FreteErro, match="CT-e autorizado"):
            FR.cancelar_conhecimento(env, f.id, "Justificativa longa o bastante")
        with pytest.raises(FR.FreteErro, match="CT-e autorizado"):
            FR.cancelar_conhecimento(env, uuid.uuid4(), "Justificativa longa o bastante")


# =========================================================================== CIOT
def _viagem_ciot(env, **extra):
    contratante = env["core.parceiro"].create({"nome": "Contratante SA", "cpf_cnpj": "55666777000199",
                                               "tipo_pessoa": "juridica", "estado": "RO"})
    base = dict(tp_emit="1", tp_transp="1", rntrc="12345678", ciot="123456789012", contratante_id=contratante.id,
                valor_frete=D("1000"), pix="69999999999", ciot_destinatario="98765432000110", ciot_natureza="0001",
                ciot_distancia=1500, ciot_fim_viagem=dt.date(2026, 11, 28), inicio_viagem=dt.datetime(2026, 11, 22, 10))
    base.update(extra)
    v, tracao = preparar(env, **base)
    tracao.write({"n_eixos": 3})
    env["frete.veiculo"].browse([v.reboque_id]).write({"n_eixos": 2})
    return v


def test_declarar_ciot_viagem_inexistente_e_ja_emitida_e_ja_declarada(make_env, monkeypatch):
    _ctx(monkeypatch, _antt(_ok))
    with make_env("A") as env:
        with pytest.raises(FR.FreteErro, match="não encontrada"):
            FR.declarar_ciot(env, uuid.uuid4())
        v = _viagem_ciot(env)
        v.write({"ciot_estado": "declarado"})
        with pytest.raises(FR.FreteErro, match="já foi declarado"):
            FR.declarar_ciot(env, v.id)
        env.conn.execute("UPDATE frete_viagem SET estado='emitida', ciot_estado=NULL WHERE id=%s", (v.id,))
        with pytest.raises(FR.FreteErro, match="antes de emitir o MDF-e"):
            FR.declarar_ciot(env, v.id)


def test_declarar_ciot_sem_identificador_de_12_numeros(make_env, monkeypatch):
    _ctx(monkeypatch, _antt(_ok))
    with make_env("A") as env:
        v = _viagem_ciot(env, ciot="123")
        with pytest.raises(FR.FreteErro, match="12 números"):
            FR.declarar_ciot(env, v.id)


def test_declarar_ciot_lista_tudo_o_que_falta(make_env, monkeypatch):
    _ctx(monkeypatch, _antt(_ok))
    with make_env("A") as env:
        v, _ = preparar(env, tp_emit="1", tp_transp="1", ciot="123456789012")
        with pytest.raises(FR.FreteErro) as e:
            FR.declarar_ciot(env, v.id)
        for trecho in ("RNTRC", "contratante", "destinatário da carga", "valor do frete", "PIX", "distância", "natureza",
                       "fim da viagem", "início da viagem"):
            assert trecho in str(e.value)


def test_declarar_ciot_exige_documento_com_municipio_de_destino(make_env, monkeypatch):
    _ctx(monkeypatch, _antt(_ok))
    with make_env("A") as env:
        v = _viagem_ciot(env, com_docs=False)
        with pytest.raises(FR.FreteErro, match="município de descarga"):
            FR.declarar_ciot(env, v.id)


def test_declarar_ciot_exige_numero_de_eixos_do_veiculo(make_env, monkeypatch):
    _ctx(monkeypatch, _antt(_ok))
    with make_env("A") as env:
        v = _viagem_ciot(env)
        env["frete.veiculo"].browse([v.veiculo_id]).write({"n_eixos": 0})
        with pytest.raises(FR.FreteErro, match="número de eixos"):
            FR.declarar_ciot(env, v.id)


def test_declarar_ciot_barra_veiculo_fora_da_frota(make_env, monkeypatch):
    def roteiro(servico, corpo):
        if servico == "ConsultarFrotaTransportador":
            return {"Codigo": "111", "Mensagem": "ok", "Frota": [{"PlacaVeiculo": "ABC1D23", "SituacaoVeiculoFrotaTransportador": False}]}
        return _ok(servico, corpo)

    reg = []
    _ctx(monkeypatch, _antt(roteiro, reg))
    with make_env("A") as env:
        v = _viagem_ciot(env)
        with pytest.raises(FR.FreteErro, match="frota"):
            FR.declarar_ciot(env, v.id, agora=AGORA)
        assert [s for s, _c in reg] == ["ConsultarFrotaTransportador"]            # nunca chegou a declarar


def test_declarar_ciot_peso_zero_e_toneladas(make_env, monkeypatch):
    reg = []
    _ctx(monkeypatch, _antt(_ok, reg))
    with make_env("A") as env:
        v = _viagem_ciot(env, peso_carga=D("2"), unidade="02")
        FR.declarar_ciot(env, v.id, agora=AGORA)
        corpo = [c for s, c in reg if s == "DeclaracaoOperacaoTransporte"][0]
        assert corpo["DadosCarga"]["PesoCarga"] == 2000.0 and len(corpo["Veiculos"]) == 2 and corpo["InfIndicadoresOperacionais"]["ComposicaoVeicular"]
        v = env["frete.viagem"].browse([v.id])
        assert v.ciot_estado == "declarado" and v.ciot_verificador == "4321" and v.ciot_protocolo == "P1"


def test_declarar_ciot_peso_vem_dos_documentos_quando_nao_informado(make_env, monkeypatch):
    reg = []
    _ctx(monkeypatch, _antt(_ok, reg))
    with make_env("A") as env:
        v = _viagem_ciot(env, com_docs=False)
        env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": CH_NFE, "cod_municipio": "1200401", "peso": D("12.5")})
        v.write({"peso_carga": None})
        FR.declarar_ciot(env, v.id, agora=AGORA)
        assert [c for s, c in reg if s == "DeclaracaoOperacaoTransporte"][0]["DadosCarga"]["PesoCarga"] == 12.5


def test_declarar_ciot_sem_peso_nenhum_e_barrado(make_env, monkeypatch):
    _ctx(monkeypatch, _antt(_ok))
    with make_env("A") as env:
        v = _viagem_ciot(env, com_docs=False)
        env["frete.viagem_doc"].create({"viagem_id": v.id, "chave": CH_NFE, "cod_municipio": "1200401"})
        v.write({"peso_carga": None})
        with pytest.raises(FR.FreteErro, match="peso da carga"):
            FR.declarar_ciot(env, v.id, agora=AGORA)


def test_declarar_ciot_a_prazo_envia_parcela_com_adiantamento_descontado(make_env, monkeypatch):
    reg = []
    _ctx(monkeypatch, _antt(_ok, reg))
    with make_env("A") as env:
        v = _viagem_ciot(env, a_prazo=True, vencimento=dt.date(2026, 12, 30), adiantamento=D("200"))
        FR.declarar_ciot(env, v.id, agora=AGORA)
        pag = [c for s, c in reg if s == "DeclaracaoOperacaoTransporte"][0]["InfPagamento"][0]
        assert pag["IndPagamento"] == 1 and pag["ValorParcela"] == 800.0 and pag["DataVencimento"] == "2026-12-30"


def test_encerrar_e_cancelar_ciot_exigem_declaracao_previa(make_env, monkeypatch):
    _ctx(monkeypatch, _antt(_ok))
    with make_env("A") as env:
        with pytest.raises(FR.FreteErro, match="não encontrada"):
            FR.encerrar_ciot(env, uuid.uuid4())
        with pytest.raises(FR.FreteErro, match="não encontrada"):
            FR.cancelar_ciot(env, uuid.uuid4(), "motivo bem longo")
        v = _viagem_ciot(env)
        with pytest.raises(FR.FreteErro, match="não foi declarado"):
            FR.encerrar_ciot(env, v.id)
        with pytest.raises(FR.FreteErro, match="motivo do cancelamento"):
            FR.cancelar_ciot(env, v.id, "curto")
        with pytest.raises(FR.FreteErro, match="não foi declarado"):
            FR.cancelar_ciot(env, v.id, "motivo suficientemente longo")


def test_encerrar_ciot_envia_codigo_de_16_digitos_e_peso_e_marca_encerrado(make_env, monkeypatch):
    reg = []
    _ctx(monkeypatch, _antt(_ok, reg))
    with make_env("A") as env:
        v = _viagem_ciot(env)
        v.write({"ciot_estado": "declarado", "ciot_verificador": "4321"})
        FR.encerrar_ciot(env, v.id)
        assert reg[-1][0] == "EncerramentoOperacaoTransporte" and reg[-1][1]["CodigoIdentificacaoOperacao"] == "1234567890124321"
        assert reg[-1][1]["DadosCarga"]["PesoTotalCarga"] == 820.5
        assert env["frete.viagem"].browse([v.id]).ciot_estado == "encerrado"


def test_encerrar_ciot_sem_peso_e_barrado(make_env, monkeypatch):
    _ctx(monkeypatch, _antt(_ok))
    with make_env("A") as env:
        v = _viagem_ciot(env, com_docs=False)
        v.write({"ciot_estado": "declarado", "ciot_verificador": "4321", "peso_carga": None})
        with pytest.raises(FR.FreteErro, match="peso da carga"):
            FR.encerrar_ciot(env, v.id)


def test_cancelar_ciot_normaliza_espacos_do_motivo_e_marca_cancelado(make_env, monkeypatch):
    reg = []
    _ctx(monkeypatch, _antt(_ok, reg))
    with make_env("A") as env:
        v = _viagem_ciot(env)
        v.write({"ciot_estado": "declarado", "ciot_verificador": "4321"})
        FR.cancelar_ciot(env, v.id, "  Operacao   cancelada\npor engano  ")
        assert reg[-1][1]["MotivoCancelamento"] == "Operacao cancelada por engano"
        assert env["frete.viagem"].browse([v.id]).ciot_estado == "cancelado"


def test_producao_do_ciot_exige_permissao_explicita(make_env, monkeypatch):
    _ctx(monkeypatch, _antt(_ok), ambiente=1)
    with make_env("A") as env:
        v = _viagem_ciot(env)
        with pytest.raises(ErroFiscal, match="PRODUÇÃO"):
            FR.declarar_ciot(env, v.id, agora=AGORA)


# --------------------------------------------------------------------------- gerar CIOT
def test_gerar_ciot_regras_de_estado(make_env):
    with make_env("A") as env:
        with pytest.raises(FR.FreteErro, match="não encontrada"):
            FR.gerar_ciot_id(env, uuid.uuid4())
        v, _ = preparar(env)
        with pytest.raises(FR.FreteErro, match="Carga própria"):
            FR.gerar_ciot_id(env, v.id)
        v2 = env["frete.viagem"].create({"tp_emit": "1", "tp_transp": "1", "ciot": "123456789012"})
        with pytest.raises(FR.FreteErro, match="já tem um CIOT"):
            FR.gerar_ciot_id(env, v2.id)
        v3 = env["frete.viagem"].create({"tp_emit": "1", "tp_transp": "1"})
        env.conn.execute("UPDATE frete_viagem SET estado='emitida' WHERE id=%s", (v3.id,))
        with pytest.raises(FR.FreteErro, match="antes de emitir"):
            FR.gerar_ciot_id(env, v3.id)


def test_gerar_ciot_sem_chave_de_api_pede_configuracao(make_env):
    from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao

    with make_env("A") as env:
        v, _ = preparar(env, tp_emit="1", tp_transp="1")
        with pytest.raises(ErroConfiguracao, match="chave de API"):
            FR.gerar_ciot_id(env, v.id)


# =========================================================================== sugestões de preenchimento
def test_sugestoes_sem_valor_nao_sugerem_nada(make_env):
    with make_env("A") as env:
        assert FR.sugestoes(env, "frete.viagem", "tp_emit", "", {}) == {}
        assert FR.sugestoes(env, "frete.viagem", "tp_emit", None, {}) == {}


@pytest.mark.parametrize("valor, esperado", [("1", {"tp_transp": {"valor": "1"}}), ("3", {"tp_transp": {"valor": "1"}}), ("2", {})])
def test_sugestao_do_tipo_de_transportador_pelo_tipo_de_emissao(make_env, valor, esperado):
    with make_env("A") as env:
        assert FR.sugestoes(env, "frete.viagem", "tp_emit", valor, {}) == esperado


def test_sugestao_de_uf_pela_cidade_de_carga(make_env):
    with make_env("A") as env:
        from mooduo.orm import Filter as F

        pvh = env["clientes.cidade"].search(F.eq("codigo_ibge", "1100205"), limit=1)
        assert FR.sugestoes(env, "frete.viagem", "cidade_carga_id", pvh.id, {}) == {"uf_ini": {"valor": "RO"}}


def test_sugestao_do_veiculo_proprio_nao_preenche_nada(make_env):
    with make_env("A") as env:
        _, tracao = preparar(env)
        assert FR.sugestoes(env, "frete.viagem", "veiculo_id", tracao.id, {}) == {}


def _cfop_esperado(env, codigo):
    rec = env["entrada.cfop"].search(Filter.eq("codigo", codigo), limit=1)
    assert rec, f"CFOP {codigo} deveria estar na tabela"
    return {"cfop_id": {"valor": str(rec.id), "label": rec.display_name}}


def test_sugestao_cfop_depende_das_ufs_das_partes(make_env):
    with make_env("A") as env:
        mk = lambda nome, uf: env["core.parceiro"].create({"nome": nome, "cpf_cnpj": None, "tipo_pessoa": "fisica", "estado": uf})  # noqa: E731
        ro1, ro2, ac = mk("A", "RO"), mk("B", "RO"), mk("C", "AC")
        # o CFOP virou relação: a sugestão traz o cfop_id da tabela entrada.cfop (com o rótulo)
        assert FR.sugestoes(env, "frete.conhecimento", "remetente_id", ro1.id, {"destinatario_id": ro2.id}) == _cfop_esperado(env, "5353")
        assert FR.sugestoes(env, "frete.conhecimento", "destinatario_id", ac.id, {"remetente_id": ro1.id}) == _cfop_esperado(env, "6353")
        assert FR.sugestoes(env, "frete.conhecimento", "remetente_id", ro1.id, {}) == {}
        sem_uf = env["core.parceiro"].create({"nome": "D", "tipo_pessoa": "fisica"})
        assert FR.sugestoes(env, "frete.conhecimento", "remetente_id", sem_uf.id, {"destinatario_id": ro1.id}) == {}


def test_sugestao_de_modelo_desconhecido_e_vazia(make_env):
    with make_env("A") as env:
        assert FR.sugestoes(env, "outro.modelo", "x", "y", {}) == {}
        assert FR.OBSERVADOS["frete.viagem"] and FR.OBSERVADOS["frete.conhecimento"]
