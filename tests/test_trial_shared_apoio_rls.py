"""Prova PostgreSQL das tabelas de apoio editáveis e grades de duas origens."""
from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest
from mooduo import trial_shared as T
from mooduo.orm import Environment
from mooduo.security import hash_password
from tests.qa_helpers import _admin


def test_apoio_trial_sem_globais_e_grades_cruzadas(conn, companies, monkeypatch):
    a, b = companies["A"], companies["B"]
    ua, ub, normal = uuid4(), uuid4(), uuid4()
    with _admin() as adm:
        agora = adm.execute("SELECT statement_timestamp()").fetchone()[0]
        senha = hash_password("senha-ficticia-qa")
        for u, c, trial in ((ua, a, True), (ub, b, True), (normal, b, False)):
            adm.execute("""INSERT INTO core_user(id,login,nome,password_hash,company_id,trial_controlado)
                           VALUES (%s,%s,'QA',%s,%s,%s)""",
                        (u, "qa-" + u.hex, senha, c, trial))
            adm.execute("INSERT INTO core_user_company(user_id,company_id) VALUES (%s,%s)", (u, c))
            if trial:
                adm.execute("""INSERT INTO core_trial_grant
                    (request_id,user_id,company_id,modulos,estado,inicio,expira)
                    VALUES (%s,%s,%s,ARRAY['mooduo_pos_retail'],'ativo',%s,%s)""",
                            (uuid4(), u, c, agora, agora + T.DURACAO))
    monkeypatch.setenv(T.FLAG, "1")
    try:
        with conn.transaction(force_rollback=True):
            def contexto(u, c, cs):
                Environment(conn, user_id=u, company_id=c, company_ids=cs).apply_db_context()

            contexto(None, a, [a, b])
            registros = {}

            def inserir(tabela, **campos):
                # Nomes de tabela/campo são constantes internas da fixture.
                pid = uuid4()
                campos = {"id": pid, **campos}
                conn.execute(
                    f"INSERT INTO {tabela} ({','.join(campos)}) VALUES ({','.join(['%s'] * len(campos))})",
                    tuple(campos.values()),
                )
                return pid

            # Criar as mesmas hierarquias nas duas empresas e em cadastros
            # globais editáveis (não confundir com dados públicos certificados).
            for c in (a, b, None):
                r = registros[c] = {}
                tag = "QA-" + uuid4().hex
                base = {"company_id": c, "hlc": "qa"}
                for t in ("fiscal_grupo_tributacao", "catalogo_fabricante", "catalogo_marca",
                          "catalogo_linha", "catalogo_categoria", "catalogo_tipo_produto",
                          "clientes_classe_fiscal", "clientes_classe"):
                    r[t] = inserir(t, nome=tag, **base)
                r["catalogo_sublinha"] = inserir("catalogo_sublinha", nome=tag,
                                                 linha_id=r["catalogo_linha"], **base)
                r["fiscal_ncm"] = inserir("fiscal_ncm", codigo=f"99{uuid4().int % 10**6:06d}",
                                          descricao=tag, **base)
                r["fiscal_cest"] = inserir("fiscal_cest", codigo=f"99{uuid4().int % 10**5:05d}",
                                           descricao=tag, ncm_id=r["fiscal_ncm"], **base)
                r["clientes_grupo"] = inserir("clientes_grupo", descricao=tag, **base)
                r["clientes_pais"] = inserir("clientes_pais", nome=tag, codigo=tag, **base)
                r["clientes_estado"] = inserir("clientes_estado", nome=tag, codigo=tag,
                                               pais_id=r["clientes_pais"], **base)
                r["clientes_cidade"] = inserir("clientes_cidade", nome=tag, codigo_ibge=f"99{uuid4().int % 10**5:05d}",
                                               pais_id=r["clientes_pais"],
                                               estado_id=r["clientes_estado"], **base)
                r["core_produto"] = inserir("core_produto", sku=tag, nome=tag, **base)
                r["core_parceiro"] = inserir("core_parceiro", nome=tag, **base)
                if c is not None:
                    r["clientes_avulso"] = inserir("clientes_avulso", nome=tag, **base)

            # O compartilhamento nativo deve continuar válido para o normal.
            tabelas = tuple(t for t in registros[a] if t not in
                            {"core_produto", "core_parceiro", "clientes_avulso"})
            for t in tabelas:
                modelo = t.replace("_", ".", 1)
                for dono, alvo in ((a, b), (b, a)):
                    inserir_compart = """INSERT INTO core_compartilhamento(model,record_id,company_id)
                                         VALUES (%s,%s,%s)"""
                    conn.execute(inserir_compart, (modelo, registros[dono][t], alvo))

            # Grades com pai próprio, mas segundo vínculo alheio.
            grades = {}
            for c, outro in ((a, b), (b, a)):
                r, s = registros[c], registros[outro]
                for tabela, pai, segunda, id_pai, id_proprio, id_alheio, extras in (
                    ("catalogo_produto_preco_filial", "produto_id", "filial_id",
                     r["core_produto"], c, outro, {"varejo_valor": 1}),
                    ("catalogo_produto_referencia_fornecedor", "produto_id", "fornecedor_id",
                     r["core_produto"], r["core_parceiro"], s["core_parceiro"], {"referencia": "QA"}),
                    ("clientes_classe_item", "classe_id", "produto_id",
                     r["clientes_classe"], r["core_produto"], s["core_produto"], {}),
                    ("clientes_referencia_colaborador", "pessoa_id", "colaborador_id",
                     r["core_parceiro"], r["core_parceiro"], s["core_parceiro"], {}),
                ):
                    principal = {pai: id_pai, **extras}
                    grades[c, tabela] = (
                        inserir(tabela, **principal, **{segunda: id_proprio}),
                        inserir(tabela, **principal, **{segunda: id_alheio}),
                        principal, segunda, id_alheio,
                    )

            def visiveis(t, ids):
                return {x[0] for x in conn.execute(
                    f"SELECT id FROM {t} WHERE id=ANY(%s)", (ids,)).fetchall()}

            contexto(normal, b, [b])

            # O ramo sem empresa de linha é avaliado uma única vez por
            # comando. Sem medir tempo de runner; a prova é o plano real.
            def nos(plano):
                yield plano
                for filho in plano.get("Plans", []):
                    yield from nos(filho)

            for t in ("core_produto", "fiscal_ncm", "clientes_cidade",
                      "catalogo_produto_referencia_fornecedor", "clientes_classe_item"):
                plano = conn.execute(
                    f"EXPLAIN (ANALYZE, VERBOSE, FORMAT JSON) SELECT count(*) FROM {t}"
                ).fetchone()[0][0]["Plan"]
                init = [n for n in nos(plano) if n.get("Parent Relationship") == "InitPlan"
                        and "core_trial_catalogo_empresa_permitida(NULL::uuid)" in str(n.get("Output", []))]
                assert init and any(n.get("Actual Loops") == 1 for n in init), t

            for t in tabelas:
                ids = [registros[c][t] for c in (a, b, None)]
                assert visiveis(t, ids) == set(ids), t
            for (c, t), (ok, cruzado, *_r) in grades.items():
                if c == b:
                    assert visiveis(t, [ok, cruzado]) == {ok, cruzado}, t

            for u, c, outro in ((ua, a, b), (ub, b, a)):
                contexto(u, c, [c])
                for t in (*tabelas, "clientes_avulso"):
                    proprio, alheio = registros[c][t], registros[outro][t]
                    ids = [proprio, alheio]
                    if t != "clientes_avulso":
                        ids.append(registros[None][t])
                    assert visiveis(t, ids) == {proprio}, t
                    assert conn.execute(f"UPDATE {t} SET hlc='qa2' WHERE id=%s",
                                        (proprio,)).rowcount == 1, t
                    assert conn.execute(f"DELETE FROM {t} WHERE id=%s",
                                        (alheio,)).rowcount == 0, t
                    with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                        conn.execute(f"UPDATE {t} SET company_id=%s WHERE id=%s",
                                     (outro, proprio))
                for (dono, t), (ok, cruzado, principal, segunda, id_alheio) in grades.items():
                    if dono == c:
                        assert visiveis(t, [ok, cruzado]) == {ok}, t
                        assert conn.execute(f"DELETE FROM {t} WHERE id=%s",
                                            (cruzado,)).rowcount == 0, t
                        with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                            inserir(t, **principal, **{segunda: id_alheio})

            contexto(ua, a, [a])
            with _admin() as adm:
                antes = agora - T.DURACAO - timedelta(seconds=1)
                adm.execute("UPDATE core_trial_grant SET inicio=%s,expira=%s WHERE user_id=%s",
                            (antes, antes + T.DURACAO, ua))
            for t in (*tabelas, "clientes_avulso"):
                assert visiveis(t, [registros[a][t]]) == set(), t
            contexto(ub, b, [b])
            for t in (*tabelas, "clientes_avulso"):
                assert visiveis(t, [registros[b][t]]) == {registros[b][t]}, t
            contexto(None, a, [a, b])
    finally:
        monkeypatch.delenv(T.FLAG, raising=False)
        with _admin() as adm:
            ids = [ua, ub, normal]
            adm.execute("DELETE FROM core_trial_grant WHERE user_id=ANY(%s)", (ids,))
            adm.execute("DELETE FROM core_user_company WHERE user_id=ANY(%s)", (ids,))
            adm.execute("DELETE FROM core_user WHERE id=ANY(%s)", (ids,))
