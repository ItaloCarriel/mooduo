"""Ficha GET/POST/embedded, com custos e usuários sintéticos no PostgreSQL."""
from decimal import Decimal
from uuid import uuid4

from mooduo.orm import Filter, operacoes as O
from mooduo.orm.politica_custo import ALTERAR_CUSTO, VER_CUSTO, VER_MARGEM
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_ficha_custo_form_embed_rejeita_e_preserva(web_qa, companies, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "FORM-CUSTO-" + uuid4().hex[:9]
    with env_commit(cid) as env:
        a = env["core.produto"].create({"nome": tag, "sku": tag, "preco_base": 12345,
                                       "valor_compra": Decimal("9817.43")}).id
    with env_commit(companies["B"]) as env:
        b = env["core.produto"].create({"nome": tag + "-B", "sku": tag + "-B", "preco_base": 15000,
                                       "valor_compra": Decimal("8765.21")}).id
    try:
        with _admin() as adm:
            adm.execute("INSERT INTO core_compartilhamento (model,record_id,company_id) VALUES ('core.produto',%s,%s)",
                        (b, cid))
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        with env_commit(cid) as env:
            gids = O.grupos_custo_parcial_do_lab(env.conn)
        def ficha(pid=a, embed=False):
            r = web_qa.get(f"/produtos/{pid}" + ("?embed=1" if embed else ""))
            assert r.status_code == 200, r.text[:1000]
            assert "private, no-store" in r.headers["Cache-Control"]
            return r.text
        def salvar(data, pid=a, embed=False):
            return web_qa.post(f"/produtos/{pid}" + ("?embed=1" if embed else ""), data=data, follow_redirects=False)
        def grant(c):
            with _admin() as adm:
                adm.execute("INSERT INTO acesso_usuario_grupo (user_id,grupo_id) VALUES (%s,%s)", (uid, gids[c]))
        for embed in (False, True):
            t = ficha(embed=embed)
            assert 'name="nome"' in t and 'name="preco_base"' in t
            assert "9.817,43" not in t and "9817.43" not in t
            assert 'name="valor_compra"' not in t and 'data-field-name="valor_compra"' not in t
            r = salvar({"valor_compra": "1"}, embed=embed)
            assert r.status_code == 403 and "permissão" in r.text
        # Um POST parcial legítimo não apaga os campos não enviados.
        assert salvar({"preco_base": "13000,00"}).status_code == 303
        with env_commit(cid) as env:
            p = env["core.produto"].browse(a)
            assert p.preco_base == 13000 and p.valor_compra == Decimal("9817.43") and p.ativo
        assert salvar({"company_id": str(companies["B"])}).status_code == 403
        assert salvar({"imagem": "nao permitido"}).status_code == 403
        grant(ALTERAR_CUSTO)
        assert 'name="valor_compra"' not in ficha()  # sem leitura, sem edição cega na ficha
        assert salvar({"valor_compra": "10"}).status_code == 403
        grant(VER_CUSTO)
        assert 'name="valor_compra"' in ficha()
        assert 'name="margem_varejo"' not in ficha()
        assert salvar({"valor_compra": "9.900,00"}).status_code == 303
        grant(VER_MARGEM)
        assert 'name="margem_varejo"' in ficha()
        assert "8.765,21" not in ficha(b) and 'name="valor_compra"' not in ficha(b)
        assert salvar({"preco_base": "1"}, b).status_code == 403
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s",
                        (uid, gids[ALTERAR_CUSTO]))
        t = ficha()
        assert 'data-field-name="valor_compra"' in t and ' name="valor_compra"' not in t
        assert salvar({"valor_compra": "10"}).status_code == 403
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gids[VER_CUSTO]))
        assert "9.900,00" not in ficha()
        # Alteração de checkbox nativo exige presença explícita para o falso.
        assert salvar({"_presente_ativo": "1"}).status_code == 303
        with env_commit(cid) as env:
            p = env["core.produto"].browse(a)
            assert p.valor_compra == Decimal("9900") and not p.ativo
        r = web_qa.get("/produtos/novo")
        assert r.status_code == 200 and 'name="valor_compra"' not in r.text and "no-store" in r.headers["Cache-Control"]
        assert web_qa.post("/produtos", data={"nome": tag + "-new", "sku": tag + "-new", "valor_compra": "10"},
                           follow_redirects=False).status_code == 403
        assert web_qa.post("/produtos", data={"nome": tag + "-new", "sku": tag + "-new", "preco_base": "30"},
                           follow_redirects=False).status_code == 303
        with env_commit(cid) as env:
            assert env["core.produto"].search_count(Filter.eq("sku", (tag + "-new").upper())) == 1
    finally:
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
        with _admin() as adm:
            adm.execute("DELETE FROM core_compartilhamento WHERE model='core.produto' AND record_id=%s AND company_id=%s",
                        (b, cid))
        with env_commit(companies["B"]) as env:
            env["core.produto"].browse(b).archive()
