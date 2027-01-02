"""Exportação CSV/XLSX e modelos salvos com empresas e usuários fictícios."""
import json
import re
from uuid import uuid4

from mooduo.orm import operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.web.planilha import ler_planilha
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def _io(texto):
    return json.loads(re.search(r'<script type="application/json" id="io-dados">(.*?)</script>', texto, re.S).group(1))


def test_lab_exporta_custo_somente_origem_e_revalida_modelos(web_qa, companies, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "EXP-CUSTO-" + uuid4().hex[:9]
    with env_commit(cid) as env:
        a = env["core.produto"].create({"nome": tag, "sku": tag, "preco_base": 30, "valor_compra": 20}).id
    with env_commit(companies["B"]) as env:
        b = env["core.produto"].create({"nome": tag + "-B", "sku": tag + "-B",
                                       "preco_base": 40, "valor_compra": 10}).id
    url = "/produtos"
    def salvar(nome, campos):
        return web_qa.post(url + "/modelo", json={"nome": nome, "campos": campos, "formato": "csv"})
    def exportar(campos, formato="csv", ids=(), extras=""):
        return web_qa.post(url + "/exportar?q=" + tag + extras,
                           data={"campos": campos, "formato": formato, "ids": [str(i) for i in ids], "compativel": "1"},
                           follow_redirects=False)
    def meta():
        r = web_qa.get(url, params={"q": tag, "view": "list"})
        assert r.status_code == 200
        assert "/produtos/importar" not in r.text
        return _io(r.text)
    def tabela(r, formato):
        assert r.status_code == 200, r.text[:500]
        assert r.headers["Cache-Control"] == "no-store"
        assert "attachment" in r.headers["Content-Disposition"]
        return ler_planilha("dados." + formato, r.content)
    def grant(c):
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo (user_id,grupo_id) VALUES (%s,%s)", (uid, gids[c]))
    try:
        with _admin() as adm:
            adm.execute("INSERT INTO core_compartilhamento (model,record_id,company_id) VALUES ('core.produto',%s,%s)",
                        (b, cid))
        # Modelo legado: deve permanecer persistido, mas oculto após revogação.
        assert salvar("Modelo privado", ["nome", "valor_compra"]).status_code == 200
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        with env_commit(cid) as env:
            gids = O.grupos_custo_parcial_do_lab(env.conn)
        d = meta()
        assert "nome" in {f["path"] for f in d["campos"]}
        assert "valor_compra" not in {f["path"] for f in d["campos"]}
        assert not d["modelos"]
        assert salvar("Modelo privado", ["nome"]).status_code == 403
        assert salvar("Modelo comum", ["nome", "preco_base"]).status_code == 200
        for formato in ("csv", "xlsx"):
            cab, linhas = tabela(exportar(["nome", "preco_base"], formato), formato)
            assert cab == ["id", "nome", "preco_base"]
            assert {l[0] for l in linhas} == {str(a), str(b)}
            assert exportar(["nome", "valor_compra"], formato).status_code == 403
            assert exportar(["nome", "marca_id/nome"], formato).status_code == 403
            assert exportar(["nome", "x_custo_oculto"], formato).status_code == 403
        assert exportar(["nome"], ids=[a], extras="&c=valor_compra%7Cmaior%7C0").status_code == 403
        assert exportar(["nome"], ids=["invalido"]).status_code == 422
        assert web_qa.get(url + "/importar").status_code == 403
        # Uma coluna relacional de outro cadastro não contorna a regra de produto.
        assert web_qa.post("/servicos/equipamentos/exportar",
                           data={"campos": ["produto_id/valor_compra"], "formato": "csv"},
                           follow_redirects=False).status_code == 403
        grant(VER_CUSTO)
        d = meta()
        assert "valor_compra" in {f["path"] for f in d["campos"]}
        assert {m["nome"] for m in d["modelos"]} == {"Modelo privado", "Modelo comum"}
        for formato in ("csv", "xlsx"):
            cab, linhas = tabela(exportar(["nome", "valor_compra"], formato), formato)
            assert cab == ["id", "nome", "valor_compra"]
            assert len(linhas) == 1 and linhas[0][0] == str(a) and float(linhas[0][2]) == 20
            assert exportar(["nome", "valor_compra"], formato, ids=[a, b]).status_code == 403
            assert exportar(["margem_varejo"], formato, ids=[a]).status_code == 403
        grant(VER_MARGEM)
        cab, linhas = tabela(exportar(["margem_varejo"], ids=[a]), "csv")
        assert cab == ["id", "margem_varejo"] and float(linhas[0][1]) == 50
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gids[VER_CUSTO]))
        assert exportar(["margem_varejo"], ids=[a]).status_code == 403
        assert {m["nome"] for m in meta()["modelos"]} == {"Modelo comum"}
        with _admin() as adm:
            assert adm.execute("SELECT campos FROM io_modelo_exportacao WHERE user_id=%s AND nome='Modelo privado'",
                               (uid,)).fetchone()[0] == ["nome", "valor_compra"]
    finally:
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
        with _admin() as adm:
            adm.execute("DELETE FROM io_modelo_exportacao WHERE user_id=%s", (uid,))
            adm.execute("DELETE FROM core_compartilhamento WHERE model='core.produto' AND record_id=%s AND company_id=%s",
                        (b, cid))
        with env_commit(companies["B"]) as env:
            env["core.produto"].browse(b).archive()
