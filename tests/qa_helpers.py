"""Apoio dos testes de QA que precisam de dados *confirmados de verdade* (concorrência e HTTP).

``empresa_isolada`` cria uma empresa + usuário só para o teste e apaga tudo ao final, para não sujar as
empresas de demonstração (A, B e C) que os outros testes contam.
"""

from __future__ import annotations

import os
import uuid

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from mooduo import db

SENHA_QA = "qa-senha-1"


def _admin():
    return psycopg.connect(make_conninfo(os.environ["MOODUO_ADMIN_DATABASE_URL"], dbname=os.environ["MOODUO_DB_NAME"]),
                           autocommit=True)


def env_commit(cid):
    """Environment que confirma (commit) ao sair do bloco, como as telas fazem."""
    return db.pooled_env(user_id=None, company_id=cid, company_ids=[cid])


@pytest.fixture()
def empresa_isolada(database):
    from mooduo.security import hash_password
    from mooduo.seed import cnpj_com_dv

    cid, uid = uuid.uuid4(), uuid.uuid4()
    login = f"qa{uid.hex[:8]}"
    adm = _admin()
    grupo = adm.execute("SELECT id FROM core_company_group LIMIT 1").fetchone()[0]
    base = f"9{uuid.uuid4().int % 10**11:011d}"
    adm.execute("""INSERT INTO core_company (id, group_id, cnpj, razao_social, nome_fantasia, segmento, uf, municipio_ibge,
                       regime_tributario)
                   VALUES (%s,%s,%s,'QA Isolada Ltda','Empresa QA','servicos','AM','1302603','simples')""",
                (cid, grupo, cnpj_com_dv(base)))
    adm.execute("INSERT INTO core_user (id, login, nome, password_hash, company_id) VALUES (%s,%s,%s,%s,%s)",
                (uid, login, "Usuário QA", hash_password(SENHA_QA), cid))
    adm.execute("INSERT INTO core_user_company (user_id, company_id) VALUES (%s,%s)", (uid, cid))
    adm.execute("INSERT INTO sync_node_company (node_id, company_id) SELECT id, %s FROM core_node LIMIT 1", (cid,))
    ctx = type("EmpresaQA", (), {"id": cid, "user_id": uid, "login": login, "senha": SENHA_QA})()
    yield ctx
    adm.execute("SET session_replication_role = replica")
    tabelas = [r[0] for r in adm.execute(
        """SELECT table_name FROM information_schema.columns WHERE column_name='company_id' AND table_schema='public'
           AND table_name <> 'core_company'""")]
    for t in tabelas:
        adm.execute(f'DELETE FROM "{t}" WHERE company_id = %s', (cid,))
    adm.execute("DELETE FROM core_user WHERE id = %s", (uid,))
    adm.execute("DELETE FROM core_company WHERE id = %s", (cid,))
    adm.execute("SET session_replication_role = origin")
    adm.close()


@pytest.fixture()
def web_qa(empresa_isolada):
    """TestClient já logado como o usuário da empresa isolada."""
    from fastapi.testclient import TestClient

    from mooduo.web.app import app

    with TestClient(app) as c:
        r = c.post("/login", data={"login": empresa_isolada.login, "senha": empresa_isolada.senha}, follow_redirects=False)
        assert r.status_code == 303, "login do usuário de QA falhou"
        c.empresa = empresa_isolada
        yield c
