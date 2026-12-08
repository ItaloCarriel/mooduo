"""Ressalvas da Fiscal na revisão do PR #186 (NT 2026.005, etapa 1, PL_010i).

1. O pacote XSD é o do MOMENTO DA TRANSMISSÃO, no fuso da empresa (não o dhEmi nem ``date.today()`` do processo).
   Contingência transmitida depois valida no pacote da transmissão; se ele recusar, a nota fica pendente com motivo
   explícito, sem mexer no dhEmi nem no XML. Na janela de virada (22h de 13/12 a 2h de 14/12) valida nos dois.
2. A guarda do IBS/CBS da NFC-e pergunta o pacote de ``nfce``; a carga da matriz exige nfe e nfce com as mesmas
   vigências e níveis.

Nada aqui usa rede, certificado real ou SEFAZ: o "SOAP" é um dublê que falha se for chamado (ou simula queda).
"""

from __future__ import annotations

import datetime as dt
import inspect
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml
from lxml import etree

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import validator as V
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import matriz, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroSchema, ErroTransporte

from tests.qa_fiscal_helpers import assinador_qa, par_qa  # noqa: F401  (fixtures)
from tests.test_fiscal_pl010i import FUSO, MATRIZ_OFICIAL, P009, P010H, VESPERA, VIRADA, _matriz_tmp, _nota

MANAUS = ZoneInfo("America/Manaus")
SAO_PAULO = ZoneInfo("America/Sao_Paulo")
RAIZ = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _matriz_limpa(monkeypatch):
    monkeypatch.delenv("MOODUO_FISCAL_MATRIZ", raising=False)
    matriz._carregar.cache_clear()
    xsd._schema.cache_clear()
    yield
    matriz._carregar.cache_clear()


class SoapProibido:
    """Dublê: qualquer chamada à "SEFAZ" é falha do teste."""

    def chamar(self, *a, **k):
        raise AssertionError("tentou transmitir")


class SoapForaDoAr:
    """Dublê: simula a SEFAZ fora do ar DEPOIS da validação local (prova que a validação passou)."""

    def __init__(self):
        self.chamadas = 0

    def chamar(self, *a, **k):
        self.chamadas += 1
        raise ErroTransporte("sem conexão (dublê)", transitorio=True)


def _contingencia(assinador, emissao: dt.datetime, em) -> tuple[bytes, str, T.RepositorioMemoria]:
    nf = _nota(1, emissao, modelo=65)
    nf.tp_emis = 9
    nf.contingencia_em = emissao
    nf.contingencia_motivo = "SEFAZ indisponivel no momento da venda"
    repo = T.RepositorioMemoria()
    r = T.emitir_contingencia(nf, assinador, repo, em=em, csc="0" * 36, id_token="1",
                              url_qr="https://exemplo.invalid/qr", url_chave="https://exemplo.invalid/c")
    assert r.situacao == "contingencia"
    return r.xml_autorizado, r.chave, repo


# =========================================================================== item 1: momento da transmissão
def test_dia_de_usa_o_fuso_do_proprio_momento():
    instante = dt.datetime(2026, 12, 14, 3, 30, tzinfo=dt.timezone.utc)      # 23:30 de 13/12 em Manaus
    assert matriz.dia_de(instante.astimezone(MANAUS)) == VESPERA
    assert matriz.dia_de(instante.astimezone(SAO_PAULO)) == VIRADA          # 00:30 de 14/12 em São Paulo
    assert matriz.pacote_vigente("nfe", instante.astimezone(MANAUS)).id == "PL_010h"
    assert matriz.pacote_vigente("nfe", instante.astimezone(SAO_PAULO)).id == "PL_010i"
    assert matriz.dia_de(VIRADA) == VIRADA


def test_sem_data_usa_agora_do_matriz_e_nao_date_today(monkeypatch):
    monkeypatch.setattr(matriz, "agora", lambda fuso=None: dt.datetime(2026, 12, 14, 0, 1, tzinfo=fuso or MANAUS))
    assert matriz.pacote_vigente("nfce").id == "PL_010i"
    fonte = inspect.getsource(matriz)
    assert "date.today()" not in fonte.replace("nunca ``date.today()``", "")


def test_momento_transmissao_no_fuso_da_empresa(monkeypatch):
    from mooduo import clock

    monkeypatch.setattr(clock, "fuso", lambda env=None: SAO_PAULO if env == "empresa_sp" else MANAUS)
    instante = dt.datetime(2026, 12, 14, 3, 30, tzinfo=dt.timezone.utc)
    monkeypatch.setattr(matriz, "agora", lambda fuso=None: instante.astimezone(fuso or MANAUS))
    assert matriz.momento_transmissao("empresa_sp").tzinfo is SAO_PAULO
    assert matriz.pacote_vigente("nfe", matriz.momento_transmissao("empresa_sp")).id == "PL_010i"
    assert matriz.pacote_vigente("nfe", matriz.momento_transmissao("empresa_am")).id == "PL_010h"


@pytest.mark.parametrize("hora, minuto, dia, esperado", [
    (20, 59, VESPERA, None), (21, 0, VESPERA, "PL_010i"),        # 21:00 em Manaus = 22:00 de Brasília (rodada 2)
    (22, 0, VESPERA, "PL_010i"), (23, 59, VESPERA, "PL_010i"),
    (0, 0, VIRADA, "PL_010h"), (1, 59, VIRADA, "PL_010h"), (2, 0, VIRADA, None)])
def test_janela_de_virada(hora, minuto, dia, esperado):
    for doc in ("nfe", "nfce"):
        outro = matriz.pacote_da_janela(doc, dt.datetime.combine(dia, dt.time(hora, minuto), MANAUS))
        assert (outro.id if outro else None) == esperado
    assert matriz.pacote_da_janela("nfe", VESPERA) is None                # data sem hora: sem janela


def test_virada_13_12_23h59_transmitida_14_12_00h01_vale_o_pacote_da_transmissao(assinador_qa):
    """NFC-e em contingência às 23:59 de 13/12 (dhEmi), transmitida às 00:01 de 14/12 no fuso da empresa: valida no
    PL_010i (e também no PL_010h, por estar na janela), grava o PL_010i e só então tenta a rede. dhEmi intocado."""
    emissao = dt.datetime(2026, 12, 13, 23, 59, tzinfo=FUSO)
    xml, chave, repo = _contingencia(assinador_qa, emissao, em=emissao.astimezone(MANAUS))
    assert repo.docs[chave]["pacote_xsd"] == "PL_010h"                       # validado na criação (13/12)
    soap = SoapForaDoAr()
    with pytest.raises(ErroTransporte):
        T.autorizar_xml(xml, soap, repo, uf="RO", ambiente=2, modelo=65,
                        em=dt.datetime(2026, 12, 14, 0, 1, tzinfo=MANAUS))
    assert soap.chamadas == 1                                                # passou na validação local
    assert repo.docs[chave]["pacote_xsd"] == "PL_010i"                       # pacote da TRANSMISSÃO
    raiz = etree.fromstring(repo.docs[chave]["xml_assinado"])
    assert raiz.xpath("string(//*[local-name()='dhEmi'])").startswith("2026-12-13T23:59")


def test_janela_valida_nos_dois_pacotes(assinador_qa, monkeypatch):
    emissao = dt.datetime(2026, 12, 13, 23, 59, tzinfo=FUSO)
    xml, _chave, _repo = _contingencia(assinador_qa, emissao, em=emissao.astimezone(MANAUS))
    envi = T.montar_envio(etree.fromstring(xml), id_lote="1")
    vistos = []
    original = V.validar_envio

    def espiao(e, *, modelo=55, em=None, pacote=None):
        p = original(e, modelo=modelo, em=em, pacote=pacote)
        vistos.append(p.id)
        return p

    monkeypatch.setattr(V, "validar_envio", espiao)
    assert V.validar_transmissao(envi, modelo=65, em=dt.datetime(2026, 12, 14, 0, 1, tzinfo=MANAUS)).id == "PL_010i"
    assert vistos == ["PL_010i", "PL_010h"]
    vistos.clear()
    assert V.validar_transmissao(envi, modelo=65, em=dt.datetime(2026, 12, 14, 10, tzinfo=MANAUS)).id == "PL_010i"
    assert vistos == ["PL_010i"]                                             # fora da janela: um pacote só


def test_janela_recusa_no_outro_pacote_nao_transmite(assinador_qa, monkeypatch):
    emissao = dt.datetime(2026, 12, 13, 23, 59, tzinfo=FUSO)
    xml, chave, repo = _contingencia(assinador_qa, emissao, em=emissao.astimezone(MANAUS))
    original = V.validar_envio

    def recusa_pl010h(e, *, modelo=55, em=None, pacote=None):
        if pacote == "PL_010h":
            raise ErroSchema("XML recusado (dublê)", [(1, "elemento inesperado")])
        return original(e, modelo=modelo, em=em, pacote=pacote)

    monkeypatch.setattr(V, "validar_envio", recusa_pl010h)
    with pytest.raises(ErroSchema, match="Janela de virada PL_010i/PL_010h"):
        T.autorizar_xml(xml, SoapProibido(), repo, uf="RO", ambiente=2, modelo=65,
                        em=dt.datetime(2026, 12, 14, 0, 30, tzinfo=MANAUS))
    assert repo.docs[chave]["situacao"] == "contingencia"


def test_contingencia_recusada_na_transmissao_fica_pendente_com_erro(assinador_qa, monkeypatch):
    """Contingência de 13/12 transmitida em 15/12: se o pacote vigente recusar, nada vai à rede, a nota continua
    pendente (contingencia) com motivo explícito, e o XML e o dhEmi ficam exatamente como foram assinados."""
    emissao = dt.datetime(2026, 12, 13, 20, 0, tzinfo=FUSO)
    xml, chave, repo = _contingencia(assinador_qa, emissao, em=emissao.astimezone(MANAUS))
    original = V.validar_envio

    def recusa_pl010i(e, *, modelo=55, em=None, pacote=None):
        if (pacote or matriz.pacote_vigente("nfce", em).id) == "PL_010i":
            raise ErroSchema("XML recusado (dublê)", [(7, "campo obrigatório ausente")])
        return original(e, modelo=modelo, em=em, pacote=pacote)

    monkeypatch.setattr(V, "validar_envio", recusa_pl010i)
    with pytest.raises(ErroSchema, match="Pendente: o XML assinado não passou no pacote PL_010i"):
        T.autorizar_xml(xml, SoapProibido(), repo, uf="RO", ambiente=2, modelo=65,
                        em=dt.datetime(2026, 12, 15, 9, 0, tzinfo=MANAUS))
    doc = repo.docs[chave]
    assert doc["situacao"] == "contingencia"
    assert "PL_010i" in doc["motivo"] and "15/12/2026 09:00" in doc["motivo"] and "dhEmi" in doc["motivo"]
    assert doc["xml_assinado"] == xml                                        # não remontou
    assert doc["pacote_xsd"] == "PL_010h"                                    # não fingiu que validou
    assert repo.tentativas[-1]["etapa"] == "validacao"


def test_servico_passa_o_momento_da_transmissao():
    from mooduo.addons.mooduo_fiscal_br import servico as S

    fonte = inspect.getsource(S.emitir_nfe) + inspect.getsource(S.autorizar_contingencias)
    assert fonte.count("momento_transmissao(env)") == 2


def test_devolucao_usa_o_momento_e_nao_o_dhemi():
    from mooduo.addons.mooduo_fatura import nfe_devolucao as ND

    fonte = inspect.getsource(ND.preparar_rascunho)
    assert 'pacote_vigente("nfe", momento_transmissao(env))' in fonte and "nf.emissao.date()" not in fonte


# =========================================================================== item 2: NFC-e e datas iguais
def test_guarda_da_nfce_pergunta_o_pacote_de_nfce(monkeypatch):
    pedidos = []
    original = FT.pacote_vigente

    def espiao(doc, dia=None, **k):
        pedidos.append(doc)
        return original(doc, dia, **k)

    monkeypatch.setattr(FT, "pacote_vigente", espiao)
    assert FT.ibscbs_obrigatorio(3, VIRADA, "nfce") is True
    assert FT.ibscbs_obrigatorio(3, VIRADA) is True
    assert pedidos == ["nfce", "nfe"]
    with pytest.raises(ErroConfiguracao, match="nfe/nfce"):
        FT.ibscbs_obrigatorio(3, VIRADA, "cte")
    assert '"nfce" if int(modelo) == 65 else "nfe"' in inspect.getsource(FT._montar)


def test_matriz_oficial_tem_nfe_e_nfce_iguais():
    linha = {d: [(p.vigencia_inicio, p.vigencia_fim, p.nivel_rtc) for p in matriz.pacotes(d)] for d in ("nfe", "nfce")}
    assert linha["nfe"] == linha["nfce"]


@pytest.mark.parametrize("nfce", [
    [P009, {**P010H, "vigencia_fim": "2026-12-14"}, {"id": "PL_010i", "vigencia_inicio": "2026-12-15", "nivel_rtc": 2}],
    [P009, P010H],
    [P009, {**P010H, "vigencia_fim": "2026-12-13"}, {"id": "PL_010i", "vigencia_inicio": "2026-12-14", "nivel_rtc": 3}],
])
def test_nfe_e_nfce_com_vigencias_diferentes_e_erro_na_carga(tmp_path, monkeypatch, nfce):
    nfe = [P009, {**P010H, "vigencia_fim": "2026-12-13"}, {"id": "PL_010i", "vigencia_inicio": "2026-12-14", "nivel_rtc": 2}]
    _matriz_tmp(tmp_path, monkeypatch, nfe, nfce)
    with pytest.raises(ErroConfiguracao, match="nfe e nfce com vigências diferentes"):
        matriz.pacote_vigente("nfe", VIRADA)


def test_nfe_e_nfce_iguais_carregam(tmp_path, monkeypatch):
    nfe = [P009, {**P010H, "vigencia_fim": "2026-12-13"}, {"id": "PL_010i", "vigencia_inicio": "2026-12-14", "nivel_rtc": 2}]
    _matriz_tmp(tmp_path, monkeypatch, nfe, [dict(p) for p in nfe])
    assert matriz.pacote_vigente("nfce", VIRADA).id == "PL_010i"


# =========================================================================== itens 3 e 4: textos
def test_comentario_da_matriz_fala_em_transmissao():
    for nome in ("matriz_versoes.yaml", "matriz_versoes_pl010h.yaml"):
        texto = (matriz.PASTA_CONFIG / nome).read_text(encoding="utf-8")
        assert "vale para quem EMITE" not in texto and "vale para a transmissão/validação" in texto
    yaml.safe_load(MATRIZ_OFICIAL.read_text(encoding="utf-8"))


def test_doc_registra_regra_e_pendencia_e211120():
    texto = (RAIZ / "docs" / "fiscal" / "ETAPA1_PL010I.md").read_text(encoding="utf-8")
    assert "momento da transmissão" in texto and "e211120" in texto and "janela de virada" in texto.lower()
