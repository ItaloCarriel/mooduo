from uuid import uuid4

from mooduo.orm import operacoes as O
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_compra_manual_http_rejeita_preco_sem_grupo_e_revogado(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "MAN-WEB-QA-" + uuid4().hex[:8]
    with env_commit(cid) as env:
        pid = env["core.produto"].create({"sku": tag, "nome": tag, "preco_base": 100}).id
    rota = f"/estoque/lancar?tipo=entrada&item={pid}"
    dados = {"tipo": "entrada", "item": str(pid), "motivo": "compra", "quantidade": "2",
             "custo_unitario": "47,25"}
    try:
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        with env_commit(cid) as env:
            gid = O.grupos_custo_parcial_do_lab(env.conn)["estoque.informar_custo"]
        r = web_qa.get(rota)
        assert r.status_code == 200 and 'name="custo_unitario"' not in r.text
        assert web_qa.post("/estoque/lancar", data=dados, follow_redirects=False).status_code == 403
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gid))
        r = web_qa.get(rota)
        assert r.status_code == 200 and 'name="custo_unitario"' in r.text
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gid))
        r = web_qa.post("/estoque/lancar", data=dados, follow_redirects=False)
        assert r.status_code == 403 and "compra manual" in r.text
        with env_commit(cid) as env:
            assert env.conn.execute("SELECT count(*) FROM estoque_movimento WHERE produto_id=%s", (pid,)).fetchone()[0] == 0
    finally:
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
        with env_commit(cid) as env:
            env["core.produto"].browse(pid).archive()
