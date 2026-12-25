"""Laboratório sem rede e sem efeito fiscal: prova nunca é autenticada."""
from datetime import timedelta, timezone
from uuid import uuid4

import pytest
from lxml import etree

from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_entrada import promocoes_brinde_retorno as R
from mooduo.addons.mooduo_entrada import promocoes_brinde_tentativa as T
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as F
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.transporte import NS_SOAP12
from tests.test_fiscal_nfe import assinador as assinador
from tests.test_promocoes_brinde_conciliacao import _fixture


def _caso(assinador, op="autorizacao", *, empresa_uuid=False):
    uso, reg, ctx = _fixture(assinador, empresa_uuid=empresa_uuid)
    xml = reg["xml_assinado"].encode()
    ctx["certificado_der"] = assinador.certificado_der
    identidade = I.identidade(uso, xml, **ctx)
    lote = "000000000000001" if op == "autorizacao" else None
    tentativa = {"id": uuid4(), "company_id": uso["company_id"], "uso_id": uso["id"],
                 "xml_sha256": identidade["xml_sha256"], "operacao": op, "lote": lote,
                 "evento": "envio_iniciado" if lote else "retorno_desconhecido",
                 "criado_em": identidade["emissao"] + timedelta(seconds=1),
                 **T._envelope(identidade, xml, operacao=op, lote=lote, agora=ctx["agora"])}
    soap = "{" + NS_SOAP12 + "}"
    wsdl = "{" + F.WSDL + F.SERVICOS[op] + "}"
    env = etree.Element(soap + "Envelope")
    wrapper = etree.SubElement(etree.SubElement(env, soap + "Body"), wsdl + "nfeResultMsg")
    ret = etree.SubElement(wrapper, C.NFE + ("retEnviNFe" if lote else "retConsSitNFe"),
                           nsmap={None: F.NS}, versao="4.00")
    for k, v in (("tpAmb", "2"), ("verAplic", "FIXTURE"), ("cStat", "104" if lote else "100"),
                 ("xMotivo", "RETORNO SINTETICO SEM VALOR FISCAL"), ("cUF", reg["chave"][:2]),
                 ("dhRecbto", (identidade["emissao"] + timedelta(seconds=2)).isoformat())):
        etree.SubElement(ret, C.NFE + k).text = v
    if not lote:
        etree.SubElement(ret, C.NFE + "chNFe").text = identidade["chave"]
    ret.append(etree.fromstring(reg["xml_autorizado"].encode()).find(C.NFE + "protNFe"))
    identidade["emissao"] = identidade["emissao"].astimezone(timezone.utc)
    return (uso, xml, identidade, tentativa), ctx, env, ret


def _diagnosticar(args, ctx, bruto, status=200):
    return R.diagnosticar_retorno_sintetico(*args, bruto=bruto, status_http=status,
                                         recebido_em=ctx["agora"], **ctx)


@pytest.mark.parametrize("op", ["autorizacao", "consulta"])
def test_diagnostico_coerente_nao_e_prova(assinador, op):
    args, ctx, env, _ = _caso(assinador, op)
    bruto = etree.tostring(env)
    resultado = _diagnosticar(args, ctx, bruto)
    assert resultado["estado"] == "protocolo_coerente_sintetico"
    assert resultado["origem"] == "fixture_sintetica"
    assert resultado["evidencia_autenticada"] is resultado["permite_consumir"] is False
    assert resultado["cstat_protocolo"] == 100
    assert args[2]["chave"] not in repr(resultado)
    assert resultado["resposta_sha256"] != resultado["xml_sha256"]
    assert args[0]["estado"] == "reservado"


@pytest.mark.parametrize("campo", ["requisicao_sha256", "destino_sha256", "xml_sha256", "uso_id", "evento",
                                   "pacote_xsd", "lote", "company_id"])
def test_compromisso_adulterado_recusado(assinador, campo):
    args, ctx, env, _ = _caso(assinador)
    args[3][campo] = "000000000000002" if campo == "lote" else "outro"
    with pytest.raises(ValueError):
        _diagnosticar(args, ctx, etree.tostring(env))


@pytest.mark.parametrize("campo", ["tpAmb", "chNFe", "digVal", "cStat"])
def test_retorno_protocolo_incoerente(assinador, campo):
    args, ctx, env, ret = _caso(assinador)
    ret.find(f"{C.NFE}protNFe/{C.NFE}infProt/{C.NFE}{campo}").text = "9"
    resultado = _diagnosticar(args, ctx, etree.tostring(env))
    assert resultado["estado"] == "resposta_incoerente"
    assert not resultado["permite_consumir"]


def test_http_timeout_fault_e_dtd(assinador):
    args, ctx, env, _ = _caso(assinador)
    for status, bruto in [(None, None), (503, etree.tostring(env)), (302, b"redirect")]:
        assert _diagnosticar(args, ctx, bruto, status)["estado"] == "retorno_desconhecido"
    dtd = b"<!DOCTYPE Envelope [<!ENTITY x 'unsafe'>]>" + etree.tostring(env)
    assert _diagnosticar(args, ctx, dtd)["estado"] == "resposta_incoerente"
    body = env.find("{" + NS_SOAP12 + "}Body")
    body.clear()
    etree.SubElement(body, "{" + NS_SOAP12 + "}Fault")
    assert _diagnosticar(args, ctx, etree.tostring(env))["estado"] == "resposta_incoerente"


def test_consulta_nao_localizada_nao_libera(assinador):
    args, ctx, env, ret = _caso(assinador, "consulta")
    ret.remove(ret.find(C.NFE + "protNFe"))
    ret.find(C.NFE + "cStat").text = "217"
    resultado = _diagnosticar(args, ctx, etree.tostring(env))
    assert resultado["estado"] == "nao_localizada_sintetica"
    assert resultado["permite_consumir"] is False


def test_consulta_de_outra_chave_e_duplicacao_de_body(assinador):
    args, ctx, env, ret = _caso(assinador, "consulta")
    ret.find(C.NFE + "chNFe").text = "1" * 44
    assert _diagnosticar(args, ctx, etree.tostring(env))["estado"] == "resposta_incoerente"
    etree.SubElement(env, "{" + NS_SOAP12 + "}Body")
    assert _diagnosticar(args, ctx, etree.tostring(env))["estado"] == "resposta_incoerente"


def test_protocolo_rejeitado_e_data_de_captura_anterior(assinador):
    args, ctx, env, ret = _caso(assinador)
    ret.find(f"{C.NFE}protNFe/{C.NFE}infProt/{C.NFE}cStat").text = "539"
    resultado = _diagnosticar(args, ctx, etree.tostring(env))
    assert resultado["estado"] == "protocolo_nao_autorizador"
    assert resultado["permite_consumir"] is False
    with pytest.raises(ValueError, match="captura"):
        R.diagnosticar_retorno_sintetico(*args, bruto=etree.tostring(env), status_http=200,
                                       recebido_em=args[3]["criado_em"] - timedelta(seconds=1), **ctx)


def test_snapshot_e_certificado_esperados_nao_podem_mudar(assinador):
    args, ctx, env, _ = _caso(assinador)
    args[2]["snapshot_sha256"] = "b" * 64
    with pytest.raises(ValueError, match="Identidade"):
        _diagnosticar(args, ctx, etree.tostring(env))
    args[2]["snapshot_sha256"] = C._vinculo(args[0])
    args[2]["certificado_sha256"] = "a" * 64
    with pytest.raises(ValueError, match="Identidade"):
        _diagnosticar(args, ctx, etree.tostring(env))
