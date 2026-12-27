"""Rotas de entrada e atalhos de saída; somente sessão e dados sintéticos."""
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.orm import AccessError, fields as F, operacoes as O, registry
from mooduo.orm import custo_entrada_lab as E, custo_studio_lab as ST
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.web import custo_exportacao_lab as EX
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_entrada_rotas_recusadas_antes_do_handler(web_qa, monkeypatch):
    from mooduo.web import entrada_web as W

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    # O legado não recebe esta restrição; consulta sem efeito.
    assert web_qa.get("/entrada", follow_redirects=False).status_code == 200
    marcador = "QA-ENTRADA-" + uuid4().hex[:10]
    with env_commit(cid) as e:
        nota_id = e["entrada.nota"].create({
            "chave": f"{uuid4().int:044d}", "numero": marcador,
            "emit_nome": "Fornecedor fictício",
            "xml": "<QA>segredo-xml-ficticio</QA>",
            "totais": {"nota": "973485.19", "qa": "segredo-total-ficticio"},
        }).id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as e:
        gids = O.grupos_custo_parcial_do_lab(e.conn)

    def nunca(*args, **kwargs):
        pytest.fail("A rota em revisão não deve entrar no serviço de mercadorias.")

    monkeypatch.setattr(W, "_nota_ou_none", nunca)
    monkeypatch.setattr(W.I, "abrir_de_documento", nunca)
    monkeypatch.setattr(W.I, "recalcular_nota", nunca)
    nid = str(uuid4())
    urls = [(m, r.path.format(nid=nid, n=1, acao="devolver"))
            for r in W.router.routes for m in r.methods]
    assert ("POST", f"/entrada/{nid}/item/1/preco") in urls
    assert ("POST", f"/entrada/{nid}/confirmar") in urls
    assert ("GET", f"/entrada/{nid}/item/1/preco") in urls
    assert len(urls) >= 20

    def bloqueado(resp):
        assert resp.status_code == 403, resp.text[:500]
        assert resp.headers["Cache-Control"] == "private, no-store"
        assert E.MENSAGEM in resp.text

    try:
        for grant in (False, True):
            if grant:
                with _admin() as adm:
                    for key in (VER_CUSTO, VER_MARGEM):
                        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                    (uid, gids[key]))
            for params in ({"q": marcador}, {"q": marcador, "g": "fornecedor"},
                           {"q": marcador, "g": "totais", "c": "totais|contem|973485"}):
                resp = web_qa.get("/entrada", params=params, follow_redirects=False)
                assert resp.status_code == 200, resp.text[:500]
                assert resp.headers["Cache-Control"] == "private, no-store"
                assert marcador in resp.text and "Fornecedor fictício" in resp.text
                assert "Restrito" in resp.text and "Consulta: detalhes" in resp.text
                assert "973.485,19" not in resp.text and "973485.19" not in resp.text
                assert "segredo-xml-ficticio" not in resp.text and "segredo-total-ficticio" not in resp.text
                assert f'data-href="/entrada/{nota_id}"' not in resp.text
            bloqueado(web_qa.get(f"/entrada/{nota_id}", follow_redirects=False))
            for metodo, url in urls:
                if metodo == "GET" and url == "/entrada":
                    continue
                # Nenhum POST contém dados operacionais nem ID real.
                bloqueado(web_qa.request(metodo, url, follow_redirects=False))
            for model in E.MODELOS_ENTRADA:
                bloqueado(web_qa.get("/api/relacao", params={"model": model}, follow_redirects=False))
                bloqueado(web_qa.get(f"/selecionar/{model}", params={"preco": "custo_unitario"},
                                     follow_redirects=False))
            bloqueado(web_qa.get("/api/relacao", params={
                "model": "core.produto", "source": "entrada.item", "field": "produto_id"}, follow_redirects=False))
            # Fonte relacionada no seletor: UUID legado e Many2one nativo.
            bloqueado(web_qa.get("/selecionar/compra.pedido", params={"sub": "nota_entrada_id"},
                                 follow_redirects=False))
            bloqueado(web_qa.get("/selecionar/fin.movimento", params={"sub": "entrada_nota_id"},
                                 follow_redirects=False))
            r = web_qa.post("/api/relacao", json={"model": "entrada.nota", "name": "QA"},
                            follow_redirects=False)
            assert r.status_code == 422 and not r.json()["ok"]
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (%s,%s)",
                        (uid, gids[VER_CUSTO], gids[VER_MARGEM]))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)


def test_entrada_studio_exportacao_modelos_e_relacoes(make_env, monkeypatch):
    from mooduo.addons.mooduo_settings import relatorio as R
    from mooduo.orm.safe_api import SafeModel, SafeRecords
    from mooduo.orm.safe_eval import SandboxError

    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with make_env("A") as env:
        for modelo in E.MODELOS_ENTRADA:
            cls = registry.get(modelo)
            assert ST.ativo(env[modelo])
            assert all(not EX.caminho_permitido(env, cls, n) for n in cls._fields)
            assert all(not ST.campo_comum(cls, n, leitura=True)
                       for n in cls._fields if n not in ("id", "display_name"))
            # Nem mutação vazia nem arquivamento escapam da fronteira do Studio.
            with pytest.raises(SandboxError, match="Entrada de mercadoria"):
                SafeModel(env, modelo, writable=True)._create({})
            with pytest.raises(SandboxError, match="Entrada de mercadoria"):
                SafeRecords(env[modelo].browse([]), writable=True)._archive()
            # A guarda ocorre antes de resolver XML/consultar registro.
            with pytest.raises(AccessError, match="Entrada de mercadoria"):
                R.conteudo_do_relatorio(env, modelo, None)
        relacoes = {"nota": F.Many2one("entrada.nota"), "itens": F.Many2many("entrada.item", "qa_rel"),
                    "parcelas": F.One2many("entrada.parcela", "nota_id"), "nome": F.Char()}
        cls = SimpleNamespace(_name="x_qa_entrada", _fields=relacoes)
        for caminho in ("nota", "nota/chave", "itens", "parcelas"):
            assert not EX.caminho_permitido(env, cls, caminho)
        assert EX.caminho_permitido(env, cls, "nome")


def test_entrada_projecao_e_consulta_tipadas_sem_alterar_calculo(make_env, companies, monkeypatch):
    from decimal import Decimal

    from mooduo.orm import Environment, Filter
    from mooduo.orm.domain import Raw

    with make_env("A", allowed="AB") as env:
        u = env["core.user"].create({
            "nome": "Entrada QA", "login": "lab.entrada." + uuid4().hex[:10],
            "company_id": companies["A"], "company_ids": [companies["A"], companies["B"]],
            "nova_senha": "descartavel-entrada-lab",
        })
        notas, itens, parcelas, conferencias, contagens = [], [], [], [], []
        for cid, valor in ((companies["A"], Decimal("123.45")), (companies["B"], Decimal("987.65"))):
            empresa = env.with_company(cid)
            chave = f"{uuid4().int:044d}"
            nota = empresa["entrada.nota"].create({
                "chave": chave, "numero": "QA", "xml": "<QA>nao-publicar</QA>",
                "totais": {"nota": str(valor)}, "duplicatas": [], "pagamentos": [], "transporte": {},
            })
            item = empresa["entrada.item"].create({
                "nota_id": nota.id, "n": 1, "descricao": "Mercadoria fictícia", "qtd_comprada": 2,
                "valor_unitario": valor, "valor_total": valor * 2, "custo_unitario": valor,
                "margem_varejo": Decimal("23.45"), "impostos": {"qa": str(valor)},
                "adicionais": {}, "calculo": {"qa": str(valor)},
            })
            parcela = empresa["entrada.parcela"].create({
                "nota_id": nota.id, "chave": chave, "numero": "1", "valor": valor,
            })
            conf = empresa["entrada.conferencia"].create({
                "nota_id": nota.id, "chave": chave, "numero": "QA",
            })
            contagem = empresa["entrada.conferencia_item"].create({
                "conferencia_id": conf.id, "item_id": item.id, "codigo": "QA",
                "descricao": "Mercadoria fictícia", "qtd_nota": 2, "qtd_contada": 1,
            })
            for lista, rec in ((notas, nota), (itens, item), (parcelas, parcela),
                               (conferencias, conf), (contagens, contagem)):
                lista.append(rec.id)
        # Vínculo legado sem check_company: a origem fiscal não corresponde
        # à empresa da linha. Apenas dados sintéticos em transação de teste.
        inconsistente = env["entrada.item"].create({
            "nota_id": notas[1], "n": 2, "descricao": "QA vínculo inconsistente",
            "valor_unitario": Decimal("999.99"),
        }).id
        monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
        gids = O.grupos_custo_parcial_do_lab(env.conn)
        e = Environment(env.conn, user_id=u.id, company_id=companies["A"],
                        company_ids=[companies["A"], companies["B"]], node_id=env.node_id)
        e.apply_db_context()
        N, I, P = e["entrada.nota"], e["entrada.item"], e["entrada.parcela"]
        records = I.browse(itens)
        dom = Filter.in_("id", itens)
        assert set(records.ids) == set(itens)
        assert all("xml" not in r and "totais" not in r for r in N.browse(notas).read())
        assert all("valor" not in r for r in P.browse(parcelas).read())
        assert len(e["entrada.conferencia"].browse(conferencias).read()) == 2
        assert all(r["qtd_contada"] == 1 for r in e["entrada.conferencia_item"].browse(contagens).read())
        assert I.sum_of("qtd_comprada", dom) == 4

        def sem_economia():
            assert all("valor_unitario" not in r and "margem_varejo" not in r for r in records.read())
            for fn in (
                lambda: I.sum_of("valor_unitario", dom),
                lambda: I.search(dom, order="custo_unitario desc"),
                lambda: I.search_count(Filter.and_(dom, Filter.gt("valor_total", 1))),
            ):
                with pytest.raises(AccessError):
                    fn()

        sem_economia()
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                         (u.id, gids[VER_CUSTO]))
        rows = {r["id"]: r for r in records.read()}
        assert rows[itens[0]]["valor_unitario"] == Decimal("123.45")
        assert "valor_unitario" not in rows[itens[1]] and "margem_varejo" not in rows[itens[0]]
        assert "calculo" not in rows[itens[0]] and "impostos" not in rows[itens[0]]
        assert "valor_unitario" not in I.browse(inconsistente).read()[0]
        assert I.sum_of("valor_unitario", Filter.in_("id", [*itens, inconsistente])) == Decimal("123.45")
        assert I.sum_of("valor_unitario", dom) == Decimal("123.45")
        assert I.search(dom, order="valor_unitario desc").ids == [itens[0]]
        env.conn.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                         (u.id, gids[VER_MARGEM]))
        rows = {r["id"]: r for r in records.read()}
        assert rows[itens[0]]["margem_varejo"] == Decimal("23.45") and "margem_varejo" not in rows[itens[1]]
        for fn in (
            lambda: N.search_count(Filter.not_null("xml")),
            lambda: I.search(dom, order="varejo_sugerido"),
            lambda: I.search_count(Filter.and_(dom, Raw("TRUE"))),
            lambda: P.sum_of("valor", Filter.in_("id", parcelas)),
        ):
            with pytest.raises(AccessError):
                fn()
        env.conn.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id=%s",
                         (u.id, gids[VER_CUSTO]))
        sem_economia()  # margem sozinha não concede custo
        # Sem efeitos fiscais: o mecanismo interno continua lendo a linha
        # íntegra e não sobrescreve a origem ao projetar.
        assert next(iter(records)).valor_unitario in (Decimal("123.45"), Decimal("987.65"))
        assert N.browse(notas[0]).xml == "<QA>nao-publicar</QA>"
