"""Prévia e confirmação de alteração de vínculos da lista nativa."""
from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from mooduo.orm import Filter


def test_edicao_em_massa_confirma_so_os_marcados_e_respeita_busca(make_env):
    from mooduo.web.app import app

    k = uuid.uuid4().hex[:9].upper()
    with make_env("A", rollback=False) as env:
        marca = env["catalogo.marca"].create({"nome": "Marca " + k, "company_id": env.company_id})
        items = [env["core.produto"].create({"nome": f"Item {k} {n}", "sku": k + str(n),
                                            "company_id": env.company_id}).id for n in range(3)]
        outro = env["core.produto"].create({"nome": "Fora da busca", "sku": "FORA" + uuid.uuid4().hex[:9].upper(),
                                           "company_id": env.company_id}).id
        iniciais = {p.id: p.marca_id for p in env["core.produto"].browse(items + [outro])}
        marca_id = marca.id
        mid = str(marca_id)
    url = "/produtos/editar-em-massa?q=" + k + "&view=list"
    with TestClient(app) as web:
        web.post("/login", data={"login": "ana", "senha": "mooduo"})
        page = web.get(f"/produtos?q={k}&view=list")
        assert "Editar em massa" in page.text
        assert 'data-bulk-field="marca_id"' in page.text
        assert 'data-bulk-field="company_id"' not in page.text

        payload = {"action": "preview", "scope": "selected", "ids": [str(items[0]), str(items[1])],
                   "field": "marca_id", "value": mid}
        assert web.post(url, json={**payload, "field": "company_id"}).status_code == 422
        assert web.post(url, json={**payload, "ids": [str(outro)]}).status_code == 422
        preview = web.post(url, json=payload).json()
        assert preview["ok"] and preview["count"] == 2
        with make_env("A") as env:
            assert {p.id: p.marca_id for p in env["core.produto"].browse(items + [outro])} == iniciais
        feito = web.post(url, json={"action": "apply", "token": preview["token"]}).json()
        assert feito == {"ok": True, "changed": 2, "count": 2}
        assert web.post(url, json={"action": "apply", "token": preview["token"]}).status_code == 422
        with make_env("A") as env:
            esperado = {**iniciais, items[0]: marca_id, items[1]: marca_id}
            assert {p.id: p.marca_id for p in env["core.produto"].browse(items + [outro])} == esperado

        assert web.post(url, json={**payload, "scope": "all", "count": 4}).status_code == 422
        preview = web.post(url, json={**payload, "scope": "all", "count": 3}).json()
        assert preview["ok"] and preview["count"] == 3
        with make_env("A", rollback=False) as env:
            novo = env["core.produto"].create({"nome": "Item novo " + k, "sku": k + "4", "company_id": env.company_id}).id
        assert web.post(url, json={"action": "apply", "token": preview["token"]}).json()["changed"] == 1
        with make_env("A") as env:
            assert env["core.produto"].search_count(Filter.and_(Filter.in_("id", items), Filter.eq("marca_id", marca_id))) == 3
            assert env["core.produto"].browse([novo]).marca_id != marca_id

        pendente = web.post(url, json={**payload, "clear": True, "value": None}).json()
        with make_env("A", rollback=False) as env:
            env["core.produto"].browse([items[0]]).write({"marca_id": None})
        assert web.post(url, json={"action": "apply", "token": pendente["token"]}).status_code == 422
        with make_env("A") as env:
            assert env["core.produto"].browse([items[1]]).marca_id == marca_id



def test_edicao_em_massa_substitui_etiquetas_sem_trocar_estado(make_env):
    from mooduo.web.app import app

    k = uuid.uuid4().hex[:10].upper()
    with make_env("A", rollback=False) as env:
        cliente = env["core.parceiro"].create({"nome": "Cliente " + k, "company_id": env.company_id})
        a = env["etiqueta.gerencial"].create({"nome": "Etiqueta antiga " + k}).id
        b = env["etiqueta.gerencial"].create({"nome": "Etiqueta nova " + k}).id
        ids = [env["venda.pedido"].create({"parceiro_id": cliente.id, "ref": f"{k}-{n}",
                                          "etiqueta_ids": [a]}).id for n in range(2)]
    url = "/vendas/editar-em-massa?view=list"
    with TestClient(app) as web:
        web.post("/login", data={"login": "ana", "senha": "mooduo"})
        dados = {"action": "preview", "scope": "selected", "ids": list(map(str, ids)),
                 "field": "etiqueta_ids", "value": [str(b)]}
        p = web.post(url, json=dados).json()
        assert p["ok"] and p["replace_tags"], p
        assert web.post(url, json={"action": "apply", "token": p["token"]}).json()["changed"] == 2
        with make_env("A") as env:
            for item in env["venda.pedido"].browse(ids):
                assert item.etiqueta_ids == [b]
                assert item.estado == "rascunho"
