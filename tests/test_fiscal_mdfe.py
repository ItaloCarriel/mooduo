"""MDF-e 3.00 rodoviário: o XML montado passa no XSD oficial, a chave de acesso é a do MOC, o envio síncrono é
idempotente e os eventos (cancelamento, encerramento, inclusão de condutor) são validados antes de ir à rede.
A SEFAZ é simulada; o que NÃO se prova aqui (WSDL, GZip na recepção síncrona, vigência de produção) está em
``emissor/mdfe/transmitter.py`` e no estudo do módulo de frete."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import httpx
import pytest
from lxml import etree

from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import events as E
from mooduo.addons.mooduo_fiscal_br.emissor.mdfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroRejeicao, ErroSchema
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap

from .test_fiscal_nfe import assinador  # noqa: F401  (fixture de certificado de teste)

FUSO = dt.timezone(dt.timedelta(hours=-4))
CH_NFE = "11261112345678000195550010000000011123456783"
CH_NFE2 = "11261112345678000195550010000000021123456784"
CH_CTE = "11261112345678000195570010000000011123456780"
NS = B.NS


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("mdfe"):
        pytest.skip("XSD oficiais do MDF-e não instalados (scripts/fiscal_baixar_artefatos.py --instalar-todos)")


def emitente(doc="12345678000195"):
    end = B.EnderecoEmit("RUA TESTE", "100", "CENTRO", "1100205", "PORTO VELHO", "RO", "76800000", fone="69999999999")
    return B.EmitenteMdfe(doc, "TRANSPORTADORA TESTE LTDA", end, ie="00000000000000")


def mdfe(**kw) -> B.MDFe:
    tracao = B.Veiculo("ABC1D23", 8000, cap_kg=14000, renavam="12345678901", uf="RO", tp_rod="03", tp_car="02")
    args = dict(
        emitente=emitente(), numero=1, uf_ini="RO", uf_fim="AC", tp_emit=2,
        carregamentos=[B.Local("1100205", "PORTO VELHO")],
        descargas=[B.Descarga(B.Local("1200401", "RIO BRANCO"), [B.DocTransportado(CH_NFE), B.DocTransportado(CH_NFE2)])],
        tracao=tracao, condutores=[B.Condutor("JOAO DA SILVA", "12345678909")],
        valor_carga=D("1500.50"), peso_carga=D("820.5"), percurso=[],
        emissao=dt.datetime(2026, 11, 20, 9, 0, tzinfo=FUSO), codigo_numerico=12345678,
        produto={"tp_carga": "05", "descricao": "CARGA GERAL", "ncm": "84713012"})
    args.update(kw)
    return B.MDFe(**args)


def prestador(**kw) -> B.MDFe:
    """Transportadora (ETC) com CIOT, vale-pedágio, contratante, pagamento a prazo e seguro."""
    pag = B.PagamentoFrete("98765432000110", "AUTONOMO TESTE",
                           [B.ComponenteFrete("04", D("1000")), B.ComponenteFrete("01", D("80"))], D("1080"),
                           a_prazo=True, parcelas=[B.Parcela("1", dt.date(2026, 12, 20), D("540")),
                                                   B.Parcela("2", dt.date(2027, 1, 20), D("540"))], pix="69999999999")
    args = dict(
        tp_emit=1, tp_transp=1, rntrc="12345678", ciots=[B.Ciot("123456789012", "12345678000195")],
        vales=[B.ValePedagio("11222333000181", D("80"), cnpj_pagador="12345678000195", n_compra="987654", tipo="01")],
        categoria_veiculo="04", contratantes=[B.Contratante("55666777000199", "CLIENTE CONTRATANTE", numero_contrato="C-1",
                                                           valor_contrato=D("1080"))],
        pagamentos=[pag],
        seguros=[B.Seguro(1, seguradora="SEGURADORA TESTE", seguradora_cnpj="33444555000166", apolice="AP-123",
                          averbacoes=["AV-1"])],
        reboques=[B.Veiculo("XYZ9K88", 6000, cap_kg=25000, tp_car="03", uf="RO",
                            proprietario=B.Proprietario("98765432000110", "87654321", "AUTONOMO TESTE", "ISENTO", "RO", "1"))],
        descargas=[B.Descarga(B.Local("1200401", "RIO BRANCO"), [B.DocTransportado(CH_CTE, "cte")])],
        info_complementar="Viagem de teste")
    args.update(kw)
    return mdfe(**args)


def assinado(m, assinador):
    raiz, chave = B.montar(m)
    B.inf_mdfe_supl(raiz, "https://dfe-portal.svrs.rs.gov.br/mdfe/qrCode", chave, m.ambiente)
    T.assinar_mdfe(raiz, assinador, em=dt.date(2026, 11, 20))
    return raiz, chave


# --------------------------------------------------------------------------- XML e chave
def test_chave_de_acesso_do_moc():
    _, chave = B.montar(mdfe())
    assert len(chave) == 44 and chave[:2] == "11" and chave[2:6] == "2611" and chave[6:20] == "12345678000195"
    assert chave[20:22] == "58" and chave[22:25] == "001" and chave[25:34] == "000000001"
    assert chave[34] == "1" and chave[35:43] == "12345678"
    from mooduo.addons.mooduo_fiscal_br.emissor.nfe.builder import digito_verificador
    assert int(chave[-1]) == digito_verificador(chave[:43])


def test_carga_propria_passa_no_xsd_oficial(assinador):
    raiz, chave = assinado(mdfe(), assinador)
    assert raiz.find(f"{{{NS}}}infMDFe").get("Id") == f"MDFe{chave}"
    assert xsd.validar(raiz, "mdfe", "mdfe", em=dt.date(2026, 11, 20)).id == "PL_MDFe_300b"
    assert assinatura.verificar(raiz) == []


def test_prestador_com_ciot_vale_pedagio_pagamento_e_seguro_passa_no_xsd(assinador):
    raiz, _ = assinado(prestador(), assinador)
    xsd.validar(raiz, "mdfe", "mdfe", em=dt.date(2026, 11, 20))
    ant = raiz.find(f".//{{{NS}}}infANTT")
    assert ant.findtext(f"{{{NS}}}infCIOT/{{{NS}}}CIOT") == "123456789012"
    assert ant.findtext(f".//{{{NS}}}vValePed") == "80.00" and ant.findtext(f".//{{{NS}}}vContrato") == "1080.00"
    assert raiz.findtext(f".//{{{NS}}}tot/{{{NS}}}qCTe") == "1" and raiz.find(f".//{{{NS}}}tot/{{{NS}}}qNFe") is None
    assert raiz.findtext(f".//{{{NS}}}tot/{{{NS}}}qCarga") == "820.5000"


def test_xsd_recusa_xml_fora_do_leiaute(assinador):
    raiz, _ = assinado(mdfe(), assinador)
    raiz.find(f".//{{{NS}}}ide/{{{NS}}}modal").text = "9"
    with pytest.raises(ErroSchema):
        xsd.validar(raiz, "mdfe", "mdfe", em=dt.date(2026, 11, 20))


@pytest.mark.parametrize("ajuste, trecho", [
    (dict(tp_emit=1, tp_transp=None), "tipo de transportador"),
    (dict(tp_emit=2, tp_transp=1), "carga própria"),
    (dict(condutores=[]), "condutores"),
    (dict(descargas=[B.Descarga(B.Local("1200401", "RIO BRANCO"), [])]), "documento"),
    (dict(valor_carga=D("0")), "maiores que zero"),
    (dict(modal=2), "rodoviário"),
    (dict(descargas=[B.Descarga(B.Local("1200401", "RB"), [B.DocTransportado(CH_NFE), B.DocTransportado(CH_NFE)])]),
     "repetido"),
    (dict(descargas=[B.Descarga(B.Local("1200401", "RB"), [B.DocTransportado("123")])]), "chave"),
])
def test_entrada_invalida_nem_chega_ao_xml(ajuste, trecho):
    with pytest.raises((ValueError, NotImplementedError), match=trecho):
        B.montar(mdfe(**ajuste))


# --------------------------------------------------------------------------- envio
def _prot(chave, cstat=100, motivo="Autorizado o uso do MDF-e"):
    return (f'<protMDFe xmlns="{NS}" versao="3.00"><infProt><tpAmb>2</tpAmb><verAplic>SVRS202611</verAplic>'
            f'<chMDFe>{chave}</chMDFe><dhRecbto>2026-11-20T09:00:05-04:00</dhRecbto><nProt>911260000000001</nProt>'
            f'<digVal>AAAAAAAAAAAAAAAAAAAAAAAAAAA=</digVal><cStat>{cstat}</cStat><xMotivo>{motivo}</xMotivo></infProt></protMDFe>')


def _ret(chave, cstat=100, motivo="Autorizado o uso do MDF-e", cstat_ret=104):
    return (f'<retMDFe xmlns="{NS}" versao="3.00"><tpAmb>2</tpAmb><cUF>11</cUF><verAplic>SVRS202611</verAplic>'
            f'<cStat>{cstat_ret}</cStat><xMotivo>Lote processado</xMotivo>{_prot(chave, cstat, motivo)}</retMDFe>')


def _soap(corpo: str) -> httpx.Response:
    return httpx.Response(200, text=('<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
                                     f'<mdfeResultMsg xmlns="http://www.portalfiscal.inf.br/mdfe/wsdl/X">{corpo}'
                                     '</mdfeResultMsg></soap:Body></soap:Envelope>'))


def sefaz(comportamento):
    chamadas = []

    def h(req):
        corpo = etree.fromstring(req.content).xpath("//*[local-name()='mdfeDadosMsg']")[0]
        xml = T.descompactar(corpo.text) if (corpo.text or "").strip() else etree.tostring(corpo[0])
        raiz = etree.fromstring(xml)
        tag = etree.QName(raiz).localname
        chave = (raiz.xpath("string(//*[local-name()='infMDFe']/@Id)")[4:] if tag == "MDFe"
                 else raiz.xpath("string(//*[local-name()='chMDFe'])"))
        servico = {"MDFe": "autorizacao", "consSitMDFe": "consulta", "eventoMDFe": "evento"}[tag]
        chamadas.append(servico)
        return comportamento(servico, chave, raiz)

    return ClienteSoap(httpx.Client(transport=httpx.MockTransport(h)), dormir=lambda s: None), chamadas


def test_emissao_e_idempotencia(assinador):
    soap, chamadas = sefaz(lambda s, ch, raiz: _soap(_ret(ch)))
    repo = T.RepositorioMemoria()
    r1 = T.emitir(mdfe(), assinador, soap, repo, em=dt.date(2026, 11, 20))
    r2 = T.emitir(mdfe(), assinador, soap, repo, em=dt.date(2026, 11, 20))
    assert r1.situacao == "autorizada" and r1.cstat == 100 and r1.protocolo == "911260000000001"
    assert chamadas == ["autorizacao"] and r2.adotado_da_consulta                    # a 2ª não vai à rede
    proc = etree.fromstring(r1.xml_autorizado)
    assert etree.QName(proc).localname == "mdfeProc" and proc.find(f"{{{NS}}}protMDFe") is not None
    assert repo.docs[r1.chave]["pacote_xsd"] == "PL_MDFe_300b"


def test_rejeicao_fica_registrada_e_nao_repete(assinador):
    soap, chamadas = sefaz(lambda s, ch, raiz: _soap(_ret(ch, cstat=684, motivo="Rejeicao: CIOT nao informado")))
    repo = T.RepositorioMemoria()
    with pytest.raises(ErroRejeicao) as e:
        T.emitir(mdfe(), assinador, soap, repo, em=dt.date(2026, 11, 20))
    assert e.value.cstat == 684 and chamadas == ["autorizacao"]
    assert next(iter(repo.docs.values()))["situacao"] == "rejeitada"


def test_duplicidade_adota_o_resultado_da_consulta(assinador):
    def comp(servico, chave, raiz):
        if servico == "autorizacao":
            return _soap(f'<retMDFe xmlns="{NS}" versao="3.00"><tpAmb>2</tpAmb><cUF>11</cUF><verAplic>X</verAplic>'
                         '<cStat>539</cStat><xMotivo>Rejeicao: Duplicidade de MDF-e</xMotivo></retMDFe>')
        return _soap(f'<retConsSitMDFe xmlns="{NS}" versao="3.00">{_prot(chave)}</retConsSitMDFe>')

    soap, chamadas = sefaz(comp)
    r = T.emitir(mdfe(), assinador, soap, T.RepositorioMemoria(), em=dt.date(2026, 11, 20))
    assert chamadas == ["autorizacao", "consulta"] and r.adotado_da_consulta and r.situacao == "autorizada"


def test_producao_exige_permissao_explicita(assinador):
    soap, chamadas = sefaz(lambda s, ch, raiz: _soap(_ret(ch)))
    with pytest.raises(ErroConfiguracao, match="PRODUÇÃO"):
        T.emitir(mdfe(ambiente=1), assinador, soap, T.RepositorioMemoria(), em=dt.date(2026, 11, 20))
    assert chamadas == []


def test_resposta_compactada_tambem_e_aceita(assinador):
    def comp(servico, chave, raiz):
        return _soap(T.compactar(_ret(chave).encode()))

    soap, _ = sefaz(comp)
    assert T.emitir(mdfe(), assinador, soap, T.RepositorioMemoria(), em=dt.date(2026, 11, 20)).cstat == 100


# --------------------------------------------------------------------------- eventos
def _ret_evento(chave, cstat=135):
    return (f'<retEventoMDFe xmlns="{NS}" versao="3.00"><infEvento><tpAmb>2</tpAmb><verAplic>X</verAplic><cOrgao>11</cOrgao>'
            f'<cStat>{cstat}</cStat><xMotivo>Evento registrado e vinculado a MDF-e</xMotivo><chMDFe>{chave}</chMDFe>'
            f'<nProt>911260000000002</nProt></infEvento></retEventoMDFe>')


def test_cancelamento_encerramento_e_condutor_passam_no_xsd_e_registram(assinador):
    chave = B.montar(mdfe())[1]
    soap, chamadas = sefaz(lambda s, ch, raiz: _soap(_ret_evento(chave)))
    kw = dict(ambiente=2, documento="12345678000195", chave=chave, em=dt.date(2026, 11, 20))
    c = E.cancelar(soap, assinador, protocolo="911260000000001", justificativa="Erro no peso da carga informado",
                   confirmado=True, **kw)
    e = E.encerrar(soap, assinador, protocolo="911260000000001", data=dt.date(2026, 11, 21), cod_municipio="1200401",
                   confirmado=True, **kw)
    d = E.incluir_condutor(soap, assinador, nome="MARIA SOUZA", cpf="98765432100", seq=1, **kw)
    assert [x[0] for x in (c, e, d)] == [135, 135, 135] and chamadas == ["evento"] * 3
    assert b"evCancMDFe" in c[3] and b"evEncMDFe" in e[3] and b"evIncCondutorMDFe" in d[3]


def test_eventos_exigem_decisao_e_dados_validos(assinador):
    chave = B.montar(mdfe())[1]
    soap, chamadas = sefaz(lambda s, ch, raiz: _soap(_ret_evento(chave)))
    kw = dict(ambiente=2, documento="12345678000195", chave=chave, em=dt.date(2026, 11, 20))
    with pytest.raises(ErroConfiguracao):
        E.cancelar(soap, assinador, protocolo="911260000000001", justificativa="Erro no peso da carga", **kw)
    with pytest.raises(ErroConfiguracao):
        E.encerrar(soap, assinador, protocolo="911260000000001", data=dt.date(2026, 11, 21), cod_municipio="1200401", **kw)
    with pytest.raises(ValueError, match="justificativa"):
        E.cancelar(soap, assinador, protocolo="911260000000001", justificativa="curta", confirmado=True, **kw)
    with pytest.raises(ErroSchema):                       # protocolo fora do padrão: o XSD do evento recusa, sem rede
        E.cancelar(soap, assinador, protocolo="123", justificativa="Erro no peso da carga informado",
                   confirmado=True, **kw)
    assert chamadas == []


def test_rejeicao_de_evento_sobe_com_codigo(assinador):
    chave = B.montar(mdfe())[1]
    soap, _ = sefaz(lambda s, ch, raiz: _soap(_ret_evento(chave, cstat=651)))
    with pytest.raises(ErroRejeicao) as e:
        E.cancelar(soap, assinador, ambiente=2, documento="12345678000195", chave=chave, protocolo="911260000000001",
                   justificativa="Erro no peso da carga informado", confirmado=True, em=dt.date(2026, 11, 20))
    assert e.value.cstat == 651
