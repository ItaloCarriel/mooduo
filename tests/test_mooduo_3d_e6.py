"""Fixtures sintéticas; nenhuma imagem de cliente ou modelo de catálogo."""
import json
import shutil
import subprocess
import uuid
from io import BytesIO

import pytest
from PIL import Image, ImageDraw

from mooduo.addons.mooduo_3d import receitas, relevo
from tests.test_mooduo_3d_editor import ADDON, _publicado, _usuario, web  # noqa: F401


def _imagem(lado=400, formato="PNG", animada=False):
    im = Image.new("RGB", (lado, lado), "white")
    d = ImageDraw.Draw(im)
    d.rectangle((60, 60, 300, 300), fill="black")
    d.rectangle((130, 130, 230, 230), fill="white")
    arq = BytesIO()
    opts = {"save_all": True, "append_images": [Image.new("RGB", im.size, "black")], "duration": 100} if animada else {}
    im.save(arq, format=formato, **opts)
    return arq.getvalue()


@pytest.mark.parametrize("formato", ["PNG", "JPEG", "WEBP"])
def test_logo_estatico_e_deterministico(formato):
    dados = _imagem(formato=formato)
    a = relevo.vetorizar(dados, "imagem.png")
    b = relevo.vetorizar(dados, "outro nome")
    assert a["id"] == b["id"]
    assert a["contornos"] == b["contornos"]
    assert a["versao"] == 1 and len(a["contornos"]) == 2
    assert set(a) == {"id", "nome", "versao", "contornos"}


@pytest.mark.parametrize(("dados", "codigo"), [
    (b"<svg/>", "imagem_invalida"),
    (b"PNG truncado", "imagem_invalida"),
    (_imagem(399), "imagem_pequena"),
    (_imagem(animada=True), "imagem_animada"),
])
def test_relevo_invalido(dados, codigo):
    with pytest.raises(relevo.ImagemInvalida, match=codigo):
        relevo.vetorizar(dados, "logo.png")


def _receita():
    return {"schema": 1, "unidade": "mm",
            "parametros": [{"chave": "logo", "rotulo": "Sua imagem", "tipo": "imagem", "ajuda": "Logo em relevo."}],
            "partes": [{"id": "placa", "cor": "#FFFFFF",
                        "forma": {"tipo": "caixa", "largura": 40, "profundidade": 30, "altura": 3},
                        "operacoes": [{"op": "relevo_imagem", "imagem": "$logo", "largura": 16, "altura": 1}]}]}


def _boot(resposta):
    assert resposta.status_code == 200
    return json.loads(resposta.text.split('id="m3d-dados">', 1)[1].split("</script>", 1)[0])


def _abrir(c, modelo):
    r = c.post("/3d/projetos", json={"modelo_id": str(modelo.id), "valores": {}})
    assert r.status_code == 200, r.text
    return r.json()["url"]


def test_relevo_privado_salva_recarrega_exporta_e_remove(web):
    c, env = web
    modelo = _publicado(env, "placa-e6", receita=_receita())
    url = _abrir(c, modelo)
    outra = _abrir(c, modelo)
    assert 'data-relevo="logo"' in c.get(url).text
    r = c.post(url + "/relevo/logo", content=_imagem(), headers={"x-m3d-arquivo": "Logo.png"})
    assert r.status_code == 200, r.text
    a = r.json()["ativo"]
    assert _boot(c.get(url))["relevo"]["logo"] == a
    exp = _boot(c.get(url + "/exportar"))
    assert exp["relevo"]["logo"] == a and exp["valores"]["logo"] == a["id"]
    assert c.post(outra, json={"valores": {"logo": a["id"]}}).status_code == 422
    assert c.post(url + "/relevo/logo", content=_imagem()).status_code == 400  # referência desatualizada
    assert c.post(f"/3d/projetos/{uuid.uuid4()}/relevo/logo", content=_imagem()).status_code == 404
    assert c.delete(url + "/relevo/logo", headers={"x-m3d-ativo-anterior": a["id"]}).status_code == 200
    assert _boot(c.get(url + "/exportar"))["valores"]["logo"] is None


def test_limite_real_do_stream_e_modelo_legado(web, monkeypatch):
    c, env = web
    legado = _abrir(c, _publicado(env, "legado-e6"))
    assert 'data-relevo=' not in c.get(legado).text
    assert c.post(legado + "/relevo/logo", content=_imagem()).status_code == 404
    url = _abrir(c, _publicado(env, "teto-e6", receita=_receita()))
    monkeypatch.setattr(relevo, "BYTES_MAX", 8)
    assert c.post(url + "/relevo/logo", content=b"012345678").status_code == 413
    assert c.post(url + "/relevo/logo", content=iter([b"01234", b"56789"])).status_code == 413

def test_vetor_mesmo_motor_renderiza_previa_e_exporta():
    receita = _receita()
    assert not receitas.validar_receita(receita)
    node = shutil.which("node")
    if not node:
        pytest.skip("sem Node")
    a = relevo.vetorizar(_imagem(), "sintetico.png")
    r = subprocess.run([node, str(ADDON / "motor/testes/relevo_unidade.mjs")],
                       input=json.dumps({"receita": receita, "ativo": a}), text=True,
                       encoding="utf-8", capture_output=True, timeout=120)
    assert r.returncode == 0, r.stderr


def test_outro_usuario_nao_le_nem_altera_o_relevo(web, monkeypatch):
    from contextlib import nullcontext
    from mooduo.web import m3d_web

    c, admin = web
    dono = _usuario(admin, "dono.e6")
    monkeypatch.setattr(m3d_web, "env_of", lambda _ctx: nullcontext(dono))
    # Apenas a preparação do modelo exige admin.
    admin.apply_db_context()
    modelo = _publicado(admin, "acl-e6", receita=_receita())
    dono.apply_db_context()
    url = _abrir(c, modelo)
    assert c.post(url + "/relevo/logo", content=_imagem()).status_code == 200
    admin.apply_db_context()
    outro = _usuario(admin, "outro.e6")
    monkeypatch.setattr(m3d_web, "env_of", lambda _ctx: nullcontext(outro))
    for trecho in ("", "/exportar"):
        assert c.get(url + trecho).status_code == 404
    assert c.post(url + "/relevo/logo", content=_imagem()).status_code == 404
    assert c.delete(url + "/relevo/logo").status_code == 404

def test_exportacao_exige_referencia_do_mesmo_snapshot_e_rele_estado(web):
    c, env = web
    url = _abrir(c, _publicado(env, "concorrencia-e6", receita=_receita()))
    img = url + "/relevo/logo"
    primeira = c.post(img, content=_imagem()).json()["ativo"]["id"]
    # Outra aba altera a imagem depois de a primeira abrir a página de exportação.
    dados = BytesIO()
    outra = Image.new("RGB", (400, 400), "white")
    ImageDraw.Draw(outra).ellipse((60, 60, 300, 300), fill="black")
    outra.save(dados, format="PNG")
    segunda = c.post(img, content=dados.getvalue(), headers={"x-m3d-ativo-anterior": primeira}).json()["ativo"]["id"]
    assert primeira != segunda
    corpo = {"formato": "stl", "triangulos": 100, "partes": 1, "bytes": 5084, "sha256": "ac" * 32,
             "medidas_mm": [40, 30, 4]}
    for valores in ({"logo": primeira}, {}):
        r = c.post(url + "/exportacoes", json=corpo | {"valores": valores})
        assert r.status_code == 422, r.text
    assert _boot(c.get(url))["projeto"]["estado"] == "salvo"
    r = c.post(url + "/exportacoes", json=corpo | {"valores": {"logo": segunda}})
    assert r.status_code == 200, r.text
    pid = url.rsplit("/", 1)[-1]
    env["m3d.projeto"].browse([pid]).write({"estado": "encomendado"})
    r = c.post(url + "/exportacoes", json=corpo | {"valores": {"logo": segunda}})
    assert r.status_code == 400, r.text

def test_visitante_nao_tem_rota_de_relevo(web):
    from fastapi.testclient import TestClient
    from mooduo.web import app as W

    c, env = web
    url = _abrir(c, _publicado(env, "visitante-e6", receita=_receita()))
    with TestClient(W.app) as visitante:
        for metodo, trecho in (("GET", ""), ("GET", "/exportar"), ("POST", "/relevo/logo"), ("DELETE", "/relevo/logo")):
            r = visitante.request(metodo, url + trecho, follow_redirects=False)
            assert r.status_code in (303, 401, 403)
    assert _boot(c.get(url))["relevo"] == {}


def test_tenant_b_nao_tem_acesso_ao_ativo_de_a(web, make_env, monkeypatch):
    from contextlib import nullcontext
    from mooduo.web import m3d_web

    c, admin = web
    url = _abrir(c, _publicado(admin, "tenant-e6", receita=_receita()))
    assert c.post(url + "/relevo/logo", content=_imagem()).status_code == 200
    with make_env("B") as outra:
        monkeypatch.setattr(m3d_web, "env_of", lambda _ctx: nullcontext(outra))
        for trecho in ("", "/exportar"):
            assert c.get(url + trecho).status_code == 404
        assert c.post(url + "/relevo/logo", content=_imagem()).status_code == 404


def test_plano_bloqueia_edicao_e_encomendado_nao_muda(web, monkeypatch):
    from mooduo.addons.mooduo_3d import editor

    c, admin = web
    receita = _receita()
    receita["parametros"][0]["plano"] = "pro"
    monkeypatch.setattr(editor.P3, "campo_liberado", lambda _e, _plano: False)
    url = _abrir(c, _publicado(admin, "plano-e6", receita=receita))
    assert "data-imagem-abrir" not in c.get(url).text
    assert c.post(url + "/relevo/logo", content=_imagem()).status_code == 403
    monkeypatch.setattr(editor.P3, "campo_liberado", lambda _e, _plano: True)
    assert c.post(url + "/relevo/logo", content=_imagem()).status_code == 200
    admin["m3d.projeto"].browse([url.rsplit("/", 1)[-1]]).write({"estado": "encomendado"})
    assert "data-imagem-abrir" not in c.get(url).text
    assert c.post(url + "/relevo/logo", content=_imagem()).status_code == 400
    assert c.delete(url + "/relevo/logo").status_code == 400
