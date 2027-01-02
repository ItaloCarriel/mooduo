"""O formulário e importador nativos aplicam o direito contábil, em DB descartável."""
import re
from uuid import uuid4

from mooduo.orm import operacoes as O
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_formulario_e_importacao_regra_contabil(web_qa, monkeypatch):  # noqa: F811
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    gid = uuid4()
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        direito = O.grupos_regras_contabeis_parcial_do_lab(env.conn)["financeiro.ajustar_regra_contabil"]
        conta = env["fin.conta"].create({"codigo": "9.99.91.001", "nome": "QA conta form",
                                        "tipo": "asset_current"}).id
        obsoleta = env["fin.conta"].create({"codigo": "9.99.91.002", "nome": "QA conta form obsoleta",
                                           "tipo": "asset_current", "obsoleta": True}).id
        regra = env["fin.regra_contabil"].create({"codigo": "QA_" + uuid4().hex[:12],
                                                "nome": "QA regra form", "regime": "todos",
                                                "lancamento": "configurada"}).id
    base = "/financeiro/regras-contabeis"
    url = f"{base}/{regra}"
    campos = {"conta_debito_id": str(conta), "conta_credito_id": "", "ativo": "1"}

    def estado():
        with env_commit(cid) as env:
            row = env["fin.regra_contabil"].browse([regra])
            return row.conta_debito_id, row.ativo, row.justificativa

    def importar(valor):
        r = web_qa.post(base + "/importar", files={
            "arquivo": ("qa.csv", f"id,justificativa\n{regra},{valor}\n".encode(), "text/csv")
        })
        assert r.status_code == 200
        token = re.search(r'name="token" value="([^"]+)"', r.text)
        assert token is not None
        return web_qa.post(base + "/importar", data={
            "token": token.group(1), "campo": ["id", "justificativa"]
        })

    try:
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_grupo(id,nome,categoria,nivel,ativo) VALUES (%s,%s,%s,10,true)",
                        (gid, "QA Regra HTTP", "qa-ctb-http-" + uuid4().hex[:8]))
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, gid))
            for nome in ("fin.regra_contabil", "fin.conta"):
                adm.execute("INSERT INTO acesso_permissao(id,grupo_id,model,perm_read,perm_write,perm_create,perm_unlink) "
                            "VALUES (%s,%s,%s,true,true,true,true)", (uuid4(), gid, nome))
        original = estado()
        r = web_qa.get(url, follow_redirects=False)
        assert r.status_code == 200
        assert 'name="conta_debito_id"' in r.text
        opts = web_qa.get("/api/relacao", params={"model": "fin.conta", "q": "QA conta form",
                                                "source": "fin.regra_contabil", "field": "conta_debito_id"})
        assert opts.status_code == 200
        ids = {i["id"] for i in opts.json()["itens"]}
        assert str(conta) in ids and str(obsoleta) not in ids
        geral = web_qa.get("/api/relacao", params={"model": "fin.conta", "q": "QA conta form"})
        assert geral.status_code == 200 and str(obsoleta) in {i["id"] for i in geral.json()["itens"]}
        r = web_qa.post(url, data=campos, follow_redirects=False)
        assert r.status_code == 200
        assert "permissão para ajustar esta regra" in r.text
        assert estado() == original
        r = importar("QA importacao HTTP negada")
        assert r.status_code == 200
        assert "permissão para ajustar esta regra" in r.text
        assert estado() == original
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, direito))
        r = web_qa.post(url, data=campos, follow_redirects=False)
        assert r.status_code == 303
        assert estado()[0] == conta
        antes = estado()
        r = web_qa.post(url, data={**campos, "conta_debito_id": str(obsoleta)}, follow_redirects=False)
        assert r.status_code == 200 and "permissão para usar a conta informada" in r.text
        assert estado() == antes
        r = web_qa.post(url, data={**campos, "ativo": ""}, follow_redirects=False)
        assert r.status_code == 200
        assert "alterar a estrutura" in r.text
        assert estado() == antes
        r = importar("QA importacao HTTP autorizada")
        assert r.status_code == 200
        assert estado()[2] == "QA importacao HTTP autorizada"
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
            adm.execute("DELETE FROM acesso_permissao WHERE grupo_id=%s", (gid,))
            adm.execute("DELETE FROM acesso_grupo WHERE id=%s", (gid,))
