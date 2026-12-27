"""O painel cruzado não é uma saída econômica alternativa no lab."""
import pytest

from mooduo.orm import operacoes as O
from mooduo.orm.politica_custo import VER_CUSTO, VER_MARGEM
from mooduo.web import painel_comercial_executivo as E
from tests.qa_helpers import empresa_isolada, web_qa  # noqa: F401


def test_painel_vendas_recusa_atalhos_mesmo_com_grupos_economicos(web_qa, monkeypatch):
    from tests.qa_helpers import _admin, env_commit

    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    monkeypatch.setenv("MOODUO_ACESSO_OPERACIONAL_LAB", "1")
    with env_commit(cid) as e:
        gids = O.grupos_custo_parcial_do_lab(e.conn)

    def nunca_consultar(*args, **kwargs):
        pytest.fail("O builder comercial cruzado não deve consultar nem agregar dados")

    monkeypatch.setattr(E, "_agregar", nunca_consultar)
    monkeypatch.setattr(E, "_cmv", nunca_consultar)
    monkeypatch.setattr(E, "_cobertura", nunca_consultar)
    monkeypatch.setattr(E, "_prazo", nunca_consultar)
    try:
        assert web_qa.get("/vendas/painel", follow_redirects=False).status_code == 404
        with _admin() as adm:
            grupo = adm.execute(
                "SELECT id FROM acesso_grupo WHERE categoria='vendas' AND nome='Usuário' AND ativo"
            ).fetchone()
            assert grupo is not None
            adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)", (uid, grupo[0]))
        for grant in (False, True):
            if grant:
                with _admin() as adm:
                    for key in (VER_CUSTO, VER_MARGEM):
                        adm.execute("INSERT INTO acesso_usuario_grupo(user_id,grupo_id) VALUES (%s,%s)",
                                    (uid, gids[key]))
            for modo in ("list", "kanban"):
                r = web_qa.get("/vendas?pd=1&view=" + modo, follow_redirects=False)
                assert r.status_code == 200, r.text[:500]
                assert 'href="/vendas/painel"' not in r.text
            for url in ("/vendas/painel", "/vendas/painel?periodo=todos&produto=sem",
                        "/vendas?pd=1&dp=1", "/vendas?pd=1&dp=1&dp_vazio=1",
                        "/vendas?pd=1&dp=1&dp_metrica=com_cmv",
                        "/vendas?pd=1&dp=1&dp_metrica=cobertura",
                        "/vendas?pd=1&dp=1&dp_metrica=prazo_baixa"):
                r = web_qa.get(url, follow_redirects=False)
                assert r.status_code == 403, (url, r.status_code)
                assert r.headers["Cache-Control"] == "private, no-store"
                assert "Painel comercial em revisão" in r.text
    finally:
        with _admin() as adm:
            adm.execute("DELETE FROM acesso_usuario_grupo WHERE user_id=%s", (uid,))
        monkeypatch.delenv("MOODUO_ACESSO_OPERACIONAL_LAB", raising=False)
