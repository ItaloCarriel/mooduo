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
            for metodo, url in urls:
                # Nenhum POST contém dados operacionais nem ID real.
                bloqueado(web_qa.request(metodo, url, follow_redirects=False))
            for model in E.MODELOS:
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
        for modelo in E.MODELOS:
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
