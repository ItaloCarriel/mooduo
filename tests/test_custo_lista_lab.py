"""Lista e Kanban reais, com grupos, metadados e origens de produto fictícias."""
import html
import json
import re
from uuid import uuid4

from mooduo.orm import operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.web.busca_avancada import salvar_favorito
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def _linha(texto, pid):
    return re.search(r'<tr data-href="/produtos/' + str(pid) + r'">.*?</tr>', texto, re.S).group(0)


def _metadados(texto):
    bruto = re.search(r'data-filtro="([^"]+)"', texto).group(1)
    return {c["n"] for c in json.loads(html.unescape(bruto))["campos"]}


def test_lab_lista_kanban_busca_custo_margem_origem_e_revogacao(web_qa, companies, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "LISTA-CUSTO-" + uuid4().hex[:9]
    with env_commit(cid) as env:
        a = env["core.produto"].create({"nome": tag, "sku": tag, "preco_base": 30, "valor_compra": 20}).id
        fid = salvar_favorito(env, uid, "core.produto", "Filtro laboratorial", "c=valor_compra%7Cmaior%7C9876.43")
    with env_commit(companies["B"]) as env:
        b = env["core.produto"].create({"nome": tag + "-B", "sku": tag + "-B",
                                        "preco_base": 40, "valor_compra": 10}).id
    try:
        with _admin() as adm:
            adm.execute("INSERT INTO core_compartilhamento (model,record_id,company_id) VALUES ('core.produto',%s,%s)",
                        (b, cid))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        with env_commit(cid) as env:
            gids = O.grupos_custo_parcial_do_lab(env.conn)

        def listar(**kw):
            return web_qa.get("/produtos", params={"q": tag, "view": "list", **kw})

        r = listar()
        assert r.status_code == 200, r.text[:1000]
        assert str(a) in r.text and str(b) in r.text
        assert "Margem" not in _linha(r.text, a) and "Margem" not in _linha(r.text, b)
        assert {"valor_compra", "margem_varejo", "custo_varejo"}.isdisjoint(_metadados(r.text))
        assert "9876.43" not in r.text
        assert web_qa.get("/busca/favoritos", params={"model": "core.produto"}).json() == {"itens": []}
        assert web_qa.post("/busca/favoritos", json={"model": "core.produto", "nome": "Teste",
                                                    "consulta": "q=x"}).status_code == 422
        for kwargs in ({"c": "valor_compra|maior|1"}, {"s": "valor_compra:20"}, {"g": "margem_varejo"}):
            assert listar(**kwargs).status_code == 403
        k = listar(view="kanban")
        assert k.status_code == 200 and "o-kanban-record" in k.text
        assert "50,00 %" not in k.text and "300,00 %" not in k.text
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo (user_id,grupo_id) VALUES (%s,%s),(%s,%s)",
                        (uid, gids[VER_CUSTO], uid, gids[VER_MARGEM]))
        r = listar()
        assert r.status_code == 200
        assert "50,00 %" in _linha(r.text, a)
        assert "300,00 %" not in _linha(r.text, b)
        assert {"valor_compra", "margem_varejo", "custo_varejo"} <= _metadados(r.text)
        filtrada = listar(c="valor_compra|maior|0")
        assert filtrada.status_code == 200 and f'/produtos/{a}' in filtrada.text
        assert f'/produtos/{b}' not in filtrada.text
        assert listar(g="margem_varejo").status_code == 403
        assert listar(g="empresa").status_code == 200
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=ANY(%s::uuid[])",
                        (uid, [gids[VER_CUSTO], gids[VER_MARGEM]]))
        r = listar()
        assert r.status_code == 200 and not {"valor_compra", "margem_varejo"} & _metadados(r.text)
        assert listar(c="valor_compra|maior|0").status_code == 403
    finally:
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
        with _admin() as adm:
            adm.execute("DELETE FROM core_compartilhamento WHERE model='core.produto' AND record_id=%s AND company_id=%s",
                        (b, cid))
            adm.execute("DELETE FROM settings_busca_favorita WHERE id=%s", (fid,))
        with env_commit(companies["B"]) as env:
            env["core.produto"].browse(b).archive()
