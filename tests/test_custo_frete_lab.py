"""Frete: operações sensíveis não alcançam serviços antes da revisão de permissões."""
from uuid import uuid4

import pytest

from mooduo.orm import operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.web import custo_frete_lab as C
from tests.qa_helpers import _admin, empresa_isolada, env_commit, web_qa  # noqa: F401


def test_lab_frete_recusa_antes_de_acoes_e_sugestoes(web_qa, monkeypatch):
    from mooduo.web import frete_logistica_web as L, frete_web as F

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as env:
        gids = O.grupos_custo_parcial_do_lab(env.conn)

    def nunca(*args, **kwargs):
        pytest.fail("Operação de frete em revisão não deve acessar dados ou serviços.")

    monkeypatch.setattr(F, "_executar", nunca)
    monkeypatch.setattr(F, "_pagina", nunca)
    monkeypatch.setattr(F, "_web", nunca)
    monkeypatch.setattr(L, "_executar", nunca)
    monkeypatch.setattr(L, "_web", nunca)
    rid = str(uuid4())
    v = f"/frete/viagens/{rid}"
    c = f"/frete/conhecimentos/{rid}"
    urls = [
        ("POST", v + "/emitir-mdfe"), ("GET", v + "/encerrar"), ("POST", v + "/encerrar"),
        ("GET", v + "/cancelar"), ("POST", v + "/cancelar"),
        ("POST", v + "/declarar-ciot"), ("POST", v + "/encerrar-ciot"), ("POST", v + "/gerar-ciot"),
        ("GET", f"/frete/fatura/{rid}"), ("GET", f"/frete/carrinho/{rid}"),
        ("POST", c + "/emitir-cte"), ("GET", c + "/cancelar"), ("POST", c + "/cancelar"),
        ("POST", "/frete/api/preencher"), ("POST", v + "/calcular-pedagio"),
        ("POST", v + "/comprar-vale-pedagio"), ("GET", f"/frete/api/cotar?tabela={rid}"),
    ]
    try:
        for grant in (False, True):
            if grant:
                with _admin() as adm:
                    for key in (VER_CUSTO, VER_MARGEM):
                        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                    (uid, gids[key]))
            for metodo, url in urls:
                r = web_qa.request(metodo, url, follow_redirects=False)
                assert r.status_code == 403, (url, r.text[:500])
                assert C.MENSAGEM in r.text
                assert r.headers["Cache-Control"] == "private, no-store"
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s AND grupo_id IN (%s,%s)",
                        (uid, gids[VER_CUSTO], gids[VER_MARGEM]))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
