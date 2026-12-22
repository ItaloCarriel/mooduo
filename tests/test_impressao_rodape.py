"""Rodapé de impressão: fonte única do relógio, versão e domínio."""
import datetime as dt
import re
from types import SimpleNamespace as NS

import pytest

from mooduo import __version__, clock
from mooduo.addons.mooduo_dfe import impressao as P, servico as S
from mooduo.addons.mooduo_pos_base import impressao as POS
from tests.test_impressao_transporte_paginacao import _xml_cte, _xml_mdfe
from tests.test_qa_dfe_impressao import _nfe, _nfce, _texto_pdf


@pytest.fixture(autouse=True)
def instante(monkeypatch):
    monkeypatch.setenv("TZ", "America/Manaus")
    monkeypatch.setattr(clock, "now", lambda: dt.datetime(2026, 12, 22, 14, 35, tzinfo=dt.timezone.utc))


def verificar(pdf):
    paginas = len(re.findall(rb"/Type /Page\b", pdf))
    texto = _texto_pdf(pdf)
    assert paginas
    for trecho in ("Impresso em 22/12/2026", "10:35", "mooduo.com.br", f"Mooduo v{__version__}"):
        assert texto.count(trecho) == paginas
    return paginas


@pytest.mark.parametrize("tipo,xml", [
    ("nfe", _nfe(n_item=120)),
    ("nfce", _nfce(itens=300)),
    ("cte", _xml_cte(300)),
    ("mdfe", _xml_mdfe(300)),
])
def test_rodape_em_todas_as_folhas(tipo, xml):
    assert verificar(P.gerar(tipo, xml)) > 1


@pytest.mark.parametrize("formato", ["simplificado", "informe", "etiqueta"])
def test_formatos_secundarios(formato):
    verificar(P.gerar_formato(_nfe(n_item=10), formato))


def test_duas_vias_nfce():
    xml = _nfce().replace("<tpAmb>1</tpAmb>", "<tpAmb>1</tpAmb><tpEmis>9</tpEmis>")
    assert verificar(P.gerar("nfce", xml, situacao="contingencia")) == 2


@pytest.mark.parametrize("tipo", P.EMITIDOS_IMPRIMIVEIS)
def test_pdf_recebido_regerado_sem_permissao_de_escrita(monkeypatch, tipo):
    doc = NS(tipo=tipo, chave="chave", nsu="1", situacao="autorizada", xml="xml",
             pdf=b"antigo", write=lambda *a: pytest.fail("não pode alterar"))
    class Env(dict):
        acesso = NS(pode=lambda *a: False)
    env = Env({"dfe.documento": NS(browse=lambda *a: doc)})
    monkeypatch.setattr(P, "gerar", lambda *a, **k: b"novo")
    assert S.pdf_do_documento(env, "recebido")[0] == b"novo"


@pytest.mark.parametrize("colunas", [32, 48, 80])
def test_cupom_termico_tem_rodape(colunas):
    xml = _nfce().replace("<tpAmb>1</tpAmb>", "<mod>65</mod><tpAmb>1</tpAmb>")
    doc = NS(situacao="autorizada", protocolo="135260000000009", ambiente=1)
    texto = POS._via_nfce(None, None, doc, xml, colunas, False)
    assert "Impresso em 22/12/2026" in texto
    assert "10:35" in texto and "mooduo.com.br" in texto and f"Mooduo v{__version__}" in texto
    assert all(len(l) <= colunas for l in texto.splitlines())
