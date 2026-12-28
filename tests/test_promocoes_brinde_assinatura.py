"""Assinatura interna em memória com certificado efêmero, sem rede."""
import hashlib
from datetime import timedelta
from uuid import uuid4

import pytest
from lxml import etree

from mooduo.addons.mooduo_entrada import promocoes_brinde_assinatura as A
from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_intencao as I
from mooduo.addons.mooduo_entrada import promocoes_brinde_montagem as M
from mooduo.addons.mooduo_entrada import promocoes_brinde_nfe as N
from tests.test_fiscal_nfe import assinador as assinador
from tests.test_promocoes_brinde_nfe import EMISSAO, _caso


def _montagem():
    linhas, kw = _caso()
    uso = {"id": uuid4(), "company_id": kw["empresa"], "estado": "reservado",
           "impressao": "a"*64, "snapshot": {"brindes": linhas},
           "reservado_em": EMISSAO - timedelta(seconds=1)}
    xml, chave = N._montar(linhas, **kw, identidade_reservada=(1, 101, 87654321, C._informacao(uso)))
    return uso, xml, chave, kw


def test_assina_montagem_congelada_sem_cobranca_ou_autorizacao(assinador):
    uso, xml, chave, kw = _montagem()
    sha = M.hash_conteudo(xml)
    cert = hashlib.sha256(assinador.certificado_der).hexdigest()
    bruto = A._assinar_montagem(xml, chave, assinador=assinador, agora=EMISSAO,
                                 certificado_sha256=cert)
    assert M.hash_conteudo(etree.fromstring(bruto)) == sha
    identidade = I.identidade(uso, bruto, certificado_der=assinador.certificado_der, ambiente=2,
                               emitente=kw["emitente"], destinatario=kw["destinatario"],
                               destino=kw["destino"], agora=EMISSAO)
    assert identidade["xml_sha256"] == hashlib.sha256(bruto).hexdigest()
    assert identidade["chave"] == chave
    assert "protocolo" not in identidade
    with pytest.raises(ValueError, match="Somente montagem"):
        A._assinar_montagem(xml, chave, assinador=assinador, agora=EMISSAO, certificado_sha256=cert)


@pytest.mark.parametrize("caso", ["previa", "producao", "certificado", "chave", "futuro"])
def test_assinatura_recusa_montagem_incompativel(assinador, caso):
    _, xml, chave, _ = _montagem()
    cert = hashlib.sha256(assinador.certificado_der).hexdigest()
    agora = EMISSAO
    if caso == "previa":
        linhas, kw = _caso()
        xml, chave = N._montar(linhas, **kw)
    elif caso == "producao":
        C._um(C._um(C._um(xml, "infNFe"), "ide"), "tpAmb").text = "1"
    elif caso == "certificado":
        cert = "0"*64
    elif caso == "chave":
        chave = "0"*44
    else:
        agora = EMISSAO - timedelta(seconds=1)
    with pytest.raises(ValueError, match="Somente montagem|Certificado diverge|Data ou pacote"):
        A._assinar_montagem(xml, chave, assinador=assinador, agora=agora, certificado_sha256=cert)
