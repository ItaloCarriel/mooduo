"""Catálogo: PostgreSQL real, somente fixture sintética e transações reversíveis."""

from uuid import uuid4

import psycopg
import pytest

from mooduo.addons.mooduo_treinamentos import acesso as A
from mooduo.addons.mooduo_treinamentos import conteudo as C
from mooduo.addons.mooduo_treinamentos import cursos as T
from mooduo.orm import AccessError, Environment
from tests.msg_helpers import como, usuario, voltar


def _ligar(env, cid):
    env.conn.execute(
        """INSERT INTO core_company_module(company_id,module,ativo,origem) VALUES (%s,%s,true,'manual')
                        ON CONFLICT(company_id,module) DO UPDATE SET ativo=true""",
        (cid, A.MODULO),
    )


def _ator(env, tag, admin=False, instrutor=False):
    uid = usuario(env, tag + uuid4().hex[:10], env.company_id, admin=admin)
    if instrutor:
        env.conn.execute(
            """INSERT INTO acesso_usuario_grupo(user_id,grupo_id) SELECT %s,id FROM acesso_grupo
                            WHERE categoria=%s AND nome='Instrutor' ON CONFLICT DO NOTHING""",
            (uid, A.APP),
        )
    return como(env, uid)


def _conteudo(env, cid):
    v = T.detalhe(env, cid)["versao"]
    sid = T.salvar_secao(env, cid, v["id"], v["revisao"], {"titulo": "Introdução", "ordem": 10})
    v = T.detalhe(env, cid)["versao"]
    lid = T.salvar_licao(
        env,
        cid,
        v["id"],
        v["revisao"],
        {
            "secao_id": sid,
            "titulo": "Primeira lição",
            "ordem": 10,
            "tipo": "artigo",
            "texto": "<p>Aprenda.</p>",
            "obrigatoria": "1",
        },
    )
    return v["id"], sid, lid


def _pub(env, cid):
    v = T.detalhe(env, cid)["versao"]
    T.publicar(env, cid, v["id"], v["revisao"])
    return v["id"]


def test_catalogo_versoes_conteudo_e_auditoria(make_env, companies, monkeypatch):
    with make_env("A", allowed="AB") as env:
        _ligar(env, companies["A"])
        admin = _ator(env, "trein.admin.", admin=True)
        cid = T.criar(admin, {"titulo": "QA treinamento", "categoria": "Vendas", "tags": "caixa, PDV"})
        v = T.detalhe(admin, cid)["versao"]
        with pytest.raises(C.Erro, match="ao menos uma lição"):
            T.publicar(admin, cid, v["id"], v["revisao"])
        vid, sid, lid = _conteudo(admin, cid)
        with pytest.raises(C.Erro, match="rascunho mudou"):
            T.salvar_secao(admin, cid, vid, 1, {"titulo": "Concorrente"})
        v = T.detalhe(admin, cid)["versao"]
        pdf = b"%PDF-1.4\n%%EOF"
        mid = T.salvar_licao(
            admin, cid, vid, v["revisao"], {"secao_id": sid, "titulo": "Manual", "tipo": "pdf", "ordem": 20}, pdf
        )
        assert T.midia(admin, cid, vid, mid) == (pdf, "application/pdf")
        with monkeypatch.context() as mp:
            mp.setattr(T, "MAX_MIDIAS", len(pdf))
            with pytest.raises(C.Erro, match="100 MB"):
                T.salvar_licao(
                    admin,
                    cid,
                    vid,
                    T.detalhe(admin, cid)["versao"]["revisao"],
                    {"secao_id": sid, "titulo": "Outra", "tipo": "pdf"},
                    pdf,
                )
        with pytest.raises(C.Erro, match="lições antes"):
            T.remover_secao(admin, cid, vid, T.detalhe(admin, cid)["versao"]["revisao"], sid)
        _pub(admin, cid)
        d = T.detalhe(admin, cid)
        assert d["curso"]["estado"] == "publicado" and not d["editavel"] and d["versao"]["publicada_em"]
        with pytest.raises(C.Erro, match="imutável"):
            T.salvar_licao(
                admin,
                cid,
                vid,
                d["versao"]["revisao"],
                {"secao_id": sid, "titulo": "Não", "tipo": "artigo", "texto": "X"},
                lid=lid,
            )
        with pytest.raises(psycopg.errors.CheckViolation), admin.conn.transaction():
            admin.conn.execute("UPDATE trein_licao SET titulo=%s WHERE id=%s", ("Não", lid))
        v2 = T.nova_versao(admin, cid)
        d2 = T.detalhe(admin, cid)
        assert d2["versao"]["id"] == v2 and d2["versao"]["numero"] == 2 and d2["editavel"]
        assert d2["curso"]["publicada_id"] == vid
        copia = d2["secoes"][0]["licoes"][1]
        assert T.midia(admin, cid, v2, copia["id"]) == (pdf, "application/pdf")
        assert copia["id"] != mid
        with pytest.raises(C.Erro, match="Já existe"):
            T.nova_versao(admin, cid)
        dupl = T.duplicar(admin, cid, vid)
        assert T.detalhe(admin, dupl)["curso"]["estado"] == "rascunho"
        assert T.detalhe(admin, dupl)["versao"]["titulo"].endswith("(cópia)")
        T.arquivar(admin, cid)
        assert T.detalhe(admin, cid, vid)["curso"]["estado"] == "arquivado"
        assert T.midia(admin, cid, vid, mid) == (pdf, "application/pdf")
        assert {e["acao"] for e in T.detalhe(admin, cid)["eventos"]} >= {
            "criar",
            "secao",
            "licao",
            "publicar",
            "nova_versao",
            "arquivar",
        }
        with pytest.raises(C.Erro, match="arquivado"):
            T.salvar_secao(admin, cid, v2, d2["versao"]["revisao"], {"titulo": "Não"})
        with pytest.raises(psycopg.errors.CheckViolation), admin.conn.transaction():
            admin.conn.execute("DELETE FROM trein_evento WHERE curso_id=%s", (cid,))


def test_isolamento_papel_empresa_e_modulo(make_env, companies):
    with make_env("A", allowed="AB") as env:
        _ligar(env, companies["A"])
        _ligar(env, companies["B"])
        admin = _ator(env, "trein.admin.", admin=True)
        voltar(env)
        instrutor = _ator(env, "trein.inst.", instrutor=True)
        voltar(env)
        comum = _ator(env, "trein.comum.")
        with pytest.raises(AccessError):
            T.listar(comum)
        admin.apply_db_context()
        seu = T.criar(admin, {"titulo": "Seu curso", "responsavel_id": str(instrutor.user_id)})
        outro = T.criar(admin, {"titulo": "Outro curso"})
        instrutor.apply_db_context()
        assert [c["id"] for c in T.listar(instrutor)[0]] == [seu]
        with pytest.raises(LookupError):
            T.detalhe(instrutor, outro)
        v = T.detalhe(instrutor, seu)["versao"]
        with pytest.raises(AccessError):
            T.editar(instrutor, seu, v["id"], v["revisao"], {"titulo": "Nova", "responsavel_id": str(admin.user_id)})
        voltar(env)
        env.conn.execute(
            "INSERT INTO core_user_company(user_id,company_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
            (admin.user_id, companies["B"]),
        )
        b = Environment(
            env.conn,
            user_id=admin.user_id,
            company_id=companies["B"],
            company_ids=[companies["A"], companies["B"]],
            node_id=env.node_id,
            node_tag=env.node_tag,
        )
        b.apply_db_context()
        estrangeiro = T.criar(b, {"titulo": "Outra empresa"})
        admin.apply_db_context()
        with pytest.raises(LookupError):
            T.detalhe(admin, estrangeiro)
        with pytest.raises(LookupError):
            T.duplicar(admin, estrangeiro)
        env.conn.execute("SELECT set_config('mooduo.allowed_company_ids',%s,true)", ("{" + str(companies["A"]) + "}",))
        assert not env.conn.execute("SELECT 1 FROM trein_curso WHERE id=%s", (estrangeiro,)).fetchone()
        admin.apply_db_context()
        with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
            env.conn.execute(
                "INSERT INTO trein_secao(id,company_id,curso_id,versao_id,titulo,ordem) VALUES (%s,%s,%s,%s,%s,1)",
                (uuid4(), companies["B"], seu, v["id"], "Fraude"),
            )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), env.conn.transaction():
            env.conn.execute(
                "INSERT INTO trein_versao(id,company_id,curso_id,numero,titulo) VALUES (%s,%s,%s,1,%s)",
                (uuid4(), companies["B"], seu, "Empresa incompatível"),
            )
        env.conn.execute(
            "DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (SELECT id FROM acesso_grupo WHERE categoria=%s)",
            (instrutor.user_id, A.APP),
        )
        instrutor.apply_db_context()
        with pytest.raises(AccessError):
            T.detalhe(instrutor, seu)
        admin.apply_db_context()
        env.conn.execute("UPDATE core_user SET portal=true WHERE id=%s", (admin.user_id,))
        with pytest.raises(AccessError):
            T.listar(admin)
        env.conn.execute("UPDATE core_user SET portal=false WHERE id=%s", (admin.user_id,))
        env.conn.execute(
            "UPDATE core_company_module SET ativo=false WHERE company_id=%s AND module=%s", (companies["A"], A.MODULO)
        )
        with pytest.raises(AccessError):
            T.listar(admin)


def test_pre_requisito_circular_nao_publica(make_env, companies):
    with make_env("A") as env:
        _ligar(env, companies["A"])
        admin = _ator(env, "trein.ciclo.", admin=True)
        b = T.criar(admin, {"titulo": "B"})
        _conteudo(admin, b)
        _pub(admin, b)
        a = T.criar(admin, {"titulo": "A"}, requisitos=[str(b)])
        _conteudo(admin, a)
        _pub(admin, a)
        v2 = T.nova_versao(admin, b)
        v = T.detalhe(admin, b)["versao"]
        T.editar(admin, b, v2, v["revisao"], {"titulo": "B"}, requisitos=[str(a)])
        with pytest.raises(C.Erro, match="ciclo"):
            _pub(admin, b)
        assert T.detalhe(admin, b)["versao"]["publicada_em"] is None
        assert T.detalhe(admin, b)["curso"]["publicada_id"] != v2


def test_http_catalogo_csrf_e_mobile(database, companies):
    """Fluxo pelo mesmo login, middleware e templates usados no ERP."""
    from fastapi.testclient import TestClient

    from mooduo import db
    from mooduo.addons.mooduo_core import segmentos
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as W

    # A flag é temporária e a empresa é exclusivamente do banco de teste.
    with db.init_pool().connection() as conn:
        with conn.transaction():
            antigo = conn.execute(
                "SELECT ativo,origem FROM core_company_module WHERE company_id=%s AND module=%s",
                (companies["A"], A.MODULO),
            ).fetchone()
            conn.execute(
                """INSERT INTO core_company_module(company_id,module,ativo,origem) VALUES (%s,%s,true,'manual')
                            ON CONFLICT(company_id,module) DO UPDATE SET ativo=true,origem='manual' """,
                (companies["A"], A.MODULO),
            )
    segmentos.limpar_cache()
    try:
        W.carregar_rotas(A.MODULO)
        W.atualizar_modulos_ativos()
        with TestClient(W.app) as client:
            assert client.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            # A conta de teste inicia na empresa A; se já escolheu outra, use o seletor nativo.
            r = client.get("/treinamentos/cursos/novo")
            assert r.status_code == 200, r.text[:1000]
            assert "Novo curso" in r.text and "data-context-help-title" in r.text
            nome = "QA HTTP " + uuid4().hex[:10]
            r = client.post(
                "/treinamentos/cursos/novo", data={"titulo": nome, "duracao_min": "40"}, follow_redirects=False
            )
            assert r.status_code == 303, r.text[:1000]
            local = r.headers["location"]
            cid = local.rsplit("/", 1)[-1]
            r = client.get(local)
            assert r.status_code == 200 and nome in r.text and "Conteúdo" in r.text
            api = "/api/treinamentos/cursos/" + cid
            d = client.get(api).json()["dados"]
            v = d["versao"]
            ed = local + "/versoes/" + v["id"]
            r = client.post(
                ed + "/secao/novo",
                data={"revisao": str(v["revisao"]), "titulo": "Seção QA", "ordem": "10"},
                follow_redirects=False,
            )
            assert r.status_code == 303, r.text[:1000]
            d = client.get(api).json()["dados"]
            sid = d["secoes"][0]["id"]
            v = d["versao"]
            assert client.get(ed + "/licao/novo?secao=" + sid).status_code == 200
            pdf = b"%PDF-1.4\n%%EOF"
            r = client.post(
                ed + "/licao/novo",
                data={
                    "revisao": str(v["revisao"]),
                    "secao_id": sid,
                    "titulo": "PDF QA",
                    "ordem": "10",
                    "tipo": "pdf",
                    "obrigatoria": "1",
                },
                files={"arquivo": ("qa.pdf", pdf, "application/pdf")},
                follow_redirects=False,
            )
            assert r.status_code == 303, r.text[:1000]
            d = client.get(api).json()["dados"]
            lid = d["secoes"][0]["licoes"][0]["id"]
            v = d["versao"]
            mid = client.get(ed + "/licao/" + lid + "/arquivo")
            assert mid.status_code == 200 and mid.content == pdf and mid.headers["cache-control"] == "private, no-store"
            assert "attachment" in mid.headers["content-disposition"]
            client.sem_csrf_auto = True
            r = client.post(api + "/acoes/publicar", json={"versao_id": v["id"], "revisao": v["revisao"]})
            assert r.status_code == 403
            r = client.post(
                api + "/acoes/publicar",
                json={"versao_id": v["id"], "revisao": v["revisao"]},
                headers={"Authorization": "Bearer nao-e-credencial-do-erp"},
            )
            assert r.status_code == 403
            client.sem_csrf_auto = False
            r = client.post(api + "/acoes/publicar", json={"versao_id": v["id"], "revisao": v["revisao"]})
            assert r.status_code == 200 and r.json()["ok"], r.text[:1000]
            assert "v1" in client.get(local).text
            client.cookies.set("o_cel", "1")
            r = client.get("/treinamentos/cursos?view=list&q=" + nome)
            assert r.status_code == 200 and "o-kanban-record" in r.text and '<table class="o-list">' not in r.text
            assert client.post(api + "/acoes/arquivar", json={}).status_code == 200
        with TestClient(W.app) as anon:
            r = anon.get(api, follow_redirects=False)
            assert r.status_code in (302, 303, 401, 403)
            assert nome not in r.text
    finally:
        with db.init_pool().connection() as conn:
            with conn.transaction():
                if antigo:
                    conn.execute(
                        "UPDATE core_company_module SET ativo=%s,origem=%s WHERE company_id=%s AND module=%s",
                        (*antigo, companies["A"], A.MODULO),
                    )
                else:
                    conn.execute(
                        "DELETE FROM core_company_module WHERE company_id=%s AND module=%s", (companies["A"], A.MODULO)
                    )
        segmentos.limpar_cache()
