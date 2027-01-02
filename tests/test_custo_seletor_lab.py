"""HTTP real e dados PG sintéticos; não valida outros canais de custo."""
from decimal import Decimal
from uuid import uuid4

from mooduo.orm import Filter, operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_seletor_custo_e_busca_sem_expor_origem_compartilhada(web_qa, companies, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    tag = "CUSTO-" + uuid4().hex[:12]
    with env_commit(cid) as e:
        produto = e["core.produto"].create({"nome": tag, "sku": tag,
                                           "preco_base": 12345, "valor_compra": Decimal("9817.43")})
        pid = produto.id
    with env_commit(companies["B"]) as e:
        outro = e["core.produto"].create({"nome": tag + "-outra", "sku": tag + "-outra",
                                         "preco_base": 15000, "valor_compra": Decimal("8765.21")})
        oid = outro.id
    headers = {"Accept": "application/json"}
    def consultar(preco=None, **kwargs):
        params = {"q": tag, **kwargs}
        if preco is not None:
            params["preco"] = preco
        return web_qa.get("/selecionar/core.produto", params=params, headers=headers)

    try:
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        with env_commit(cid) as e:
            gid = O.grupos_custo_parcial_do_lab(e.conn)[VER_CUSTO]
            assert VER_CUSTO not in O.grupos_do_lab(e.conn)
        with _admin() as adm:
            adm.execute("INSERT INTO core_compartilhamento (model,record_id,company_id) VALUES ('core.produto',%s,%s)",
                        (oid, cid))
        # Ambos são visíveis para venda, custo explícito é negado sem grupo.
        r = consultar("preco_base")
        assert r.status_code == 200, r.text
        itens = {i["id"]: i for i in r.json()["itens"]}
        assert itens[str(pid)]["preco"] == "12.345,00"
        assert itens[str(oid)]["preco"] == "15.000,00"
        assert "9.817,43" not in r.text and "8.765,21" not in r.text
        for campo in ("valor_compra", "custo_varejo", "custo_medio_compra", "margem_varejo", "nome"):
            negado = consultar(campo)
            assert negado.status_code == 403 and "permissão" in negado.text
            assert "9817" not in negado.text
        for rota, params in (
            ("/selecionar/core.produto", {"q": tag, "s": "valor_compra:9817"}),
            ("/api/relacao", {"model": "core.produto", "q": tag, "s": "valor_compra:9817"}),
        ):
            r = web_qa.get(rota, params=params, headers=headers)
            assert r.status_code == 403 and "permissão" in r.text
        assert consultar(q="9817.43").json()["total"] == 0
        r = web_qa.get("/api/relacao", params={"model": "core.produto", "q": tag}, headers=headers)
        assert r.status_code == 200
        assert {c["n"] for c in r.json()["campos"]} <= {"nome", "sku", "gtin"}
        relacao = r.json()
        assert relacao["total"] == 2
        # Conferir os dados exibidos, não substrings de UUIDs/SKUs aleatórios.
        assert {i["id"]: i for i in relacao["itens"]} == {
            str(pid): {"id": str(pid), "label": f"[{tag}] {tag}",
                       "extra": ["UN", "", "R$ 12.345,00", "0"]},
            str(oid): {"id": str(oid), "label": f"[{tag}-outra] {tag}-outra",
                       "extra": ["UN", "", "R$ 15.000,00", "0"]},
        }
        assert relacao["colunas"] == ["Produto", "Un.", "Cód. barras", "Preço de venda", "Disponível"]
        assert all(valor not in r.text for valor in ("9817.43", "8765.21", "9.817,43", "8.765,21"))
        # Liberação explícita, sem promover o direito parcial no catálogo.
        with _admin() as adm:
            adm.execute("INSERT INTO acesso_usuario_grupo (user_id, grupo_id) VALUES (%s,%s)", (uid, gid))
        r = consultar("valor_compra")
        assert r.status_code == 200
        itens = {i["id"]: i for i in r.json()["itens"]}
        assert itens[str(pid)]["preco"] == "9.817,43"
        assert "preco" not in itens[str(oid)] and itens[str(oid)]["preco_indisponivel"]
        assert "8.765,21" not in r.text
        assert consultar("custo_varejo").status_code == 403
        assert consultar("margem_varejo").status_code == 403
        # Revogação em sessão existente sem cache de direitos.
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s", (uid, gid))
        assert consultar("valor_compra").status_code == 403
        assert consultar("preco_base").status_code == 200
        with env_commit(cid) as e:
            assert e["core.produto"].search(Filter.eq("id", pid)).valor_compra == Decimal("9817.43")
        # Opt-in desligado: comportamento anterior conservado, apenas no banco fictício.
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB")
        assert consultar("valor_compra").status_code == 200
    finally:
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
        with _admin() as adm:
            adm.execute("DELETE FROM core_compartilhamento WHERE record_id=%s AND company_id=%s", (oid, cid))
        with env_commit(companies["B"]) as e:
            e["core.produto"].browse([oid]).archive()
