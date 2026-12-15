"""Rodada 3 da revisão da Fiscal (PR #232), observações baixas.

1. Matriz de versões com estrutura quebrada (pacote sem ``id``, documento sem ``versao_leiaute``, arquivo inexistente,
   YAML inválido...) vira ErroConfiguracao (ErroFiscal), nunca KeyError/TypeError/OSError solto. No PDV a venda já
   paga nunca é bloqueada: o caixa vê a mensagem e a venda fica sem nota, pendente de documento fiscal (rev 2.10).
2. ``checar-fiscal`` faz parte do roteiro de deploy (deploy/README.md e scripts/checar_fiscal_antes_do_deploy.ps1).

Nada aqui usa rede, certificado real ou SEFAZ (dublês de SOAP; a SEFAZ falsa não pode ser chamada).
"""

from __future__ import annotations

import uuid
from contextlib import nullcontext
from pathlib import Path

import pytest
import yaml

from mooduo.addons.mooduo_fiscal_br import servico as FS
from mooduo.addons.mooduo_fiscal_br.emissor import checagem
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo import matriz, xsd
from mooduo.addons.mooduo_fiscal_br.emissor.nucleo.erros import ErroConfiguracao
from mooduo.web import app as _app  # noqa: F401  (carrega os roteadores antes; evita import circular)
from mooduo.web import pdv_nfce_web as N

from .test_fiscal_faturamento import assinador, lote, resposta_soap, sefaz  # noqa: F401
from .test_fiscal_pl010i import MATRIZ_OFICIAL, VIRADA, _usar_matriz
from .test_pdv_nfce import _venda_paga

RAIZ = Path(__file__).resolve().parent.parent
COMANDO = r"docker compose --env-file C:\PROJETOS\mooduo\.env run --rm --no-deps -T app python -m mooduo checar-fiscal"


@pytest.fixture(autouse=True)
def _matriz_limpa(monkeypatch):
    monkeypatch.delenv("MOODUO_FISCAL_MATRIZ", raising=False)
    matriz._carregar.cache_clear()
    xsd._schema.cache_clear()
    yield
    matriz._carregar.cache_clear()


def _gravar(tmp_path, monkeypatch, alterar) -> Path:
    bruto = yaml.safe_load(MATRIZ_OFICIAL.read_text(encoding="utf-8"))
    alterar(bruto["documentos"])
    caminho = tmp_path / "matriz_quebrada.yaml"
    caminho.write_text(yaml.safe_dump(bruto, allow_unicode=True), encoding="utf-8")
    _usar_matriz(monkeypatch, caminho)
    return caminho


def _sem_id(docs):
    docs["nfe"]["pacotes"][0].pop("id")


def _sem_versao_leiaute(docs):
    docs["nfce"].pop("versao_leiaute")


def _pacotes_nao_e_lista(docs):
    docs["nfe"]["pacotes"] = 5


def _pacote_nao_e_mapa(docs):
    docs["nfce"]["pacotes"][0] = "PL_010h"


def _data_invalida(docs):
    docs["nfe"]["pacotes"][0]["vigencia_inicio"] = "14/12/2026"


def _documento_nao_e_mapa(docs):
    docs["nfce"] = ["PL_010h"]


QUEBRAS_NFE_NFCE = [_sem_id, _sem_versao_leiaute, _pacotes_nao_e_lista, _pacote_nao_e_mapa, _data_invalida,
                    _documento_nao_e_mapa]


@pytest.mark.parametrize("quebrar", QUEBRAS_NFE_NFCE, ids=lambda f: f.__name__)
def test_estrutura_quebrada_em_nfe_nfce_e_erro_de_configuracao_so_neles(tmp_path, monkeypatch, quebrar):
    _gravar(tmp_path, monkeypatch, quebrar)
    for doc in ("nfe", "nfce"):                       # erro num bloqueia os dois (viram juntos), sempre ErroFiscal
        with pytest.raises(ErroConfiguracao, match="matriz de versões .*estrutura inválida"):
            matriz.pacote_vigente(doc, VIRADA)
    for doc in ("cte", "mdfe"):                       # raio restrito a nfe/nfce, como os erros de vigência
        assert matriz.pacote_vigente(doc, VIRADA)
    problemas, _ = checagem.checar(VIRADA)
    assert any("estrutura inválida" in p for p in problemas)


def test_sem_id_diz_qual_campo_falta(tmp_path, monkeypatch):
    _gravar(tmp_path, monkeypatch, _sem_id)
    with pytest.raises(ErroConfiguracao, match="nfe com estrutura inválida \\(falta o campo 'id'\\)"):
        matriz.pacotes("nfe")


@pytest.mark.parametrize("conteudo, trecho", [
    (None, "não pôde ser lida"),                                  # arquivo inexistente (OSError)
    (b"documentos: [\n  nfe: {\n", "não pôde ser lida"),          # YAML inválido
    (b"\xff\xfe\x00d\x00o", "não pôde ser lida"),                 # não é UTF-8
    (b"outra_coisa: 1\n", "sem a seção 'documentos'"),
    (b"- nfe\n- nfce\n", "sem a seção 'documentos'"),            # lista na raiz
    (b"documentos: [nfe, nfce]\n", "sem a seção 'documentos'"),
    (b"", "sem a seção 'documentos'"),                            # arquivo vazio
], ids=["inexistente", "yaml_invalido", "nao_utf8", "sem_documentos", "lista_na_raiz", "documentos_lista", "vazio"])
def test_arquivo_quebrado_e_erro_de_configuracao(tmp_path, monkeypatch, conteudo, trecho):
    caminho = tmp_path / "matriz.yaml"
    if conteudo is not None:
        caminho.write_bytes(conteudo)
    _usar_matriz(monkeypatch, caminho)
    for doc in ("nfe", "nfce", "cte", "nfse_nacional"):
        with pytest.raises(ErroConfiguracao, match=trecho):
            matriz.pacote_vigente(doc, VIRADA)
    problemas, _ = checagem.checar(VIRADA)
    assert problemas and trecho in problemas[0]


def test_estrutura_quebrada_em_outro_documento_tambem_e_erro_de_configuracao(tmp_path, monkeypatch):
    def quebrar(docs):
        docs["cte"].pop("versao_leiaute")

    _gravar(tmp_path, monkeypatch, quebrar)
    with pytest.raises(ErroConfiguracao, match="cte com estrutura inválida \\(falta o campo 'versao_leiaute'\\)"):
        matriz.pacote_vigente("nfce", VIRADA)


# =========================================================================== PDV: a venda paga nunca para
def _pdv_com_dubles(monkeypatch, assinador):  # noqa: F811
    soap_falso, chamadas = sefaz(lambda s, ch: resposta_soap(lote(ch)))
    monkeypatch.setattr(FS, "contexto_emissao", lambda env, doc: FS.Contexto(assinador, soap_falso.sessao, 2, None))
    monkeypatch.setattr(FS, "credenciais_nfce", lambda env, uf, amb: (
        "CSC-DE-TESTE", "1", "https://exemplo.sefaz.test/nfce/qrcode", "https://exemplo.sefaz.test/nfce/consulta"))
    monkeypatch.setattr(FS, "exigir_habilitado", lambda env, doc: None)
    return chamadas


@pytest.mark.parametrize("quebra", ["sem_id", "sem_versao_leiaute", "inexistente"])
def test_pdv_com_matriz_quebrada_mostra_mensagem_e_a_venda_fica_pendente(make_env, monkeypatch, tmp_path, assinador,  # noqa: F811
                                                                         quebra):
    chamadas = _pdv_com_dubles(monkeypatch, assinador)
    with make_env("A") as env:
        venda, _total, _prod = _venda_paga(env)
        env.conn.execute("UPDATE core_company SET fiscal_emite_nfce = true WHERE id=%s", (env.company_id,))
        if quebra == "inexistente":
            _usar_matriz(monkeypatch, tmp_path / "nao_existe.yaml")
        else:
            _gravar(tmp_path, monkeypatch, _sem_id if quebra == "sem_id" else _sem_versao_leiaute)
        monkeypatch.setattr(N, "env_of", lambda ctx: nullcontext(env))
        ok, msg = N.emitir_da_venda({}, venda.id, automatico=False)
        assert ok is False and msg.startswith("NFC-e não emitida") and "matriz de versões" in msg
        assert chamadas == []                                            # nada foi à SEFAZ (nem à falsa)
        v = env["pos.venda"].browse([venda.id])
        assert v.estado == "paga" and not v.documento_fiscal_id         # venda segue paga, sem nota: pendente
        d = N.dados_fiscais(env, v)                                       # #205: a pendencia_fiscal fica visivel
        assert d["estado"] == "pendente_documento" and "matriz de versões" in d["motivo"]   # R3-c: nada foi à SEFAZ   # e o cupom oferece tentar de novo


def test_botao_do_cupom_nunca_devolve_500(monkeypatch):
    avisos = []

    def explode(ctx, venda_id, *, automatico):
        raise KeyError("id")                                             # qualquer erro inesperado na emissão

    monkeypatch.setattr(N, "load_context", lambda request: {})
    monkeypatch.setattr(N, "emitir_da_venda", explode)
    monkeypatch.setattr(N, "toast", lambda request, tipo, msg: avisos.append((tipo, msg)))
    venda_id = uuid.uuid4()
    r = N.emitir_nfce(None, venda_id)
    assert r.status_code == 303 and r.headers["location"] == f"/pdv/venda/{venda_id}/cupom"
    assert avisos and avisos[0][0] == "error" and "A venda está paga e a nota fica pendente" in avisos[0][1]


# =========================================================================== 2: checar-fiscal no roteiro de deploy
def test_checar_fiscal_esta_no_roteiro_de_deploy():
    readme = (RAIZ / "deploy" / "README.md").read_text(encoding="utf-8")
    assert COMANDO in readme and "checar-fiscal" in readme.split("up -d")[0]      # antes do primeiro up -d
    assert "deploy/compose.cloud.yml --env-file .env.cloud run --rm --no-deps -T app python -m mooduo checar-fiscal" in readme
    script = (RAIZ / "scripts" / "checar_fiscal_antes_do_deploy.ps1").read_text(encoding="utf-8")
    assert "run --rm --no-deps -T app python -m mooduo checar-fiscal" in script
    assert r"C:\PROJETOS\mooduo\.env" in script and "if ($rc -ne 0)" in script and "exit $rc" in script
