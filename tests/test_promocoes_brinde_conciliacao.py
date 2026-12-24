"""Documentos e protocolos exclusivamente sintéticos, sem comunicação externa.

O retorno local JAMAIS autoriza consumo de estoque; estas fixtures não
representam uma autorização da SEFAZ nem são gravadas em produção.
"""
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from lxml import etree

from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_nfe as N
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, matriz
from tests.test_fiscal_nfe import assinador as assinador
from tests.test_promocoes_brinde_nfe import EMISSAO, _caso


def _fixture(assinador, *, ambiente=2, alteracao=None, empresa_uuid=False):
    linhas, kw = _caso()
    if empresa_uuid:
        kw["empresa"] = str(uuid4())
        linhas[0]["fiscal"]["aprovacao"]["minuta"]["empresa"] = kw["empresa"]
    uso = {"id": uuid4(), "company_id": kw["empresa"], "estado": "reservado", "impressao": "a" * 64,
           "snapshot": {"brindes": linhas}, "reservado_em": EMISSAO - timedelta(seconds=1)}
    item, natureza, _ = N._item(linhas[0], empresa=kw["empresa"], emitente=kw["emitente"],
                                 destino=kw["destino"], dia=EMISSAO.date())
    # A NF-e de teste é montada com valores fictícios e uma chave diferente
    # da prévia, assinada por certificado efêmero. NÃO há cliente SOAP.
    nf = B.NotaFiscal(emitente=kw["emitente"], destinatario=kw["destinatario"], itens=[item],
                      pagamentos=[B.Pagamento("90", Decimal(0))], numero=101, serie=1,
                      codigo_numerico=98765432, modelo=55, ambiente=ambiente, emissao=EMISSAO,
                      natureza=natureza, tp_nf=1, fin_nfe=1, id_dest=1, ind_final=1, ind_pres=0,
                      modalidade_frete=9, informacao_complementar=C._informacao(uso), fuso=EMISSAO.tzinfo)
    if alteracao:
        alteracao(nf)
    xml, chave = B.montar(nf)
    p = matriz.pacote_vigente("nfe", EMISSAO)
    assinatura.assinar(xml, id_referencia="NFe" + chave, assinador=assinador, algoritmo=p.algoritmo_assinatura)
    digest = xml.findtext(f"{C.DS}Signature/{C.DS}SignedInfo/{C.DS}Reference/{C.DS}DigestValue")
    recebido = EMISSAO + timedelta(seconds=2)
    proc = etree.Element(C.NFE + "nfeProc", nsmap={None: B.NS}, versao="4.00")
    proc.append(deepcopy(xml))
    protocolo = "111260000000001"
    prot = etree.SubElement(proc, C.NFE + "protNFe", versao="4.00")
    inf = etree.SubElement(prot, C.NFE + "infProt")
    for k, v in (("tpAmb", ambiente), ("verAplic", "FIXTURE"), ("chNFe", chave),
                 ("dhRecbto", recebido.isoformat()), ("nProt", protocolo), ("digVal", digest),
                 ("cStat", 100), ("xMotivo", "PROTOCOLO SINTETICO SEM VALOR FISCAL")):
        etree.SubElement(inf, C.NFE + k).text = str(v)
    reg = {"id": uuid4(), "company_id": uso["company_id"], "origem_modelo": C._ORIGEM,
           "origem_id": uso["id"], "documento": "nfe", "modelo": 55, "ambiente": ambiente,
           "tp_emis": 1, "situacao": "autorizada", "cstat": 100, "data_cancelamento": None,
           "chave": chave, "protocolo": protocolo, "pacote_xsd": p.id, "serie": nf.serie, "numero": nf.numero,
           "xml_assinado": etree.tostring(xml, encoding="unicode"),
           "xml_autorizado": etree.tostring(proc, encoding="unicode")}
    contexto = dict(ambiente=ambiente, emitente=kw["emitente"], destinatario=kw["destinatario"],
                    destino=kw["destino"], agora=EMISSAO + timedelta(seconds=5))
    return uso, reg, contexto


@pytest.mark.parametrize("ambiente", [1, 2])
def test_coerencia_local_nunca_libera_hold(assinador, ambiente):
    uso, reg, kw = _fixture(assinador, ambiente=ambiente)
    resp = C._conferir(uso, reg, **kw)
    assert resp["estado"] == "coerente_localmente" and resp["ambiente"] == ambiente
    assert resp["permite_consumir"] is False
    assert len(resp["sha256_xml"]) == 64 and len(resp["vinculo"]) == 64
    assert uso["estado"] == "reservado"
    assert reg["chave"] not in repr(resp)


@pytest.mark.parametrize("campo,valor", [
    ("company_id", "outra"), ("origem_id", "outro"), ("origem_modelo", "venda.pedido"),
    ("ambiente", 1), ("situacao", "cancelada"), ("cstat", 110), ("data_cancelamento", EMISSAO),
    ("modelo", 65), ("tp_emis", 9), ("protocolo", ""), ("pacote_xsd", ""),
])
def test_rejeita_registro_incompativel(assinador, campo, valor):
    uso, reg, kw = _fixture(assinador)
    reg[campo] = valor
    with pytest.raises(ValueError, match="Registro fiscal"):
        C._conferir(uso, reg, **kw)


@pytest.mark.parametrize("mutacao,erro", [
    ("valor", "Itens ou tributos|total diverge"),
    ("pagamento", "pag diverge"),
    ("destino", "dest diverge"),
    ("vinculo", "infAdic diverge"),
    ("ficticio", "de prévia"),
    ("cfop", "Itens ou tributos"),
    ("quantidade", "Itens ou tributos|total diverge"),
])
def test_xml_assinado_valido_mas_operacao_divergente(assinador, mutacao, erro):
    def alterar(nf):
        if mutacao == "valor":
            nf.itens[0].valor_unitario = Decimal("9")
        elif mutacao == "pagamento":
            nf.pagamentos = [B.Pagamento("01", Decimal("24.62"))]
        elif mutacao == "destino":
            nf.destinatario = deepcopy(nf.destinatario)
            nf.destinatario.documento = "12345678909"
        elif mutacao == "vinculo":
            nf.informacao_complementar = "SEM VINCULO"
        elif mutacao == "ficticio":
            nf.serie, nf.numero, nf.codigo_numerico = 999, 1, 12345678
        elif mutacao == "cfop":
            nf.itens[0].cfop = "5102"
        else:
            nf.itens[0].quantidade = Decimal("2")
    uso, reg, kw = _fixture(assinador, alteracao=alterar)
    with pytest.raises(ValueError, match=erro):
        C._conferir(uso, reg, **kw)


@pytest.mark.parametrize("campo", ["cStat", "chNFe", "nProt", "tpAmb", "digVal"])
def test_protocolo_mutado_nao_prova_autorizacao(assinador, campo):
    uso, reg, kw = _fixture(assinador)
    xml = etree.fromstring(reg["xml_autorizado"].encode())
    xml.find(f"{C.NFE}protNFe/{C.NFE}infProt/{C.NFE}{campo}").text = "0"
    reg["xml_autorizado"] = etree.tostring(xml, encoding="unicode")
    with pytest.raises(ValueError, match="Protocolo fiscal|Digest de autorização"):
        C._conferir(uso, reg, **kw)


def test_xml_separado_divergente_alterado_ou_dtd_rejeitado(assinador):
    uso, reg, kw = _fixture(assinador)
    xml = etree.fromstring(reg["xml_assinado"].encode())
    xml.find(f".//{C.NFE}cProd").text = "OUTRO"
    reg["xml_assinado"] = etree.tostring(xml, encoding="unicode")
    with pytest.raises(ValueError, match="XML assinado diverge"):
        C._conferir(uso, reg, **kw)
    reg["xml_assinado"] = "<!DOCTYPE NFe [<!ENTITY x 'unsafe'>]><NFe xmlns='" + B.NS + "'>&x;</NFe>"
    with pytest.raises(ValueError, match="fora do formato"):
        C._conferir(uso, reg, **kw)


def test_assinatura_corrompida_em_ambas_copias_rejeitada(assinador):
    uso, reg, kw = _fixture(assinador)
    for nome in ("xml_assinado", "xml_autorizado"):
        xml = etree.fromstring(reg[nome].encode())
        sig = xml.find(f".//{C.DS}SignatureValue")
        sig.text = ("A" if sig.text[0] != "A" else "B") + sig.text[1:]
        reg[nome] = etree.tostring(xml, encoding="unicode")
    with pytest.raises(ValueError, match="Assinatura da NF-e"):
        C._conferir(uso, reg, **kw)


def test_snapshot_divergente_impede_adocao_do_mesmo_xml(assinador):
    uso, reg, kw = _fixture(assinador)
    uso["impressao"] = "b" * 64
    with pytest.raises(ValueError, match="infAdic diverge"):
        C._conferir(uso, reg, **kw)
