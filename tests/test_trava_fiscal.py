"""Etapa 7d do plano do cloud: MOODUO_AMBIENTE_FISCAL=homologacao trava a instalação em homologação (NF-e, NFC-e, CT-e,
MDF-e, NFS-e Nacional e DF-e), seja qual for o ambiente gravado no banco ou na empresa."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mooduo import config
from mooduo.addons.mooduo_dfe import servico as DFE
from mooduo.addons.mooduo_dfe.sefaz import distribuicao as DIST
from mooduo.addons.mooduo_fiscal_br import nfse_distribuicao as ND
from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import roteamento
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao
from mooduo.addons.mooduo_settings import models as SM


@pytest.fixture()
def travada(monkeypatch):
    monkeypatch.setenv("MOODUO_AMBIENTE_FISCAL", "homologacao")


@pytest.fixture()
def livre(monkeypatch):
    monkeypatch.delenv("MOODUO_AMBIENTE_FISCAL", raising=False)


# ------------------------------------------------------------------ a variável
@pytest.mark.parametrize("valor,esperado", [("", False), ("  ", False), ("homologacao", True), ("Homologação", True),
                                            (" HOMOLOGACAO ", True)])
def test_valores_aceitos(monkeypatch, valor, esperado):
    monkeypatch.setenv("MOODUO_AMBIENTE_FISCAL", valor)
    assert config.ambiente_fiscal_travado() is esperado


@pytest.mark.parametrize("valor", ["producao", "1", "2", "qualquer"])
def test_valor_invalido_e_erro_de_configuracao(monkeypatch, valor):
    monkeypatch.setenv("MOODUO_AMBIENTE_FISCAL", valor)
    with pytest.raises(RuntimeError, match="MOODUO_AMBIENTE_FISCAL"):
        config.ambiente_fiscal_travado()
    with pytest.raises(RuntimeError):
        config.Settings()                    # o servidor não sobe com valor inválido


def test_sem_a_variavel_nada_muda(livre, make_env, monkeypatch):
    with make_env("A") as env:
        assert FS.ambiente_configurado(env) == 2
        monkeypatch.setattr(FS, "get_values", lambda e, chaves: {"fiscal.ambiente": "producao"})
        assert FS.ambiente_configurado(env) == 1
    assert roteamento.destino("nfe", "AM", "autorizacao", 2).url
    assert DIST.url_distribuicao("nfe", 1).startswith("https://www1.nfe")
    assert ND.base_adn(1).startswith("https://adn.nfse.gov.br")


# ------------------------------------------------------------------ o banco diz produção, a trava manda
def test_fiscal_ambiente_gravado_como_producao_nao_muda_nada(travada, make_env):
    with make_env("A") as env:
        env["settings.value"].create({"key": "fiscal.ambiente", "value": "producao", "company_id": env.company_id})
        assert SM.get_values(env, ["fiscal.ambiente"])["fiscal.ambiente"] == "homologacao"
        assert FS.ambiente_configurado(env) == 2                       # NF-e, NFC-e, CT-e, MDF-e, NFS-e (tpAmb)


def test_dfe_ambiente_gravado_como_producao_nao_muda_nada(travada, make_env):
    with make_env("A") as env:
        env["settings.value"].create({"key": "dfe.ambiente", "value": "1", "shared": True})
        assert SM.get_values(env, ["dfe.ambiente"])["dfe.ambiente"] == "2"
        assert DFE.configuracao(env)["ambiente"] == 2


def test_dfe_sem_a_trava_o_padrao_continua_producao(livre, make_env):
    with make_env("A") as env:
        assert DFE.configuracao(env)["ambiente"] == 1


def test_salvar_nas_configuracoes_nao_grava_as_chaves_travadas(travada, make_env):
    with make_env("A") as env:
        from unittest import mock

        with mock.patch.object(SM, "is_admin", return_value=True):
            mudou = SM.set_values(env, {"fiscal.ambiente": "producao", "dfe.ambiente": "1"})
        assert mudou == []
        assert not env["settings.value"].search(SM.Filter.in_("key", ["fiscal.ambiente", "dfe.ambiente"]))


def test_tela_de_configuracoes_marca_como_travado(travada):
    assert SM.travada_pela_instalacao("fiscal.ambiente") and SM.travada_pela_instalacao("dfe.ambiente")
    assert not SM.travada_pela_instalacao("fiscal.serie_nfce")


# ------------------------------------------------------------------ defesa em profundidade: o motor recusa ambiente 1
@pytest.mark.parametrize("documento", ["nfe", "nfce", "cte", "mdfe"])
def test_destino_recusa_producao_nas_familias_soap(travada, documento):
    with pytest.raises(ErroConfiguracao, match="travado em homologação"):
        roteamento.destino(documento, "AM", "autorizacao", 1)


def test_destino_continua_entregando_homologacao(travada):
    assert roteamento.destino("nfe", "AM", "autorizacao", 2).url


def test_qrcode_e_rest_da_nfse_recusam_producao(travada):
    with pytest.raises(ErroConfiguracao, match="travado"):
        roteamento.urls_qrcode("nfce", "AM", 1)
    with pytest.raises(ErroConfiguracao, match="travado"):
        roteamento.base_rest("nfse_nacional", 1)
    assert roteamento.base_rest("nfse_nacional", 2).url


def test_distribuicao_dfe_recusa_producao(travada):
    for servico in ("nfe", "cte"):
        with pytest.raises(DIST.ErroComunicacao, match="travado"):
            DIST.url_distribuicao(servico, 1)
        assert "hom1" in DIST.url_distribuicao(servico, 2)
    with pytest.raises(DIST.ErroComunicacao, match="travado"):
        DIST.url_recepcao_evento(1)
    assert "hom1" in DIST.url_recepcao_evento(2)


def test_adn_da_nfse_recusa_producao(travada):
    with pytest.raises(ND.NfseDistribuicaoErro, match="travado"):
        ND.base_adn(1)
    assert "producaorestrita" in ND.base_adn(2)


# ------------------------------------------------------------------ guarda: URL de produção só nos pontos protegidos
RAIZ = Path(__file__).resolve().parent.parent / "mooduo"
# Endereços de PRODUÇÃO da SEFAZ/ADN/Receita escritos no código Python. Cada arquivo abaixo passa por uma função que
# recusa ambiente 1 com a trava (url_distribuicao, url_recepcao_evento, base_adn). Os endereços do roteamento ficam em
# emissor/config/autorizadores.yaml e só saem por roteamento.destino/urls_qrcode/base_rest (testados acima).
PONTOS_PROTEGIDOS = {
    "addons/mooduo_dfe/sefaz/distribuicao.py",
    "addons/mooduo_fiscal_br/nfse_distribuicao.py",
}
_URL = re.compile(r"""https?://[^\s"'<>)]*""")
_FISCAL = re.compile(r"(fazenda\.gov\.br|nfse\.gov\.br|sefaz|sefin|svrs\.rs\.gov\.br|nfe\.|nfce\.|cte\.|mdfe\.)", re.I)
_NAO_E_PRODUCAO = re.compile(r"(hom\d*\.|homolog|producaorestrita|portalfiscal\.inf\.br|sped\.fazenda\.gov\.br|w3\.org|/wsdl|schema)", re.I)


def test_guarda_nenhuma_url_de_producao_fora_dos_pontos_protegidos():
    achados = {}
    for arq in RAIZ.rglob("*.py"):
        rel = arq.relative_to(RAIZ).as_posix()
        for url in _URL.findall(arq.read_text(encoding="utf-8", errors="ignore")):
            if _FISCAL.search(url) and not _NAO_E_PRODUCAO.search(url):
                achados.setdefault(rel, []).append(url)
    fora = {k: v for k, v in achados.items() if k not in PONTOS_PROTEGIDOS}
    assert not fora, (f"URL de produção da SEFAZ/ADN fora dos pontos protegidos pela trava MOODUO_AMBIENTE_FISCAL: {fora}. "
                      "Passe pela função que recusa ambiente 1 com a trava e acrescente o arquivo em PONTOS_PROTEGIDOS.")
    assert set(achados) == PONTOS_PROTEGIDOS                       # a lista não envelhece: tudo nela ainda existe


def test_guarda_os_pontos_protegidos_usam_a_funcao_com_a_trava():
    dfe = (RAIZ / "addons/mooduo_dfe/servico.py").read_text(encoding="utf-8")
    assert "URL_DISTRIBUICAO[" not in dfe and "URL_RECEPCAO_EVENTO[" not in dfe
    nfse = (RAIZ / "addons/mooduo_fiscal_br/nfse_distribuicao.py").read_text(encoding="utf-8")
    assert nfse.count("ADN[") == 1 and "return ADN[ambiente]" in nfse           # só dentro de base_adn
