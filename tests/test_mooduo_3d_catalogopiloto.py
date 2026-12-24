"""Importa��o e cat�logo privado dos seis lotes originais do E5a."""
import re
from contextlib import nullcontext
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_3d import construtor as K3, exemplos as X3
from tests.test_mooduo_3d_editor import _admin_id, _como, _publicado, _usuario, web  # noqa: F401

PASTA = Path(__file__).resolve().parents[1] / "docs/mooduo_3d/catalogo-piloto"
pytestmark = pytest.mark.skipif(not PASTA.exists(), reason="Pacotes documentais fora da imagem Docker")


def _cartoes(resposta):
    return len(set(re.findall(r'href="/3d/editor/([^"]+)"', resposta.text)))


def test_catalogo_privado_12_importa_publica_e_isola(web, make_env, monkeypatch):
    from mooduo.web import app as W, m3d_web

    client, env = web
    for codigo, (_, receita) in X3.receitas_exemplo().items():
        _publicado(env, codigo, receita)
    original = client.get("/3d/modelos")
    assert original.status_code == 200 and _cartoes(original) == 5
    lotes = sorted(PASTA.glob("0[1-4]-*.json"))
    assert len(lotes) == 4
    for arq in lotes:
        dados = arq.read_bytes()
        assert len(K3.ler_pacote(dados)["modelos"]) == 3
        for esperado in ("aviso=", "erro="):
            r = client.post("/3d/admin/pacote/importar", files={"arquivo": (arq.name,dados,"application/json")},
                            follow_redirects=False)
            assert r.status_code == 303 and esperado in r.headers["location"]
    rows = env.conn.execute(
        "SELECT id, estado, company_id FROM m3d_modelo WHERE codigo LIKE 'studio-piloto-%' ORDER BY codigo"
    ).fetchall()
    assert len({str(i) for i, _, _ in rows}) == 12
    assert all(s == "rascunho" and str(e) == str(env.company_id) for _, s, e in rows)
    assert _cartoes(client.get("/3d/modelos")) == 5
    for mid, _, _ in rows:
        K3.publicar(env, str(mid), 0)
    c = client.get("/3d/modelos")
    assert c.status_code == 200 and _cartoes(c) == 17
    resultado = client.get("/3d/modelos", params={"q": "jardineiro"})
    assert resultado.status_code == 200 and _cartoes(resultado) == 1
    mid = rows[0][0]
    assert client.get(f"/3d/editor/{mid}").status_code == 200
    assert TestClient(W.app).get("/3d/modelos", follow_redirects=False).status_code in {302,303,401,403}

    leitor = _usuario(env, "leitor.catalogopiloto")
    monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(leitor))
    assert client.get(f"/3d/editor/{mid}").status_code == 200
    assert client.get("/3d/admin/modelos").status_code == 403
    with make_env("B") as b:
        outro = _como(b, _admin_id(b))
        monkeypatch.setattr(m3d_web, "env_of", lambda ctx: nullcontext(outro))
        anterior = client.get("/3d/modelos")
        assert anterior.status_code == 200 and _cartoes(anterior) == 0
        assert client.get(f"/3d/editor/{mid}").status_code == 404
