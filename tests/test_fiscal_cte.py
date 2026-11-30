"""CT-e 4.00 rodoviário: o XML montado passa no XSD oficial, envio síncrono idempotente, rejeição registrada e
cancelamento validado. SEFAZ simulada."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D

import httpx
import pytest
from lxml import etree

from mooduo.addons.mooduo_fiscal_br.emissor.cte import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.cte import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nfe.builder import calcular_ibscbs
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroRejeicao, ErroSchema
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import ClienteSoap

from .test_fiscal_nfe import assinador  # noqa: F401

FUSO = dt.timezone(dt.timedelta(hours=-4))
CH_NFE = "11261112345678000195550010000000011123456783"
NS = B.NS
HOJE = dt.date(2026, 11, 20)


@pytest.fixture(scope="module", autouse=True)
def _xsd_oficial():
    xsd._schema.cache_clear()
    if xsd.faltando("cte"):
        pytest.skip("XSD oficiais do CT-e não instalados")


def end(cmun="1100205", mun="PORTO VELHO", uf="RO"):
    return B.Endereco("RUA TESTE", "100", "CENTRO", cmun, mun, uf, "76800000", fone="69999999999")


def cte(**kw) -> B.CTe:
    emit = B.EmitenteCTe("12345678000195", "TRANSPORTADORA TESTE LTDA", end(), "00000000000000", crt=3)
    rem = B.Parte("11222333000181", "REMETENTE LTDA", end(), ie="123456")
    dest = B.Parte("98765432000110", "DESTINATARIO LTDA", end("1200401", "RIO BRANCO", "AC"), ie="654321")
    args = dict(emitente=emit, numero=1, cfop="6353", natureza="PRESTACAO DE SERVICO DE TRANSPORTE", remetente=rem,
                destinatario=dest, valor_prestacao=D("1000"), carga_valor=D("1500.50"), carga_peso=D("820.5"),
                produto="CARGA GERAL", chaves_nfe=[CH_NFE], mun_ini=("1100205", "PORTO VELHO", "RO"),
                mun_fim=("1200401", "RIO BRANCO", "AC"), rntrc="12345678", tomador=0, ind_ie_toma=1,
                icms={"cst": "00", "base": D("1000"), "aliquota": D("12"), "valor": D("120")},
                componentes=[("Frete valor", D("900")), ("Pedagio", D("100"))],
                emissao=dt.datetime(2026, 11, 20, 9, tzinfo=FUSO), codigo_numerico=12345678)
    args.update(kw)
    return B.CTe(**args)


def assinado(c, assinador):
    raiz, chave = B.montar(c)
    B.inf_cte_supl(raiz, "https://dfe-portal.svrs.rs.gov.br/cte/qrCode", chave, c.ambiente)
    T.assinar_cte(raiz, assinador, em=HOJE)
    return raiz, chave


def test_chave_e_xml_do_ct_e_passam_no_xsd_oficial(assinador):
    raiz, chave = assinado(cte(), assinador)
    assert len(chave) == 44 and chave[20:22] == "57" and chave[:2] == "11"
    xsd.validar(raiz, "cte", "cte", em=HOJE)
    assert assinatura.verificar(raiz) == []


@pytest.mark.parametrize("ajuste", [
    dict(icms={"cst": "40"}),
    dict(icms={"simples": True}, emitente=B.EmitenteCTe("12345678000195", "TRANSPORTADORA SN", end(), "00000000000000", crt=1)),
    dict(tomador=3, ind_ie_toma=1),
    dict(tomador=1, expedidor=B.Parte("55666777000199", "EXPEDIDOR", end(), ie="1")),
    dict(tomador=4, tomador_outro=B.Parte("55666777000199", "TOMADOR TERCEIRO", end(), ie="1")),
    dict(ibscbs=calcular_ibscbs(D("1000"), D("0.1"), D("0"), D("0.9"), cst="000", c_class_trib="000001")),
])
def test_variacoes_de_tomador_icms_e_ibscbs_passam_no_xsd(assinador, ajuste):
    raiz, _ = assinado(cte(**ajuste), assinador)
    xsd.validar(raiz, "cte", "cte", em=HOJE)


@pytest.mark.parametrize("ajuste, trecho", [
    (dict(chaves_nfe=[]), "NF-e"),
    (dict(chaves_nfe=["123"]), "chave"),
    (dict(rntrc="123"), "RNTRC"),
    (dict(valor_prestacao=D("0")), "maiores que zero"),
    (dict(cfop="63"), "CFOP"),
    (dict(tomador=4), "tomador"),
    (dict(modal="02"), "rodoviário"),
    (dict(icms={"cst": "60"}), "ICMS"),
])
def test_entrada_invalida_nem_chega_ao_xml(ajuste, trecho):
    with pytest.raises((ValueError, NotImplementedError), match=trecho):
        B.montar(cte(**ajuste))


def _prot(chave, cstat=100, motivo="Autorizado o uso do CT-e"):
    return (f'<protCTe xmlns="{NS}" versao="4.00"><infProt><tpAmb>2</tpAmb><verAplic>SVRS202611</verAplic>'
            f'<chCTe>{chave}</chCTe><dhRecbto>2026-11-20T09:00:05-04:00</dhRecbto><nProt>911260000000001</nProt>'
            f'<digVal>AAAAAAAAAAAAAAAAAAAAAAAAAAA=</digVal><cStat>{cstat}</cStat><xMotivo>{motivo}</xMotivo></infProt></protCTe>')


def _ret(chave, cstat=100, motivo="Autorizado o uso do CT-e"):
    return (f'<retCTe xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><cUF>11</cUF><verAplic>SVRS202611</verAplic>'
            f'<cStat>104</cStat><xMotivo>Lote processado</xMotivo>{_prot(chave, cstat, motivo)}</retCTe>')


def _soap(corpo):
    return httpx.Response(200, text=('<soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope"><soap:Body>'
                                     f'<cteResultMsg xmlns="http://www.portalfiscal.inf.br/cte/wsdl/X">{corpo}'
                                     '</cteResultMsg></soap:Body></soap:Envelope>'))


def sefaz(comportamento):
    chamadas = []

    def h(req):
        corpo = etree.fromstring(req.content).xpath("//*[local-name()='cteDadosMsg']")[0]
        xml = T.descompactar(corpo.text) if (corpo.text or "").strip() else etree.tostring(corpo[0])
        raiz = etree.fromstring(xml)
        tag = etree.QName(raiz).localname
        chave = (raiz.xpath("string(//*[local-name()='infCte']/@Id)")[3:] if tag == "CTe"
                 else raiz.xpath("string(//*[local-name()='chCTe'])"))
        servico = {"CTe": "autorizacao", "consSitCTe": "consulta", "eventoCTe": "evento"}[tag]
        chamadas.append(servico)
        return comportamento(servico, chave)

    return ClienteSoap(httpx.Client(transport=httpx.MockTransport(h)), dormir=lambda s: None), chamadas


def test_homologacao_usa_a_razao_social_exigida_no_remetente():
    """Rejeição 646: em homologação a SEFAZ exige o texto fixo na razão social do remetente; em produção vai o nome real."""
    def nome_rem(ambiente):
        el, _ = B.montar(cte(ambiente=ambiente))
        return el.xpath("string(//*[local-name()='rem']/*[local-name()='xNome'])")

    assert nome_rem(2) == "CTE EMITIDO EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
    assert nome_rem(1) == "REMETENTE LTDA"


def test_emissao_idempotente(assinador):
    soap, chamadas = sefaz(lambda s, ch: _soap(_ret(ch)))
    repo = T.RepositorioMemoria()
    r1 = T.emitir(cte(), assinador, soap, repo, em=HOJE)
    r2 = T.emitir(cte(), assinador, soap, repo, em=HOJE)
    assert r1.situacao == "autorizada" and r1.protocolo == "911260000000001" and r2.adotado_da_consulta
    assert chamadas == ["autorizacao"]
    assert etree.QName(etree.fromstring(r1.xml_autorizado)).localname == "cteProc"


def test_rejeicao_e_producao_bloqueada(assinador):
    soap, chamadas = sefaz(lambda s, ch: _soap(_ret(ch, cstat=539 + 1, motivo="Rejeicao: teste")))
    repo = T.RepositorioMemoria()
    with pytest.raises(ErroRejeicao) as e:
        T.emitir(cte(), assinador, soap, repo, em=HOJE)
    assert e.value.cstat == 540 and next(iter(repo.docs.values()))["situacao"] == "rejeitada"
    with pytest.raises(ErroConfiguracao, match="PRODUÇÃO"):
        T.emitir(cte(ambiente=1), assinador, soap, T.RepositorioMemoria(), em=HOJE)


def test_duplicidade_adota_a_consulta(assinador):
    def comp(servico, chave):
        if servico == "autorizacao":
            return _soap(f'<retCTe xmlns="{NS}" versao="4.00"><tpAmb>2</tpAmb><cUF>11</cUF><verAplic>X</verAplic>'
                         '<cStat>539</cStat><xMotivo>Rejeicao: Duplicidade de CT-e</xMotivo></retCTe>')
        return _soap(f'<retConsSitCTe xmlns="{NS}" versao="4.00">{_prot(chave)}</retConsSitCTe>')

    soap, chamadas = sefaz(comp)
    r = T.emitir(cte(), assinador, soap, T.RepositorioMemoria(), em=HOJE)
    assert chamadas == ["autorizacao", "consulta"] and r.adotado_da_consulta


def _ret_evento(chave, cstat=135):
    return (f'<retEventoCTe xmlns="{NS}" versao="4.00"><infEvento><tpAmb>2</tpAmb><verAplic>X</verAplic><cOrgao>11</cOrgao>'
            f'<cStat>{cstat}</cStat><xMotivo>Evento registrado e vinculado a CT-e</xMotivo><chCTe>{chave}</chCTe>'
            f'<nProt>911260000000002</nProt></infEvento></retEventoCTe>')


def test_cancelamento(assinador):
    chave = B.montar(cte())[1]
    soap, chamadas = sefaz(lambda s, ch: _soap(_ret_evento(chave)))
    kw = dict(uf="RO", ambiente=2, documento="12345678000195", chave=chave, em=HOJE)
    r = T.cancelar(soap, assinador, protocolo="911260000000001", justificativa="Frete lancado em duplicidade",
                   confirmado=True, **kw)
    assert r[0] == 135 and chamadas == ["evento"] and b"evCancCTe" in r[3]
    with pytest.raises(ErroConfiguracao):
        T.cancelar(soap, assinador, protocolo="911260000000001", justificativa="Frete lancado em duplicidade", **kw)
    with pytest.raises(ValueError, match="justificativa"):
        T.cancelar(soap, assinador, protocolo="911260000000001", justificativa="curta", confirmado=True, **kw)
    with pytest.raises(ErroSchema):
        T.cancelar(soap, assinador, protocolo="12", justificativa="Frete lancado em duplicidade", confirmado=True, **kw)
    assert chamadas == ["evento"]
