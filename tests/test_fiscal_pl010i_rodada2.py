"""Rodada 2 da revisão da Fiscal (PR #197): ajustes recomendados, nenhum obrigatório para 14/12.

A. ``janela_estrita`` por virada na matriz: com a marca, recusa no outro pacote dentro da janela bloqueia; sem ela,
   vira aviso registrado (tentativa ``aviso_virada``) e a nota segue no pacote vigente.
B. Checagem da matriz e dos XSD no build/deploy (``emissor/checagem.py``, ``mooduo checar-fiscal``); erro de
   vigência divergente em nfe/nfce não derruba CT-e, MDF-e nem NFS-e.
C. Janela calculada também no horário de Brasília (SEFAZ): empresa em UTC-5 (AC) não fica na borda.
Baixa. Emissão normal recusada na janela grava o motivo e a tentativa.

Nada aqui usa rede, certificado real ou SEFAZ (dublês de SOAP).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml
from lxml import etree

from mooduo.addons.mooduo_fiscal_br.emissor import checagem
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import validator as V
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import matriz, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao, ErroJanelaVirada, ErroSchema, ErroTransporte

from tests.qa_fiscal_helpers import assinador_qa, par_qa  # noqa: F401  (fixtures)
from tests.test_fiscal_pl010i import FUSO, MATRIZ_OFICIAL, P009, P010H, VESPERA, VIRADA, _matriz_tmp, _nota, _usar_matriz
from tests.test_fiscal_pl010i_ressalvas import SoapForaDoAr, SoapProibido, _contingencia

MANAUS = ZoneInfo("America/Manaus")
RIO_BRANCO = ZoneInfo("America/Rio_Branco")       # AC, UTC-5
NORONHA = ZoneInfo("America/Noronha")             # UTC-2
RAIZ = Path(__file__).resolve().parent.parent
P010I = {"id": "PL_010i", "vigencia_inicio": "2026-12-14", "nivel_rtc": 2}
P010H_ATE_13 = {**P010H, "vigencia_fim": "2026-12-13"}


@pytest.fixture(autouse=True)
def _matriz_limpa(monkeypatch):
    monkeypatch.delenv("MOODUO_FISCAL_MATRIZ", raising=False)
    matriz._carregar.cache_clear()
    xsd._schema.cache_clear()
    yield
    matriz._carregar.cache_clear()


def _recusa(pacote_recusado: str, monkeypatch):
    original = V.validar_envio

    def falso(e, *, modelo=55, em=None, pacote=None):
        if (pacote or matriz.pacote_vigente("nfce" if modelo == 65 else "nfe", em).id) == pacote_recusado:
            raise ErroSchema("XML recusado (dublê)", [(3, "elemento inesperado")])
        return original(e, modelo=modelo, em=em, pacote=pacote)

    monkeypatch.setattr(V, "validar_envio", falso)


def _matriz_oficial_alterada(tmp_path, monkeypatch, alterar) -> Path:
    bruto = yaml.safe_load(MATRIZ_OFICIAL.read_text(encoding="utf-8"))
    alterar(bruto["documentos"])
    caminho = tmp_path / "matriz_alterada.yaml"
    caminho.write_text(yaml.safe_dump(bruto, allow_unicode=True), encoding="utf-8")
    _usar_matriz(monkeypatch, caminho)
    return caminho


# =========================================================================== A: janela estrita por virada
def test_pl010i_tem_janela_estrita_e_os_demais_nao():
    for doc in ("nfe", "nfce"):
        marcas = {p.id: p.janela_estrita for p in matriz.pacotes(doc)}
        assert marcas == {"PL_009g": False, "PL_010h": False, "PL_010i": True}
        j = matriz.janela_virada(doc, dt.datetime(2026, 12, 14, 0, 30, tzinfo=MANAUS))
        assert j.estrita and j.novo.id == "PL_010i" and j.outro.id == "PL_010h" and j.vigente.id == "PL_010i"


def test_virada_estrita_recusa_no_outro_bloqueia(assinador_qa, monkeypatch):
    xml, chave, repo = _contingencia(assinador_qa, dt.datetime(2026, 12, 13, 23, 50, tzinfo=FUSO),
                                     em=dt.datetime(2026, 12, 13, 23, 50, tzinfo=MANAUS))
    _recusa("PL_010h", monkeypatch)
    with pytest.raises(ErroJanelaVirada, match="Virada estrita: não foi transmitido"):
        T.autorizar_xml(xml, SoapProibido(), repo, uf="RO", ambiente=2, modelo=65,
                        em=dt.datetime(2026, 12, 14, 0, 30, tzinfo=MANAUS))
    assert repo.docs[chave]["situacao"] == "contingencia"
    assert repo.tentativas[-1]["etapa"] == "validacao"


def test_virada_nao_estrita_recusa_no_outro_vira_aviso_registrado(tmp_path, monkeypatch, assinador_qa):
    _matriz_tmp(tmp_path, monkeypatch, [P009, P010H_ATE_13, P010I])            # sem janela_estrita
    assert matriz.janela_virada("nfce", dt.datetime(2026, 12, 14, 0, 30, tzinfo=MANAUS)).estrita is False
    xml, chave, repo = _contingencia(assinador_qa, dt.datetime(2026, 12, 13, 23, 50, tzinfo=FUSO),
                                     em=dt.datetime(2026, 12, 13, 23, 50, tzinfo=MANAUS))
    _recusa("PL_010h", monkeypatch)
    soap = SoapForaDoAr()
    with pytest.raises(ErroTransporte):                                         # passou da validação: foi à "rede"
        T.autorizar_xml(xml, soap, repo, uf="RO", ambiente=2, modelo=65,
                        em=dt.datetime(2026, 12, 14, 0, 30, tzinfo=MANAUS))
    assert soap.chamadas == 1
    assert repo.docs[chave]["pacote_xsd"] == "PL_010i"
    avisos = [t for t in repo.tentativas if t["etapa"] == "aviso_virada"]
    assert len(avisos) == 1 and "Virada não estrita" in avisos[0]["motivo"] and "PL_010h" in avisos[0]["motivo"]


def test_validar_transmissao_devolve_os_avisos(tmp_path, monkeypatch, assinador_qa):
    _matriz_tmp(tmp_path, monkeypatch, [P009, P010H_ATE_13, P010I])
    xml, _chave, _repo = _contingencia(assinador_qa, dt.datetime(2026, 12, 13, 23, 50, tzinfo=FUSO),
                                       em=dt.datetime(2026, 12, 13, 23, 50, tzinfo=MANAUS))
    envi = T.montar_envio(etree.fromstring(xml), id_lote="1")
    _recusa("PL_010i", monkeypatch)
    avisos: list[str] = []
    p = V.validar_transmissao(envi, modelo=65, em=dt.datetime(2026, 12, 13, 23, 0, tzinfo=MANAUS), avisos=avisos)
    assert p.id == "PL_010h" and len(avisos) == 1 and "não no PL_010i" in avisos[0]
    with pytest.raises(ErroSchema):                       # o VIGENTE recusar continua bloqueando, estrita ou não
        V.validar_transmissao(envi, modelo=65, em=dt.datetime(2026, 12, 14, 0, 30, tzinfo=MANAUS))


@pytest.mark.parametrize("valor", ["sim", 1, "true"])
def test_janela_estrita_invalida_e_erro_na_carga(tmp_path, monkeypatch, valor):
    _matriz_tmp(tmp_path, monkeypatch, [P009, P010H_ATE_13, {**P010I, "janela_estrita": valor}])
    with pytest.raises(ErroConfiguracao, match="janela_estrita"):
        matriz.pacote_vigente("nfe", VIRADA)


def test_janela_estrita_diferente_em_nfe_e_nfce_e_erro(tmp_path, monkeypatch):
    _matriz_tmp(tmp_path, monkeypatch, [P009, P010H_ATE_13, {**P010I, "janela_estrita": True}],
                [P009, P010H_ATE_13, P010I])
    with pytest.raises(ErroConfiguracao, match="nfe e nfce com vigências diferentes"):
        matriz.pacote_vigente("nfce", VIRADA)


# =========================================================================== B: raio do erro e checagem no deploy
def test_erro_em_nfe_nfce_nao_derruba_cte_mdfe_nfse(tmp_path, monkeypatch):
    def divergir(docs):
        for p in docs["nfce"]["pacotes"]:
            if p["id"] == "PL_010i":
                p["vigencia_inicio"] = "2026-12-15"
            if p["id"] == "PL_010h":
                p["vigencia_fim"] = "2026-12-14"

    _matriz_oficial_alterada(tmp_path, monkeypatch, divergir)
    for doc in ("nfe", "nfce"):
        with pytest.raises(ErroConfiguracao, match="nfe e nfce com vigências diferentes"):
            matriz.pacote_vigente(doc, VIRADA)
    for doc in ("cte", "mdfe", "nfse_nacional"):
        assert matriz.pacote_vigente(doc, VIRADA).documento == doc
    assert set(matriz.erros_de_carga()) == {"nfe", "nfce"}
    problemas, _ = checagem.checar(hoje=VESPERA)
    assert problemas and all(p.startswith(("nfe:", "nfce:")) for p in problemas)
    assert checagem.main([]) == 1


def test_nivel_ausente_bloqueia_os_dois_e_so_eles(tmp_path, monkeypatch):
    def sem_nivel(docs):
        docs["nfe"]["pacotes"][-1].pop("nivel_rtc")

    _matriz_oficial_alterada(tmp_path, monkeypatch, sem_nivel)
    with pytest.raises(ErroConfiguracao, match="nfe/PL_010i sem 'nivel_rtc'"):
        matriz.pacote_vigente("nfce", VIRADA)
    assert matriz.pacote_vigente("cte", VIRADA)


def test_erro_em_outro_documento_continua_derrubando_a_carga(tmp_path, monkeypatch):
    def quebrar(docs):
        docs["cte"].pop("namespace")

    _matriz_oficial_alterada(tmp_path, monkeypatch, quebrar)
    with pytest.raises(ErroConfiguracao, match="cte com estrutura inválida .*namespace"):   # rodada 3: nunca KeyError
        matriz.pacote_vigente("nfe", VIRADA)


def test_checagem_da_matriz_oficial_passa(capsys):
    problemas, resumo = checagem.checar(hoje=VESPERA)
    assert problemas == []
    assert "nfe: PL_010h vigente em 13/12/2026" in resumo
    assert checagem.main([]) == 0
    assert "fiscal ok" in capsys.readouterr().out


def test_checagem_pega_lacuna_nos_proximos_dias(tmp_path, monkeypatch):
    _matriz_tmp(tmp_path, monkeypatch, [P009, P010H_ATE_13], [P009, P010H_ATE_13])     # rollback pela metade
    problemas, _ = checagem.checar(hoje=dt.date(2026, 12, 10))
    assert any("nenhum pacote vigente em 14/12/2026" in p for p in problemas)


def test_checagem_pega_xsd_ausente(monkeypatch, tmp_path):
    monkeypatch.setattr(matriz, "PASTA_XSD", tmp_path)                 # pasta vazia: nenhum XSD
    problemas, _ = checagem.checar(hoje=VESPERA)
    assert any(p.startswith("XSD oficial ausente: nfe/PL_010i/") for p in problemas)


def test_cli_checar_fiscal_e_build():
    from mooduo import cli

    assert cli.main(["checar-fiscal"]) == 0
    docker = (RAIZ / "Dockerfile").read_text(encoding="utf-8")
    assert "python -m mooduo.addons.mooduo_fiscal_br.emissor.checagem" in docker


def test_matriz_invalida_na_partida_so_vai_para_o_log(tmp_path, monkeypatch, caplog):
    from mooduo import cli

    _matriz_tmp(tmp_path, monkeypatch, [P009, P010H_ATE_13, P010I], [P009, P010H])
    with caplog.at_level("ERROR", logger="mooduo.fiscal"):
        assert cli.avisar_fiscal_na_partida() is False                 # não levanta: o servidor sobe
    assert "checar-fiscal" in caplog.text and "nfce" in caplog.text


# =========================================================================== C: janela também no horário de Brasília
@pytest.mark.parametrize("fuso, dia, hora, minuto, esperado, fuso_janela", [
    (RIO_BRANCO, VESPERA, 19, 59, None, None),                          # 21:59 BRT
    (RIO_BRANCO, VESPERA, 20, 0, "PL_010i", "America/Sao_Paulo"),       # 22:00 BRT
    (RIO_BRANCO, VESPERA, 21, 59, "PL_010i", "America/Sao_Paulo"),      # 23:59 BRT; a janela local ainda não abriu
    (RIO_BRANCO, VESPERA, 22, 0, "PL_010i", "America/Rio_Branco"),      # 00:00 BRT de 14/12 = 22:00 no AC (borda)
    (RIO_BRANCO, VESPERA, 23, 59, "PL_010i", "America/Rio_Branco"),     # janela local
    (RIO_BRANCO, VIRADA, 1, 59, "PL_010h", "America/Rio_Branco"),
    (RIO_BRANCO, VIRADA, 2, 0, None, None),
    (MANAUS, VESPERA, 20, 59, None, None),
    (MANAUS, VESPERA, 21, 0, "PL_010i", "America/Sao_Paulo"),
    (NORONHA, VIRADA, 2, 30, "PL_010h", "America/Sao_Paulo"),           # 01:30 BRT
    (NORONHA, VIRADA, 3, 0, None, None),
])
def test_janela_no_fuso_da_empresa_ou_de_brasilia(fuso, dia, hora, minuto, esperado, fuso_janela):
    j = matriz.janela_virada("nfce", dt.datetime.combine(dia, dt.time(hora, minuto), fuso))
    assert (j.outro.id if j else None) == esperado
    assert (j.fuso if j else None) == fuso_janela


def test_acre_na_meia_noite_de_brasilia_valida_nos_dois(assinador_qa, monkeypatch):
    """AC às 22:00 de 13/12 (00:00 BRT de 14/12): vale o PL_010h (data local) e também é conferido no PL_010i."""
    xml, _chave, _repo = _contingencia(assinador_qa, dt.datetime(2026, 12, 13, 21, 0, tzinfo=FUSO),
                                       em=dt.datetime(2026, 12, 13, 21, 0, tzinfo=MANAUS))
    envi = T.montar_envio(etree.fromstring(xml), id_lote="1")
    vistos = []
    original = V.validar_envio

    def espiao(e, *, modelo=55, em=None, pacote=None):
        p = original(e, modelo=modelo, em=em, pacote=pacote)
        vistos.append(p.id)
        return p

    monkeypatch.setattr(V, "validar_envio", espiao)
    assert V.validar_transmissao(envi, modelo=65, em=dt.datetime(2026, 12, 13, 22, 0, tzinfo=RIO_BRANCO)).id == "PL_010h"
    assert vistos == ["PL_010h", "PL_010i"]


# =========================================================================== baixa: emissão normal recusada na janela
def test_emissao_normal_recusada_na_janela_grava_motivo_e_tentativa(assinador_qa, monkeypatch):
    nf = _nota(1, dt.datetime(2026, 12, 14, 0, 30, tzinfo=FUSO))
    repo = T.RepositorioMemoria()
    _recusa("PL_010h", monkeypatch)
    with pytest.raises(ErroJanelaVirada):
        T.emitir(nf, assinador_qa, SoapProibido(), repo, em=dt.datetime(2026, 12, 14, 0, 30, tzinfo=MANAUS))
    (chave, doc), = repo.docs.items()
    assert doc["situacao"] == "rejeitada" and doc["cstat"] == 0
    assert "não enviada à SEFAZ" in doc["motivo"] and "14/12/2026 00:30" in doc["motivo"]
    assert doc["pacote_xsd"] == "PL_010i" and doc["xml_assinado"]
    assert repo.tentativas[-1]["etapa"] == "validacao" and repo.tentativas[-1]["chave"] == chave


def test_emissao_normal_fora_da_janela_nao_muda(assinador_qa, monkeypatch):
    """Recusa no pacote vigente fora da janela continua como antes: ErroSchema e nada gravado."""
    nf = _nota(1, dt.datetime(2026, 12, 15, 10, 0, tzinfo=FUSO))
    repo = T.RepositorioMemoria()
    _recusa("PL_010i", monkeypatch)
    with pytest.raises(ErroSchema) as exc:
        T.emitir(nf, assinador_qa, SoapProibido(), repo, em=dt.datetime(2026, 12, 15, 10, 0, tzinfo=MANAUS))
    assert not isinstance(exc.value, ErroJanelaVirada)
    assert repo.docs == {} and repo.tentativas == []
