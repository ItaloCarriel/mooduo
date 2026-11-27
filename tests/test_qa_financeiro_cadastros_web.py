"""QA — cadastros financeiros pela tela (bancos, contas bancárias, diários, plano de contas, grupos).

CRUD completo por HTTP: criar, ler, alterar, campos obrigatórios, duplicidade e isolamento por empresa.
Usa empresa isolada com dados confirmados (tests/qa_helpers.py). Casos em docs/qa/financeiro.md.
"""

from __future__ import annotations

import re
import uuid

import pytest

from mooduo.orm import Filter
from tests.qa_helpers import empresa_isolada, env_commit, web_qa  # noqa: F401  (fixtures)


def _criar(web, base, dados):
    """POST de criação; devolve (resposta, id do registro criado ou None)."""
    r = web.post(base, data=dados, follow_redirects=False)
    achou = re.search(re.escape(base) + r"/([0-9a-f-]{36})", r.headers.get("location", ""))
    return r, (uuid.UUID(achou.group(1)) if achou else None)


def _obter(cid, modelo, rid):
    with env_commit(cid) as env:
        rec = env[modelo].browse([rid])
        return dict(rec._records[0]) if rec else None


# ------------------------------------------------------------------ bancos
def test_banco_deve_ser_criado_lido_e_alterado_pela_tela(web_qa):
    cid = web_qa.empresa.id
    # Arrange / Act: criar
    r, rid = _criar(web_qa, "/financeiro/bancos", {"codigo": "741", "nome": "Banco QA"})
    # Assert
    assert r.status_code == 303 and rid is not None
    assert _obter(cid, "fin.banco", rid)["nome"] == "Banco QA"
    assert "Banco QA" in web_qa.get(f"/financeiro/bancos/{rid}").text
    assert "Banco QA" in web_qa.get("/financeiro/bancos").text
    # Act: alterar
    r = web_qa.post(f"/financeiro/bancos/{rid}", data={"codigo": "741", "nome": "Banco QA Alterado"}, follow_redirects=False)
    assert r.status_code == 303 and _obter(cid, "fin.banco", rid)["nome"] == "Banco QA Alterado"


@pytest.mark.parametrize("dados", [{"codigo": "", "nome": "Sem código"}, {"codigo": "999", "nome": ""}, {}])
def test_banco_sem_campo_obrigatorio_deve_reabrir_o_formulario_com_erro(web_qa, dados):
    r, rid = _criar(web_qa, "/financeiro/bancos", dados)
    assert rid is None and r.status_code == 200                       # volta ao formulário (não vira 500)
    with env_commit(web_qa.empresa.id) as env:
        assert env["fin.banco"].search_count(Filter.eq("codigo", dados.get("codigo", "x") or "x")) == 0


def test_banco_de_outra_empresa_nao_deve_abrir(web_qa):
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    _r, rid = _criar(web_qa, "/financeiro/bancos", {"codigo": "742", "nome": "Banco só da QA"})
    with TestClient(app) as ana:
        ana.post("/login", data={"login": "ana", "senha": "mooduo"})
        r = ana.get(f"/financeiro/bancos/{rid}", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/financeiro/bancos"
        assert "Banco só da QA" not in ana.get("/financeiro/bancos").text


# ------------------------------------------------------------------ contas bancárias e diários
def test_conta_bancaria_deve_montar_o_nome_ao_salvar_pela_tela(web_qa):
    cid = web_qa.empresa.id
    _r, bid = _criar(web_qa, "/financeiro/bancos", {"codigo": "756", "nome": "Sicoob QA"})
    r, rid = _criar(web_qa, "/financeiro/contas-bancarias", {
        "banco_id": str(bid), "agencia": "3001", "numero_conta": "123", "digito": "4", "tipo_conta": "corrente"})
    assert rid is not None, r.text[:300]
    assert _obter(cid, "fin.conta_bancaria", rid)["nome"] == "Sicoob QA | AG: 3001 | CC:123-4"


def test_diario_deve_ser_criado_com_tipo_e_codigo_e_exigir_os_dois(web_qa):
    cid = web_qa.empresa.id
    r, rid = _criar(web_qa, "/financeiro/diarios", {"codigo": "BQA", "nome": "Banco QA", "tipo": "banco"})
    assert rid is not None and _obter(cid, "fin.diario", rid)["tipo"] == "banco"
    r, rid2 = _criar(web_qa, "/financeiro/diarios", {"codigo": "", "nome": "Sem código", "tipo": "banco"})
    assert rid2 is None and r.status_code == 200
    r, rid3 = _criar(web_qa, "/financeiro/diarios", {"codigo": "XX", "nome": "Tipo inválido", "tipo": "inexistente"})
    assert rid3 is None


def test_diario_com_codigo_duplicado_deve_ser_tratado_sem_erro_500(web_qa):
    _criar(web_qa, "/financeiro/diarios", {"codigo": "DUP", "nome": "Primeiro", "tipo": "geral"})
    r, rid = _criar(web_qa, "/financeiro/diarios", {"codigo": "DUP", "nome": "Segundo", "tipo": "geral"})
    assert r.status_code in (200, 303)                                 # aceita ou recusa com mensagem, nunca 500


# ------------------------------------------------------------------ plano de contas e grupos
def test_conta_do_plano_deve_ser_criada_com_grupo_calculado_e_exigir_tipo(web_qa):
    cid = web_qa.empresa.id
    _r, gid = _criar(web_qa, "/financeiro/grupos", {"nome": "ATIVO QA", "prefixo_inicial": "7"})
    assert gid is not None and _obter(cid, "fin.grupo_conta", gid)["prefixo_final"] == "7"
    r, rid = _criar(web_qa, "/financeiro/contas", {"codigo": "7.01.001", "nome": "Conta QA", "tipo": "asset_cash"})
    assert rid is not None, r.text[:300]
    conta = _obter(cid, "fin.conta", rid)
    assert conta["grupo_id"] == gid and conta["conciliavel"] is False and conta["traz_saldo_inicial"] is True
    r, rec = _criar(web_qa, "/financeiro/contas", {"codigo": "7.01.003", "nome": "A receber QA", "tipo": "asset_receivable"})
    assert rec is not None and _obter(cid, "fin.conta", rec)["conciliavel"] is True       # a receber concilia sempre
    r, sem_tipo = _criar(web_qa, "/financeiro/contas", {"codigo": "7.01.002", "nome": "Sem tipo"})
    assert sem_tipo is None and r.status_code == 200
    r, sem_cod = _criar(web_qa, "/financeiro/contas", {"codigo": "  ", "nome": "Sem código", "tipo": "income"})
    assert sem_cod is None and r.status_code == 200


def test_grupo_com_prefixo_final_menor_que_o_inicial_deve_ser_recusado(web_qa):
    r, gid = _criar(web_qa, "/financeiro/grupos", {"nome": "Invertido", "prefixo_inicial": "5", "prefixo_final": "2"})
    assert gid is None and r.status_code == 200


def test_grupo_sem_nome_deve_ser_recusado(web_qa):
    r, gid = _criar(web_qa, "/financeiro/grupos", {"nome": "  ", "prefixo_inicial": "8"})
    assert gid is None and r.status_code == 200


def test_listas_e_formularios_novos_do_financeiro_abrem(web_qa):
    for base in ("/financeiro/bancos", "/financeiro/contas-bancarias", "/financeiro/diarios", "/financeiro/contas",
                 "/financeiro/grupos"):
        assert web_qa.get(base).status_code == 200, base
        assert web_qa.get(base + "/novo").status_code == 200, base
