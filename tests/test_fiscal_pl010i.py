"""Etapa 1 da NT 2026.005 / PL 010i (plano AM-10, /workspace/plano-nt-2026-005.md): guarda do IBS/CBS por nível da
Reforma Tributária, pacote PL_010i a partir de 14/12/2026, ``pacote_xsd`` real e rollback ensaiado.

TESTE GUARDA: um pacote novo (ou desconhecido) na matriz NUNCA pode desligar o IBS/CBS do CRT 3 em silêncio. Até
este teste, ``faturamento.py`` comparava ``pacote_vigente(...).id == "PL_010h"``: com o PL_010i vigente em 14/12, o
CRT 3 sairia sem IBS/CBS e sem erro.

Nada aqui usa rede, certificado real ou SEFAZ. Os XSD do PL_010i são OBRIGATÓRIOS: a falta deles FALHA (não pula),
porque sem eles a emissão para em 14/12 com ErroArtefatoAusente.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml
from lxml import etree

from mooduo.addons.mooduo_fiscal_br import faturamento as FT
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import builder as B
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import transmitter as T
from mooduo.addons.mooduo_fiscal_br.emissor.nfe import validator as V
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import matriz, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao

from tests.qa_fiscal_helpers import assinador_qa, par_qa  # noqa: F401  (fixtures)

RAIZ = Path(__file__).resolve().parent.parent
CONFIG = matriz.PASTA_CONFIG
MATRIZ_OFICIAL = CONFIG / "matriz_versoes.yaml"
MATRIZ_ROLLBACK = CONFIG / "matriz_versoes_pl010h.yaml"
VESPERA, VIRADA = dt.date(2026, 12, 13), dt.date(2026, 12, 14)
INICIO_RTC = dt.date(2026, 8, 3)
SHA_PL010I = "47816c411efac8b585e98d2f7526e9ccf30c96aa4824599f3684270adaf5f25b"
FUSO = dt.timezone(dt.timedelta(hours=-4))   # Porto Velho / Manaus


@pytest.fixture(autouse=True)
def _matriz_limpa(monkeypatch):
    """Cada teste começa e termina com a matriz oficial (sem cache de uma matriz temporária)."""
    monkeypatch.delenv("MOODUO_FISCAL_MATRIZ", raising=False)
    matriz._carregar.cache_clear()
    xsd._schema.cache_clear()
    yield
    matriz._carregar.cache_clear()


def _usar_matriz(monkeypatch, caminho: Path) -> None:
    monkeypatch.setenv("MOODUO_FISCAL_MATRIZ", str(caminho))
    matriz._carregar.cache_clear()


def _matriz_tmp(tmp_path, monkeypatch, pacotes_nfe: list[dict], pacotes_nfce: list[dict] | None = None) -> Path:
    """Matriz temporária só com nfe e nfce (o resto dos campos copiado da oficial)."""
    oficial = yaml.safe_load(MATRIZ_OFICIAL.read_text(encoding="utf-8"))["documentos"]
    docs = {}
    for doc, pacs in (("nfe", pacotes_nfe), ("nfce", pacotes_nfe if pacotes_nfce is None else pacotes_nfce)):
        d = {k: v for k, v in oficial[doc].items() if k != "pacotes"}
        d["pacotes"] = [{"nt": "teste", "xsd": oficial["nfe"]["pacotes"][0]["xsd"], "verificar": True, **p} for p in pacs]
        docs[doc] = d
    caminho = tmp_path / "matriz_teste.yaml"
    caminho.write_text(yaml.safe_dump({"documentos": docs}, allow_unicode=True), encoding="utf-8")
    _usar_matriz(monkeypatch, caminho)
    return caminho


P009 = {"id": "PL_009g", "vigencia_inicio": None, "vigencia_fim": "2026-08-02", "nivel_rtc": 0}
P010H = {"id": "PL_010h", "vigencia_inicio": "2026-08-03", "nivel_rtc": 1}


def _dias(inicio: dt.date, fim: dt.date):
    d = inicio
    while d <= fim:
        yield d
        d += dt.timedelta(days=1)


def _invariantes(caminho: Path, monkeypatch) -> None:
    """Fiscal #2: todo dia de 2026-08-03 a 2027-12-31 tem exatamente um pacote em nfe e em nfce, com nivel_rtc >= 1
    e o mesmo pacote/nível nos dois documentos."""
    _usar_matriz(monkeypatch, caminho)
    for dia in _dias(INICIO_RTC, dt.date(2027, 12, 31)):
        vigentes = {}
        for doc in matriz.DOCUMENTOS_RTC:
            achados = [p for p in matriz.pacotes(doc) if p.vigente_em(dia)]
            assert len(achados) == 1, f"{caminho.name}: {doc} em {dia}: {[p.id for p in achados]}"
            assert achados[0].nivel_rtc >= matriz.NIVEL_RTC_IBSCBS, f"{doc} em {dia}: {achados[0].id}"
            assert matriz.pacote_vigente(doc, dia) is achados[0]
            vigentes[doc] = (achados[0].id, achados[0].nivel_rtc)
        assert vigentes["nfe"] == vigentes["nfce"], f"{dia}: {vigentes}"


# =========================================================================== parte 1: E1.1 (guarda por nível)
def test_matriz_oficial_cumpre_os_invariantes(monkeypatch):
    _invariantes(MATRIZ_OFICIAL, monkeypatch)


def test_niveis_da_matriz_oficial():
    for doc in ("nfe", "nfce"):
        assert {p.id: p.nivel_rtc for p in matriz.pacotes(doc)} == {"PL_009g": 0, "PL_010h": 1, "PL_010i": 2}
    for doc in ("cte", "mdfe", "nfse_nacional"):           # os outros documentos não são afetados
        assert all(p.nivel_rtc is None for p in matriz.pacotes(doc))


@pytest.mark.parametrize("dia", [VESPERA, VIRADA, dt.date(2026, 11, 19), dt.date(2027, 3, 1), INICIO_RTC])
def test_crt3_gera_ibscbs_antes_e_depois_da_virada(dia):
    assert FT.ibscbs_obrigatorio(3, dia) is True
    assert FT.ibscbs_obrigatorio("3", dia) is True


@pytest.mark.parametrize("crt", [1, 2, 4, "1"])
@pytest.mark.parametrize("dia", [VESPERA, VIRADA])
def test_simples_e_mei_nao_geram_grupo_ibscbs(crt, dia):
    assert FT.ibscbs_obrigatorio(crt, dia) is False


def test_antes_do_leiaute_rtc_nao_gera():
    assert FT.ibscbs_obrigatorio(3, dt.date(2026, 8, 2)) is False


def test_matriz_so_com_pl009g_e_pl010h_continua_gerando(tmp_path, monkeypatch):
    """Aceite E1.1 #1: com a matriz de antes (sem o PL_010i), o comportamento é o de hoje."""
    _matriz_tmp(tmp_path, monkeypatch, [P009, P010H])
    assert FT.ibscbs_obrigatorio(3, VESPERA) is True and FT.ibscbs_obrigatorio(3, VIRADA) is True
    assert FT.ibscbs_obrigatorio(1, VESPERA) is False
    assert matriz.pacote_vigente("nfe", VIRADA).id == "PL_010h"


@pytest.mark.parametrize("nivel", ["__falta__", "1", -1, True, 1.5, None])
def test_nivel_rtc_ausente_ou_invalido_e_erro_na_carga(tmp_path, monkeypatch, nivel):
    """Aceite E1.1 #2: esquecer o nível é erro alto na carga, não 'False' (= IBS/CBS desligado em silêncio)."""
    p = dict(P010H)
    if nivel == "__falta__":
        p.pop("nivel_rtc")
    else:
        p["nivel_rtc"] = nivel
    _matriz_tmp(tmp_path, monkeypatch, [P009, p])
    with pytest.raises(ErroConfiguracao, match="nivel_rtc"):
        matriz.pacote_vigente("nfe", VIRADA)
    with pytest.raises(ErroConfiguracao):
        FT.ibscbs_obrigatorio(3, VIRADA)


def test_nivel_ausente_so_na_nfce_tambem_e_erro(tmp_path, monkeypatch):
    sem = {k: v for k, v in P010H.items() if k != "nivel_rtc"}
    _matriz_tmp(tmp_path, monkeypatch, [P009, P010H], [P009, sem])
    with pytest.raises(ErroConfiguracao, match="nfce/PL_010h sem 'nivel_rtc'"):
        matriz.pacote_vigente("nfe", VIRADA)


def test_nivel_que_diminui_e_erro(tmp_path, monkeypatch):
    """Aceite E1.1 #3/#4: um pacote novo de nível 0 depois do nível 1 não carrega."""
    _matriz_tmp(tmp_path, monkeypatch, [P009, {**P010H, "vigencia_fim": "2026-12-31"},
                                        {"id": "PL_999", "vigencia_inicio": "2027-01-01", "nivel_rtc": 0}])
    with pytest.raises(ErroConfiguracao, match="nivel_rtc diminui"):
        matriz.pacote_vigente("nfe", VIRADA)


def test_lacuna_de_vigencia_e_erro(tmp_path, monkeypatch):
    _matriz_tmp(tmp_path, monkeypatch, [P009, {**P010H, "vigencia_fim": "2026-12-12"},
                                        {"id": "PL_010i", "vigencia_inicio": "2026-12-14", "nivel_rtc": 2}])
    with pytest.raises(ErroConfiguracao, match="lacuna"):
        matriz.pacote_vigente("nfe", VIRADA)


@pytest.mark.parametrize("fim", [None, "2026-12-14", "2026-12-20"])
def test_sobreposicao_de_vigencia_e_erro(tmp_path, monkeypatch, fim):
    p = dict(P010H)
    if fim:
        p["vigencia_fim"] = fim
    _matriz_tmp(tmp_path, monkeypatch, [P009, p, {"id": "PL_010i", "vigencia_inicio": "2026-12-14", "nivel_rtc": 2}])
    with pytest.raises(ErroConfiguracao, match="sobrep"):
        matriz.pacote_vigente("nfe", VIRADA)


def test_dois_pacotes_sem_inicio_e_sobreposicao(tmp_path, monkeypatch):
    _matriz_tmp(tmp_path, monkeypatch, [P009, {"id": "PL_X", "vigencia_inicio": None, "nivel_rtc": 0}])
    with pytest.raises(ErroConfiguracao, match="sobrep"):
        matriz.pacote_vigente("nfe", VIRADA)


def test_pacote_desconhecido_de_nivel_maior_liga_o_ibscbs(tmp_path, monkeypatch):
    """TESTE GUARDA (aceite E1.1 #4): o código não conhece 'PL_999' e mesmo assim gera IBS/CBS pelo nível."""
    _matriz_tmp(tmp_path, monkeypatch, [P009, {**P010H, "vigencia_fim": "2026-12-31"},
                                        {"id": "PL_999", "vigencia_inicio": "2027-01-01", "nivel_rtc": 3}])
    assert matriz.pacote_vigente("nfe", dt.date(2027, 1, 1)).id == "PL_999"
    assert FT.ibscbs_obrigatorio(3, dt.date(2027, 1, 1)) is True
    assert FT.ibscbs_obrigatorio(3, dt.date(2026, 12, 31)) is True


def test_crt3_com_pacote_sem_leiaute_rtc_depois_do_inicio_e_erro_alto(tmp_path, monkeypatch):
    """Aceite E1.1 #5: matriz forçada só com o PL_009g (nível 0, sem fim): o CRT 3 não emite sem IBS/CBS, para com
    mensagem clara. CRT 1 segue normal; antes de 03/08/2026, sem grupo (era o leiaute antigo)."""
    _matriz_tmp(tmp_path, monkeypatch, [{"id": "PL_009g", "vigencia_inicio": None, "nivel_rtc": 0}])
    with pytest.raises(ErroConfiguracao, match="pacote vigente sem leiaute IBS/CBS"):
        FT.ibscbs_obrigatorio(3, VIRADA)
    with pytest.raises(ErroConfiguracao, match="PL_009g"):
        FT.ibscbs_obrigatorio(3, INICIO_RTC)
    assert FT.ibscbs_obrigatorio(1, VIRADA) is False
    assert FT.ibscbs_obrigatorio(3, dt.date(2026, 8, 2)) is False


def test_nenhum_codigo_decide_pelo_nome_do_pacote():
    """Guarda no código (equivale a ``git grep``): nada compara o id do pacote com um nome fixo nem grava um
    ``pacote_xsd`` fixo (aceite E1.1 #6 e E1.3 #1)."""
    proibidos = [re.compile(r"""\.id\s*(==|!=|in)\s*[\(\[\{]?\s*["']PL_"""),
                 re.compile(r"""["']pacote_xsd["']\s*:\s*["']PL_"""),
                 re.compile(r"""pacote_xsd\s*=\s*["']PL_""")]
    achados = []
    for arq in (RAIZ / "mooduo").rglob("*.py"):
        for n, linha in enumerate(arq.read_text(encoding="utf-8").splitlines(), 1):
            if any(r.search(linha) for r in proibidos):
                achados.append(f"{arq.relative_to(RAIZ)}:{n}: {linha.strip()}")
    assert achados == []


def test_faturamento_usa_uma_regra_so():
    import inspect

    fonte = inspect.getsource(FT._montar)
    assert "gera_ibscbs = obrigatorio" in fonte and "PL_010h" not in fonte


# =========================================================================== parte 2: E1.2 (PL_010i)
@pytest.mark.parametrize("doc", ["nfe", "nfce"])
def test_pacote_vigente_vira_em_14_12(doc):
    """Fiscal #1."""
    assert matriz.pacote_vigente(doc, VESPERA).id == "PL_010h"
    assert matriz.pacote_vigente(doc, VIRADA).id == "PL_010i"
    p = matriz.pacote_vigente(doc, VIRADA)
    assert p.nivel_rtc == 2 and "2025.002 v1.60" in p.nt and p.pasta.name == "PL_010i" and p.pasta.parent.name == "nfe"


def test_xsd_do_pl010i_instalados_falha_sem_pular():
    """Aceite E1.2 #4: sem os XSD a emissão para em 14/12; aqui a falta é FALHA, nunca skip."""
    falta = xsd.faltando()
    assert falta == [], f"XSD oficiais ausentes: {falta} (scripts/fiscal_baixar_artefatos.py --instalar nfe/PL_010i)"
    p = matriz.pacote_vigente("nfe", VIRADA)
    for papel in p.xsd:
        assert xsd.arquivo_xsd(p, papel, assinado=True).is_file()


def test_fontes_xsd_e_matriz_coerentes():
    """Corrige D4: todo pacote da matriz tem chave em fontes_xsd.yaml, pasta instalada e registro no lock."""
    fontes = yaml.safe_load((CONFIG / "fontes_xsd.yaml").read_text(encoding="utf-8"))["pacotes"]
    lock = json.loads((matriz.PASTA_XSD / "artefatos.lock.json").read_text(encoding="utf-8"))
    for doc in matriz.documentos():
        for p in matriz.pacotes(doc):
            chave = f"{p.pasta_documento or p.documento}/{p.id}"
            assert chave in fontes, f"{doc}/{p.id}: falta {chave} em fontes_xsd.yaml"
            assert chave in lock, f"{doc}/{p.id}: falta {chave} em artefatos.lock.json"
            assert p.pasta.is_dir() and any(p.pasta.rglob("*.xsd")), f"pasta {p.pasta} vazia"
    zips = {z["nome"]: z["sha256"] for z in lock["nfe/PL_010i"]["zips"]}
    assert zips["PL_010i_v1.02.zip"] == SHA_PL010I
    urls = {f["nome"]: f["url"] for f in fontes["nfe/PL_010i"]["fontes"]}
    assert urls["PL_010i_v1.02.zip"].startswith("https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=")


def test_pl010i_muda_so_o_leiaute_da_nfe_sobre_o_pl010h():
    """O PL 010i mexe só em DFeTiposBasicos e leiauteNFe; o resto (envio, retorno, consulta...) é o mesmo."""
    h = matriz.PASTA_XSD / "nfe" / "PL_010h"
    i = matriz.PASTA_XSD / "nfe" / "PL_010i"
    diferentes = sorted(f.name for f in i.glob("*.xsd")
                        if (h / f.name).read_bytes().replace(b"\r\n", b"\n") != f.read_bytes().replace(b"\r\n", b"\n"))
    assert diferentes == ["DFeTiposBasicos_v1.00.xsd", "leiauteNFe_v4.00.xsd"]
    assert sorted(f.name for f in h.glob("*.xsd")) == sorted(f.name for f in i.glob("*.xsd"))


def test_eventos_rtc_do_pl010i_e_todos_compilam():
    """Aceite E1.2 #5: e110001, e110300 e e412140 continuam disponíveis em 14/12 e todo e*.xsd compila."""
    p = matriz.pacote_vigente("nfe", VIRADA)
    for tp in ("110001", "110300", "412140", "112110", "110111", "110110"):
        assert xsd.arquivo_evento(p, tp).is_file()
    assert xsd.arquivo_evento(p, "110001").parent.name == "evento_rtc"
    eventos = sorted(p.pasta.glob("evento*/e*.xsd"))
    assert len(eventos) >= 22
    for f in eventos:
        etree.XMLSchema(etree.parse(str(f)))


def _end():
    return B.Endereco("RUA TESTE", "100", "CENTRO", "1100205", "PORTO VELHO", "RO", "76800000")


def _nota(crt: int, emissao: dt.datetime, modelo: int = 55) -> B.NotaFiscal:
    emit = B.Emitente("12345678000195", "EMPRESA TESTE LTDA", _end(), ie="00000000000000", crt=crt)
    if crt == 3:
        ib = B.calcular_ibscbs(D("100"), D("0.1"), D("0"), D("0.9"), cst="000", c_class_trib="000001")
        icms = {"cst": "00", "base": D("100"), "aliquota": D("17.5"), "valor": D("17.50")}
        pis = {"cst": "01", "base": D("100"), "aliquota": D("1.65"), "valor": D("1.65")}
        cofins = {"cst": "01", "base": D("100"), "aliquota": D("7.6"), "valor": D("7.60")}
    else:
        ib = None
        icms = {"cst": "102", "orig": "0"}
        pis = {"cst": "49", "base": D("0"), "aliquota": D("0"), "valor": D("0")}
        cofins = {"cst": "49", "base": D("0"), "aliquota": D("0"), "valor": D("0")}
    it = B.Item("P1", "PRODUTO", "84713012", "5102", "UN", D("2"), D("50"), icms=icms, pis=pis, cofins=cofins, ibscbs=ib)
    dest = None if modelo == 65 else B.Destinatario("98765432000198", "CLIENTE LTDA", _end(), ind_ie=1, ie="00000000000001")
    return B.NotaFiscal(emitente=emit, itens=[it], pagamentos=[B.Pagamento("01", D("100"))], numero=1,
                        destinatario=dest, emissao=emissao, codigo_numerico=12345678, modelo=modelo,
                        cod_municipio_ibs="1100205" if crt == 3 else "")


def _assinada(nf, assinador, dia):
    raiz, _ = B.montar(nf)
    T.assinar_nfe(raiz, assinador, em=dia)
    return raiz


@pytest.mark.parametrize("dia, pacote", [(VESPERA, "PL_010h"), (VIRADA, "PL_010i")])
def test_nfe_crt3_com_ibscbs_valida_no_pacote_do_dia(assinador_qa, dia, pacote):
    """Fiscal #5: a mesma NF-e CRT 3 com IBS/CBS valida no PL_010h (13/12) e no PL_010i (14/12)."""
    nf = _nota(3, dt.datetime.combine(dia, dt.time(10), FUSO))
    raiz = _assinada(nf, assinador_qa, dia)
    assert V.validar_nfe(raiz, em=dia).id == pacote
    assert raiz.xpath("//*[local-name()='IBSCBS']") and raiz.xpath("//*[local-name()='IBSCBSTot']")


@pytest.mark.parametrize("modelo", [55, 65])
@pytest.mark.parametrize("pacote", ["PL_010h", "PL_010i"])
def test_crt1_sem_campos_novos_valida_nos_dois_pacotes(assinador_qa, modelo, pacote):
    """Fiscal #6: NF-e e NFC-e do Simples, como saem hoje (sem tpRegimeIBSCBS/cAtivSN/gTribSN), validam nos dois."""
    nf = _nota(1, dt.datetime(2026, 12, 14, 10, tzinfo=FUSO), modelo=modelo)
    raiz = _assinada(nf, assinador_qa, VIRADA)
    assert not raiz.xpath("//*[local-name()='IBSCBS' or local-name()='gTribSN' or local-name()='cAtivSN']")
    assert V.validar_nfe(raiz, modelo=modelo, pacote=pacote).id == pacote


# =========================================================================== parte 3: E1.3 (virada e rollback)
def test_rollback2_matriz_sem_pl010i_cumpre_invariantes_e_mantem_ibscbs(monkeypatch):
    """Rollback ensaiado (aceite E1.3 #3): MOODUO_FISCAL_MATRIZ -> matriz_versoes_pl010h.yaml."""
    _invariantes(MATRIZ_ROLLBACK, monkeypatch)
    _usar_matriz(monkeypatch, MATRIZ_ROLLBACK)
    for doc in ("nfe", "nfce"):
        assert matriz.pacote_vigente(doc, VIRADA).id == "PL_010h"
    assert FT.ibscbs_obrigatorio(3, VIRADA) is True and FT.ibscbs_obrigatorio(1, VIRADA) is False
    # fora do PL_010i, o arquivo de rollback é idêntico ao oficial (nada mais pode divergir)
    oficial = yaml.safe_load(MATRIZ_OFICIAL.read_text(encoding="utf-8"))["documentos"]
    rollback = yaml.safe_load(MATRIZ_ROLLBACK.read_text(encoding="utf-8"))["documentos"]
    for doc in oficial:
        if doc in ("nfe", "nfce"):
            for p in oficial[doc]["pacotes"]:
                if p["id"] == "PL_010h":
                    p.pop("vigencia_fim")
            oficial[doc]["pacotes"] = [p for p in oficial[doc]["pacotes"] if p["id"] != "PL_010i"]
        assert oficial[doc] == rollback[doc], doc


def test_rollback1_tirar_o_pl010i_volta_ao_pl010h_e_mantem_ibscbs(tmp_path, monkeypatch):
    """Rollback 1 (só configuração): remover o PL_010i e o vigencia_fim do PL_010h."""
    bruto = yaml.safe_load(MATRIZ_OFICIAL.read_text(encoding="utf-8"))
    for doc in ("nfe", "nfce"):
        pacs = [p for p in bruto["documentos"][doc]["pacotes"] if p["id"] != "PL_010i"]
        for p in pacs:
            if p["id"] == "PL_010h":
                p.pop("vigencia_fim")
        bruto["documentos"][doc]["pacotes"] = pacs
    caminho = tmp_path / "rollback1.yaml"
    caminho.write_text(yaml.safe_dump(bruto, allow_unicode=True), encoding="utf-8")
    _invariantes(caminho, monkeypatch)
    assert matriz.pacote_vigente("nfe", VIRADA).id == "PL_010h" and FT.ibscbs_obrigatorio(3, VIRADA) is True


def test_rollback_esquecido_pela_metade_para_na_carga(tmp_path, monkeypatch):
    """Tirar só o PL_010i e esquecer o vigencia_fim do PL_010h deixa 14/12 sem pacote: erro na carga, não nota."""
    bruto = yaml.safe_load(MATRIZ_OFICIAL.read_text(encoding="utf-8"))
    for doc in ("nfe", "nfce"):
        bruto["documentos"][doc]["pacotes"] = [p for p in bruto["documentos"][doc]["pacotes"] if p["id"] != "PL_010i"]
    caminho = tmp_path / "pela_metade.yaml"
    caminho.write_text(yaml.safe_dump(bruto, allow_unicode=True), encoding="utf-8")
    _usar_matriz(monkeypatch, caminho)
    with pytest.raises(ErroConfiguracao, match="nenhum pacote vigente"):
        matriz.pacote_vigente("nfe", VIRADA)


def test_matriz_vazia_no_ambiente_usa_a_oficial(monkeypatch):
    """O docker-compose repassa MOODUO_FISCAL_MATRIZ vazia quando não definida: vazia = matriz do repositório."""
    monkeypatch.setenv("MOODUO_FISCAL_MATRIZ", "")
    matriz._carregar.cache_clear()
    assert matriz.pacote_vigente("nfe", VIRADA).id == "PL_010i"
    compose = (RAIZ / "docker-compose.yml").read_text(encoding="utf-8")
    assert "MOODUO_FISCAL_MATRIZ: ${MOODUO_FISCAL_MATRIZ:-}" in compose


def test_emissao_23h59_de_13_12_retransmitida_em_14_12_valida_no_pl010i(assinador_qa):
    """Aceite E1.3 #5: a nota de 13/12 23:59 (fuso do emitente) é montada no PL_010h e, retransmitida em 14/12,
    valida também no PL_010i (superconjunto). O dia de corte da SEFAZ ainda está [A CONFIRMAR: Fiscal]."""
    nf = _nota(3, dt.datetime(2026, 12, 13, 23, 59, tzinfo=FUSO))
    raiz = _assinada(nf, assinador_qa, VESPERA)
    assert V.validar_nfe(raiz, em=nf.emissao.date()).id == "PL_010h"
    assert V.validar_nfe(raiz, em=VIRADA).id == "PL_010i"
    assert FT.ibscbs_obrigatorio(3, nf.emissao.date()) is True


def test_pacote_xsd_da_devolucao_vem_da_matriz(tmp_path, monkeypatch, make_env, assinador_qa):
    """Aceite E1.3 #1 (devolução): o rascunho grava o pacote vigente, não 'PL_010h' fixo. Matriz de teste com o
    PL_010i já vigente hoje, para provar que o valor vem da matriz."""
    from mooduo.addons.mooduo_fatura import devolucao as DV
    from mooduo.addons.mooduo_fatura import nfe_devolucao as ND
    from mooduo.addons.mooduo_fatura import servico as F
    from tests.test_devolucao_modulos import _linha
    from tests.test_fiscal_faturamento import preparar
    from tests.test_sm14_vinculo_cfop_nfe import _impostos_na_linha

    _matriz_tmp(tmp_path, monkeypatch, [{**P009, "vigencia_fim": "2025-12-31"},
                                        {"id": "PL_010i", "vigencia_inicio": "2026-01-01", "nivel_rtc": 2}])
    with make_env("A") as env:
        ped, _prod = preparar(env, crt_normal=False)
        env.conn.execute("UPDATE core_company SET regime_tributario='simples', fiscal_emite_nfe=true WHERE id=%s",
                         (env.company_id,))
        fat = F.lancar(env, F.faturar_venda(env, F.confirmar_venda(env, ped)))
        lid = _linha(env, fat)
        _impostos_na_linha(env, lid, cfop="5102", cst_icms="00", icms_base=D("100"), icms_aliquota=D("17.5"),
                           icms_valor=D("17.50"), pis_valor=D("1.65"), cofins_valor=D("7.60"),
                           pis_base=D("100"), pis_aliquota=D("1.65"), cofins_base=D("100"), cofins_aliquota=D("7.6"))
        env["fiscal.emitido"].create({
            "company_id": env.company_id, "documento": "nfe", "chave": "1" * 44, "modelo": 55, "ambiente": 2,
            "serie": 1, "numero": 1515, "situacao": "autorizada",
            "origem_modelo": "fin.movimento", "origem_id": str(fat.id)})
        dev = DV.devolver(env, fat.id, {lid: "1"}, "Devolução para conferir o pacote_xsd")
        rec = ND.preparar_rascunho(env, dev.id)
        linha = dict(env["fiscal.emitido"].browse([rec.id])._records[0])
        assert linha["pacote_xsd"] == "PL_010i"
