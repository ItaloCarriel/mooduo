"""DPS sintética 1.02; validação local sem rede, emissão, banco ou credencial real."""

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from lxml import etree

from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nfse_nacional import builder_v102 as V
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroArtefatoAusente, ErroConfiguracao, ErroSchema
from tests.test_fiscal_nfse import assinador  # noqa: F401

NS = {"n": V.NS}
RTC = V.RTCDeclarado(0, "010101", "000", "000001")  # cenário sintético, não classificação de serviço real


def dps(**kwargs):
    dados = dict(prestador=B.Pessoa("12345678000195", "Prestador teste", "1100205"),
                 servico=B.Servico("010101", "Serviço sintético", Decimal("100"), "1100205"),
                 numero=12, tomador=B.Pessoa("98765432000198", "Tomador teste"),
                 emissao=datetime(2027, 1, 2, 10, tzinfo=timezone(timedelta(hours=-4))),
                 competencia=date(2027, 1, 2))
    dados.update(kwargs)
    return B.DPS(**dados)


def montar(d=None, **kw):
    args = dict(ind_dest=0, destinatario=None, rtc=RTC)
    args.update(kw)
    return V.montar(d or dps(), **args)


def test_dps_102_xml_estrutura_e_assinatura_sintetica(assinador):
    el, ident = montar()
    assert len(ident) == 45
    assert el.get("versao") == "1.02"
    inf = el.find("n:infDPS", NS)
    assert [etree.QName(e).localname for e in inf] == [
        "tpAmb", "dhEmi", "verAplic", "serie", "nDPS", "dCompet", "tpEmit", "finNFSe",
        "cLocEmi", "prest", "toma", "indDest", "serv", "valores", "IBSCBS"]
    assert inf.findtext("n:finNFSe", namespaces=NS) == "0"
    assert inf.findtext("n:indDest", namespaces=NS) == "0"
    assert inf.findtext("n:IBSCBS/n:valores/n:trib/n:CST", namespaces=NS) == "000"
    assert inf.findtext("n:IBSCBS/n:valores/n:trib/n:cClassTrib", namespaces=NS) == "000001"
    assert inf.findtext("n:valores/n:vServPrest/n:vServ", namespaces=NS) == "100.00"
    assert not inf.xpath(".//*[local-name()='vIBS' or local-name()='vCBS']")
    assinatura.assinar(el, id_referencia=ident, assinador=assinador, algoritmo="sha256")
    assert assinatura.verificar(el) == []
    V.validar_dps(el)


def test_102_nao_muda_contrato_101():
    original = dps()
    legado, ident1 = B.montar(original)
    novo, ident2 = montar(original)
    assert ident1 == ident2
    assert legado.get("versao") == "1.01"
    assert legado.find(".//n:IBSCBS", NS) is None
    assert novo.get("versao") == "1.02"
    assert xsd.validar(legado, "nfse_nacional", "dps", em=date(2027, 1, 2)).id == "SNNFSe_1.01"
    with pytest.raises(ErroConfiguracao):
        V.validar_dps(legado)
    with pytest.raises(ErroSchema):
        xsd.validar(novo, "nfse_nacional", "dps", em=date(2027, 1, 2))


def test_destinatario_distinto_e_endereco():
    p = B.Pessoa("12345678901", "Destinatário teste", "1100205", "76800000", "Rua teste", "5", "Centro")
    el, _ = montar(ind_dest=1, destinatario=p)
    inf = el.find("n:infDPS", NS)
    assert inf.findtext("n:indDest", namespaces=NS) == "1"
    assert inf.findtext("n:dest/n:CPF", namespaces=NS) == p.documento
    assert inf.findtext("n:dest/n:end/n:endNac/n:cMun", namespaces=NS) == "1100205"
    V.validar_dps(el)


@pytest.mark.parametrize("regime,reg_ap", [(2, None), (3, 1)])
def test_cenario_simples_sem_grupo_rtc_explicito(regime, reg_ap):
    el, _ = montar(dps(op_simp_nac=regime, reg_ap_trib_sn=reg_ap), rtc=None)
    assert el.find(".//n:IBSCBS", NS) is None
    assert el.find(".//n:indDest", NS) is not None
    V.validar_dps(el)


@pytest.mark.parametrize("kwargs", [
    {"ind_dest": 1}, {"ind_dest": True}, {"ind_dest": 3},
    {"destinatario": B.Pessoa("12345678901", "Teste")},
    {"ind_dest": 1, "destinatario": B.Pessoa("98765432000198", "Mesmo")},
    {"ind_dest": 1, "destinatario": B.Pessoa("12345678901", "IM", im="1")},
    {"rtc": None}, {"rtc": replace(RTC, ind_final=True)}, {"rtc": replace(RTC, ind_final=2)},
    {"rtc": replace(RTC, codigo_indicador_operacao="1")},
    {"rtc": replace(RTC, codigo_indicador_operacao=10101)},
    {"rtc": replace(RTC, classificacao="200001")},
    {"rtc": replace(RTC, cst="200")},
])
def test_recusa_parametros_fora_do_recorte(kwargs):
    with pytest.raises(ErroConfiguracao):
        montar(**kwargs)


@pytest.mark.parametrize("kwargs", [
    {"ambiente": 1}, {"tp_emit": 2}, {"trib_issqn": 3}, {"tomador": None},
    {"emissao": None}, {"emissao": datetime(2027, 1, 2)}, {"competencia": None},
    {"servico": B.Servico("990201", "Novo fato gerador", Decimal("100"), "1100205")},
])
def test_recusa_emissao_ou_fato_gerador_nao_suportado(kwargs):
    with pytest.raises(ErroConfiguracao):
        montar(dps(**kwargs))


@pytest.mark.parametrize("campo", ["finNFSe", "indDest"])
def test_xsd_exige_indicadores_raiz(campo):
    el, _ = montar()
    inf = el.find("n:infDPS", NS)
    inf.remove(inf.find(f"n:{campo}", NS))
    with pytest.raises(ErroSchema):
        V.validar_dps(el)


def test_pacote_ausente_ou_adulterado(monkeypatch, tmp_path):
    V._schema.cache_clear()
    try:
        path = tmp_path / "pacote.zip"
        monkeypatch.setattr(V, "PACOTE", path)
        with pytest.raises(ErroArtefatoAusente):
            montar()
        path.write_bytes(b"XSD modificado")
        with pytest.raises(ErroArtefatoAusente, match="SHA-256"):
            montar()
    finally:
        V._schema.cache_clear()
