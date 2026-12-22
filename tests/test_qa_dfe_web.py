"""QA — telas e rotas HTTP das Notas recebidas (mooduo/web/dfe_web.py).

Empresa isolada com documentos confirmados (tests/qa_helpers.py). SEFAZ e impressão entram só por mock nos pontos
de saída (S.executar, _manifestar_um, impressao.gerar). Casos em docs/qa/dfe.md.
"""

from __future__ import annotations

import re
import uuid

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_dfe import impressao
from mooduo.addons.mooduo_dfe import servico as S
from mooduo.addons.mooduo_dfe.sefaz import manifestacao, resposta
from mooduo.addons.mooduo_dfe.sefaz.certificado import ErroCertificado
import mooduo.web.app  # noqa: F401  (carrega o app antes: dfe_web importa o app e o app importa dfe_web)
from mooduo.web import dfe_web
from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)
from tests.test_dfe import chave, proc_nfe, res_nfe


def _gravar(cid, nsu, schema, xml, servico="nfe"):
    with env_commit(cid) as env:
        S.gravar_documento(env, servico, resposta.Documento(nsu, schema, xml))
        return env.conn.execute("SELECT id FROM dfe_documento WHERE nsu = %s", (nsu,)).fetchone()[0]


def _nfe(web, n=1, nsu=None):
    return _gravar(web.empresa.id, nsu or f"{n:015d}", "procNFe_v4.00.xsd", proc_nfe(n))


def _resumo(web, n=2, nsu=None):
    return _gravar(web.empresa.id, nsu or f"{n:015d}", "resNFe_v1.01.xsd", res_nfe(n))


def _toast(resp) -> str:
    m = re.search(r'class="toast-text">(.*?)</span>', resp.text, re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


# ------------------------------------------------------------------ acesso
@pytest.mark.parametrize("metodo,rota", [
    ("get", "/dfe"), ("post", "/dfe/buscar"), ("get", f"/dfe/{uuid.uuid4()}"), ("get", f"/dfe/{uuid.uuid4()}/pdf"),
    ("get", f"/dfe/{uuid.uuid4()}/xml"), ("post", f"/dfe/{uuid.uuid4()}/manifestar"),
])
def test_deve_exigir_login_nas_rotas_de_notas_recebidas(metodo, rota):
    from mooduo.web.app import app

    with TestClient(app) as anonimo:
        r = getattr(anonimo, metodo)(rota, follow_redirects=False)
        assert r.status_code == 303 and "/login" in r.headers["location"]


# ------------------------------------------------------------------ lista
def test_deve_listar_abas_e_total_com_documentos_da_empresa(web_qa):
    _nfe(web_qa, 1)
    _nfe(web_qa, 3)
    _resumo(web_qa, 2)
    nfe = web_qa.get("/dfe?aba=nfe")
    assert nfe.status_code == 200 and "FORNECEDOR LTDA" in nfe.text and "R$ 301,00" in nfe.text      # 2 × 150,50
    assert "FORNECEDOR LTDA" in web_qa.get("/dfe?aba=resumos").text
    assert "Nenhum documento" in web_qa.get("/dfe?aba=cte").text
    assert "Nenhum documento" in web_qa.get("/dfe?aba=nfe&q=nao-existe-xyz").text


def test_deve_cair_na_aba_de_nfe_quando_a_aba_pedida_nao_existe(web_qa):
    _nfe(web_qa, 1)
    r = web_qa.get("/dfe?aba=qualquer-coisa")
    assert r.status_code == 200 and "FORNECEDOR LTDA" in r.text


def test_deve_listar_erros_pendentes_na_aba_de_erros(web_qa):
    with env_commit(web_qa.empresa.id) as env:
        S.registrar_erro(env, "documento", "docZip ilegível (QA)", nsu="000000000000007")
    r = web_qa.get("/dfe?aba=erros")
    assert r.status_code == 200 and "docZip ilegível (QA)" in r.text
    assert web_qa.get("/dfe?aba=erros&offset=500").status_code == 200


def test_deve_filtrar_agrupar_e_paginar_a_lista(web_qa):
    _nfe(web_qa, 1)
    assert web_qa.get("/dfe?f=nao-existe").status_code == 200                     # filtro desconhecido é ignorado
    assert web_qa.get("/dfe?offset=9999").status_code == 200                      # além do fim: volta para a última página
    assert web_qa.get("/dfe?offset=-5").status_code == 200
    for g in ("tipo", "situacao", "nome_emitente", "campo_que_nao_existe"):
        assert web_qa.get(f"/dfe?g={g}").status_code == 200, g
    assert "FORNECEDOR" in web_qa.get("/dfe?s=nome_emitente:fornec").text
    assert web_qa.get("/dfe?s=nome_emitente:fornec").status_code == 200
    assert web_qa.get("/dfe?c=valor|>|100").status_code == 200


def test_nao_deve_mostrar_documentos_de_outra_empresa(web_qa):
    _nfe(web_qa, 1)
    from mooduo.web.app import app

    with TestClient(app) as ana:
        ana.post("/login", data={"login": "ana", "senha": "mooduo"})
        assert "FORNECEDOR LTDA" not in ana.get("/dfe").text or chave(1) not in ana.get("/dfe").text
        did = _nfe(web_qa, 1)
        r = ana.get(f"/dfe/{did}", follow_redirects=True)
        assert r.url.path == "/dfe" and "Documento não encontrado" in _toast(r)
        assert ana.get(f"/dfe/{did}/xml").status_code == 404
        assert ana.get(f"/dfe/{did}/pdf").status_code == 422


# ------------------------------------------------------------------ ficha
def test_deve_abrir_a_ficha_da_nfe_e_do_resumo_e_navegar_entre_notas(web_qa):
    a = _nfe(web_qa, 1)
    _nfe(web_qa, 3)                                                             # segunda nota, para navegar
    r = web_qa.get(f"/dfe/{a}")
    assert r.status_code == 200 and "FORNECEDOR LTDA" in r.text and chave(1) in r.text
    assert "Dar entrada" in r.text                                              # módulo de entrada instalado, NF-e completa
    res = web_qa.get(f"/dfe/{_resumo(web_qa, 2)}")
    assert res.status_code == 200 and "Dar entrada" not in res.text and chave(2) in res.text


def test_deve_redirecionar_quando_a_ficha_nao_existe_e_422_quando_o_id_e_invalido(web_qa):
    r = web_qa.get(f"/dfe/{uuid.uuid4()}", follow_redirects=True)
    assert r.url.path == "/dfe" and "Documento não encontrado" in _toast(r)
    assert web_qa.get("/dfe/nao-uuid").status_code == 422


def test_deve_ligar_o_resumo_ao_xml_completo_da_mesma_chave(web_qa):
    # resumo e nota completa com a mesma chave: a ficha do resumo aponta para a completa
    comp = _gravar(web_qa.empresa.id, "000000000000011", "procNFe_v4.00.xsd", proc_nfe(5))
    res = _gravar(web_qa.empresa.id, "000000000000012", "resNFe_v1.01.xsd", res_nfe(5))
    r = web_qa.get(f"/dfe/{res}")
    assert r.status_code == 200 and str(comp) in r.text


# ------------------------------------------------------------------ xml e pdf
def test_deve_baixar_o_xml_com_nome_pela_chave(web_qa):
    did = _nfe(web_qa, 1)
    r = web_qa.get(f"/dfe/{did}/xml")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
    assert f'filename="{chave(1)}.xml"' in r.headers["content-disposition"] and r.text.startswith("<nfeProc")


def test_deve_devolver_404_quando_o_xml_nao_existe(web_qa):
    r = web_qa.get(f"/dfe/{uuid.uuid4()}/xml")
    assert r.status_code == 404 and "não encontrado" in r.text


def test_deve_mostrar_o_pdf_no_navegador_ou_baixar_conforme_o_pedido(web_qa, monkeypatch):
    did = _nfe(web_qa, 1)
    monkeypatch.setattr(impressao, "gerar", lambda tipo, xml, *a, **k: b"%PDF-1.4 teste")
    r = web_qa.get(f"/dfe/{did}/pdf")
    assert r.status_code == 200 and r.content == b"%PDF-1.4 teste" and r.headers["content-disposition"].startswith("inline")
    r = web_qa.get(f"/dfe/{did}/pdf?baixar=1")
    assert r.headers["content-disposition"].startswith("attachment") and f"DANFE-{chave(1)}.pdf" in r.headers["content-disposition"]


def test_deve_explicar_com_422_quando_o_pdf_nao_pode_ser_gerado(web_qa, monkeypatch):
    did = _nfe(web_qa, 1)

    def falha(tipo, xml, *a, **k):
        raise impressao.ErroImpressao("variação do XML")
    monkeypatch.setattr(impressao, "gerar", falha)
    with env_commit(web_qa.empresa.id) as env:
        env.conn.execute("UPDATE dfe_documento SET pdf = NULL WHERE id = %s", (did,))
    r = web_qa.get(f"/dfe/{did}/pdf")
    assert r.status_code == 422 and "Não foi possível gerar o PDF: variação do XML" in r.text
    assert r.headers["content-type"].startswith("text/plain")
    r = web_qa.get(f"/dfe/{uuid.uuid4()}/pdf")                                   # documento inexistente
    assert r.status_code == 422 and "não encontrado" in r.text


# ------------------------------------------------------------------ buscar na SEFAZ
def test_deve_explicar_quando_a_empresa_nao_tem_certificado(web_qa):
    r = web_qa.post("/dfe/buscar", follow_redirects=True)
    assert r.url.path == "/dfe" and "certificado digital" in _toast(r)


def test_deve_avisar_quantos_documentos_novos_vieram(web_qa, monkeypatch):
    monkeypatch.setattr(S, "executar", lambda conn, empresas=None, **k: [S.Resumo("QA", "nfe", novos=3, lotes=1, cstat=138),
                                                                         S.Resumo("QA", "cte", ignorada="em espera até 10/10")])
    r = web_qa.post("/dfe/buscar", follow_redirects=True)
    assert "3 documentos novos" in _toast(r) and "em espera" in _toast(r)


def test_deve_mostrar_os_erros_do_ciclo_quando_algum_servico_falhou(web_qa, monkeypatch):
    monkeypatch.setattr(S, "executar", lambda conn, empresas=None, **k: [S.Resumo("QA", "nfe", erros=2, cstat=215)])
    r = web_qa.post("/dfe/buscar", follow_redirects=True)
    assert "2 erros" in _toast(r)


def test_deve_traduzir_excecao_da_busca_em_mensagem_amigavel(web_qa, monkeypatch):
    def quebra(conn, empresas=None, **k):
        raise RuntimeError("rede caiu")
    monkeypatch.setattr(S, "executar", quebra)
    r = web_qa.post("/dfe/buscar", follow_redirects=True)
    assert r.status_code == 200 and _toast(r)


# ------------------------------------------------------------------ manifestar
def test_deve_recusar_tipo_de_manifestacao_invalido_sem_chamar_a_sefaz(web_qa, monkeypatch):
    did = _resumo(web_qa, 2)
    monkeypatch.setattr(dfe_web, "_manifestar_um", lambda *a, **k: pytest.fail("não deveria chamar"))
    r = web_qa.post(f"/dfe/{did}/manifestar", data={"tipo": "inventado"}, follow_redirects=True)
    assert "Escolha o tipo de manifestação" in _toast(r)


@pytest.mark.parametrize("retorno,esperado", [
    ((True, 135, "ok", 1), "O XML completo e o DANFE já estão na nota"),
    ((True, 135, "ok", 0), "chega na próxima busca"),
    ((False, 494, "chave inexistente", 0), "não aceitou"),
])
def test_deve_dizer_o_resultado_da_manifestacao(web_qa, monkeypatch, retorno, esperado):
    did = _resumo(web_qa, 2)
    monkeypatch.setattr(dfe_web, "_manifestar_um", lambda ctx, rid, tipo, just: retorno)
    r = web_qa.post(f"/dfe/{did}/manifestar", data={"tipo": "ciencia"}, follow_redirects=True)
    assert esperado in _toast(r) and r.url.path == f"/dfe/{did}"


@pytest.mark.parametrize("excecao,esperado", [
    (ErroCertificado("certificado expirou"), "certificado expirou"),
    (manifestacao.ErroManifestacao("esta nota já foi manifestada"), "já foi manifestada"),
    (RuntimeError("falha de rede"), ""),
])
def test_deve_traduzir_falhas_da_manifestacao_em_mensagem(web_qa, monkeypatch, excecao, esperado):
    did = _resumo(web_qa, 2)

    def falha(*a, **k):
        raise excecao
    monkeypatch.setattr(dfe_web, "_manifestar_um", falha)
    r = web_qa.post(f"/dfe/{did}/manifestar", data={"tipo": "confirmar"}, follow_redirects=True)
    assert r.status_code == 200 and esperado in _toast(r) and _toast(r)


def test_deve_repassar_a_justificativa_so_para_operacao_nao_realizada(web_qa, monkeypatch):
    did = _resumo(web_qa, 2)
    vistos = []
    monkeypatch.setattr(dfe_web, "_manifestar_um", lambda ctx, rid, tipo, just: vistos.append((tipo, just)) or (True, 135, "ok", 0))
    web_qa.post(f"/dfe/{did}/manifestar", data={"tipo": "nao_realizada", "justificativa": "  mercadoria não chegou ao destino  "})
    web_qa.post(f"/dfe/{did}/manifestar", data={"tipo": "ciencia", "justificativa": "ignorada"})
    web_qa.post(f"/dfe/{did}/manifestar", data={"tipo": "nao_realizada", "justificativa": "   "})
    assert vistos == [("nao_realizada", "mercadoria não chegou ao destino"), ("ciencia", None), ("nao_realizada", None)]


def test_deve_avisar_sem_certificado_ao_manifestar_de_verdade(web_qa):
    did = _resumo(web_qa, 2)
    r = web_qa.post(f"/dfe/{did}/manifestar", data={"tipo": "ciencia"}, follow_redirects=True)
    assert "certificado digital" in _toast(r)                                    # caminho real: sem mock, sem certificado
    with env_commit(web_qa.empresa.id) as env:
        assert env["dfe.documento"].browse([did]).manifestacao is None
