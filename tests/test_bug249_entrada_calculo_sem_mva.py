"""Bug #249: a ficha da entrada dava 500 quando o cálculo do item tinha modo (AT/ST) mas parou antes do MVA.

O cálculo para cedo, com ``modo`` preenchido e sem ``mva``/``base_mva``/``icms_cheio``, quando o produto não é
tributado no estado (AT não se aplica) ou quando não há MVA cadastrado. A aba "Cálculo" acessava ``c.mva`` direto.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from mooduo import db
from mooduo.addons.mooduo_dfe import servico as S
from mooduo.addons.mooduo_dfe.sefaz import resposta
from tests.test_entrada import CHAVE, nfe_xml

NSU = "000000000009249"

# o que importacao.impostos_do_item grava nos dois retornos antecipados que têm modo
PARCIAIS = [
    {"grupo": "Grupo teste", "modo": "antecipacao", "base": "100.00", "aliq_nf": "12", "icms_proprio": "12.00",
     "interestadual": True, "motivo": "Produto não tributado no estado: a antecipação (AT) não se aplica."},
    {"grupo": "Grupo teste", "modo": "st", "base": "100.00", "aliq_nf": "12", "icms_proprio": "12.00",
     "interestadual": True, "motivo": "Sem MVA cadastrado para o NCM/CEST (grupo de tributação): a apuração não é calculada."},
]


@pytest.fixture(scope="module")
def web():
    from mooduo.web.app import app

    with TestClient(app) as c:
        yield c


def _env(conn, companies):
    return db.env_transaction(conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]])


def test_ficha_abre_com_calculo_sem_mva(web, conn, companies):
    web.post("/login", data={"login": "ana", "senha": "mooduo"})
    with _env(conn, companies) as env:
        S.gravar_documento(env, "nfe", resposta.Documento(NSU, "procNFe_v4.00.xsd", nfe_xml().encode()))
        did = env.conn.execute("SELECT id FROM dfe_documento WHERE nsu = %s", (NSU,)).fetchone()[0]
    try:
        r = web.post("/entrada/iniciar", data={"documento_id": str(did)}, follow_redirects=False)
        assert r.status_code in (302, 303)
        base = r.headers["location"]
        assert web.get(base).status_code == 200
        nid = base.rstrip("/").rsplit("/", 1)[-1]
        with _env(conn, companies) as env:
            ids = [x[0] for x in env.conn.execute(
                "SELECT id FROM entrada_item WHERE nota_id = %s ORDER BY id", (nid,)).fetchall()]
            assert ids
            for k, iid in enumerate(ids):
                env.conn.execute("UPDATE entrada_item SET calculo = %s::jsonb WHERE id = %s",
                                 (json.dumps(PARCIAIS[k % len(PARCIAIS)]), iid))
        resp = web.get(base)
        assert resp.status_code == 200, resp.text[:2000]
        t = resp.text
        assert "Produto não tributado no estado" in t
        assert "ICMS AT" in t and "—" in t
    finally:
        with _env(conn, companies) as env:
            env.conn.execute("DELETE FROM entrada_nota WHERE chave = %s", (CHAVE,))
            env.conn.execute("DELETE FROM dfe_documento WHERE nsu = %s", (NSU,))
            # o fornecedor e os produtos cadastrados sozinhos pela entrada não podem vazar para os outros testes
            env.conn.execute("WITH r AS (DELETE FROM catalogo_produto_referencia_fornecedor WHERE referencia IN ('RC25', 'SAL1') "
                             "RETURNING produto_id) DELETE FROM core_produto WHERE id IN (SELECT produto_id FROM r) "
                             "OR sku IN ('RC25', 'SAL1')")
            env.conn.execute("DELETE FROM core_parceiro WHERE cpf_cnpj IN ('12345678000195', '12.345.678/0001-95')")
            env.conn.execute("DELETE FROM fiscal_cest WHERE codigo = '1700100'")
            env.conn.execute("DELETE FROM fiscal_ncm WHERE codigo IN ('23099090', '25010020')")
