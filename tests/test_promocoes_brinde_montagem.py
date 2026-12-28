"""Montagem determinística sem comunicação; certificado exclusivamente efêmero."""
from datetime import timedelta
from uuid import uuid4

import pytest
from lxml import etree

from mooduo.addons.mooduo_entrada import promocoes_brinde_conciliacao as C
from mooduo.addons.mooduo_entrada import promocoes_brinde_montagem as M
from mooduo.addons.mooduo_entrada import promocoes_brinde_nfe as N
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import assinatura, matriz, xsd
from tests.test_fiscal_nfe import assinador as assinador
from tests.test_promocoes_brinde_nfe import EMISSAO, _caso


@pytest.mark.parametrize("crt", [1, 3])
def test_montagem_reservada_deterministica_e_previa_intacta(crt, assinador):
    linhas, kw = _caso(crt)
    uso = {"id": uuid4(), "company_id": kw["empresa"], "estado": "reservado",
           "impressao": "a"*64, "snapshot": {"brindes": linhas},
           "reservado_em": EMISSAO - timedelta(seconds=1)}
    identidade = (1, 101, 87654321, C._informacao(uso))
    xml, chave = N._montar(linhas, **kw, identidade_reservada=identidade)
    outro, chave2 = N._montar(linhas, **kw, identidade_reservada=identidade)
    assert chave2 == chave and etree.tostring(outro) == etree.tostring(xml)
    assert not xsd.tem_assinatura(xml)
    assert C._texto(C._um(C._um(xml, "infNFe"), "ide"), "nNF") == "101"
    sha = M.hash_conteudo(xml)
    assinatura.assinar(xml, id_referencia="NFe"+chave, assinador=assinador,
                       algoritmo=matriz.pacote_vigente("nfe", EMISSAO).algoritmo_assinatura)
    assert M.hash_conteudo(xml) == sha
    assert xsd.validar(xml, "nfe", "nfe", em=EMISSAO.date()).documento == "nfe"
    previa, outra_chave = N._montar(linhas, **kw)
    assert outra_chave != chave and not xsd.tem_assinatura(previa)
    assert C._texto(C._um(C._um(previa, "infNFe"), "infAdic"), "infCpl").startswith("PREVIA")
    assert M.hash_conteudo(previa) != sha


@pytest.mark.parametrize("identidade", [
    (999, 1, 12345678, "MOODUO-BRINDE-V1 X"),
    (0, 101, 87654321, "MOODUO-BRINDE-V1 X"),
    (1, 0, 87654321, "MOODUO-BRINDE-V1 X"),
    (1, 101, 87654321, "PREVIA"),
])
def test_montagem_recusa_identidade_invalida(identidade):
    linhas, kw = _caso()
    with pytest.raises(ValueError, match="Identidade reservada"):
        N._montar(linhas, **kw, identidade_reservada=identidade)
