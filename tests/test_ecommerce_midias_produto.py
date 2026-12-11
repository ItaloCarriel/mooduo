from __future__ import annotations

import io
import uuid
from fractions import Fraction

import av
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from mooduo.addons.mooduo_ecommerce import midias_produto as M, servico as S
from mooduo.addons.mooduo_website.servico import criar_site, publicar_site, remover_site, site_da_empresa
from mooduo.addons.mooduo_website.servico_erro import SiteErro
from tests.test_ecommerce_site import _produto


def _foto():
    saida = io.BytesIO()
    Image.new("RGB", (48, 48), "green").save(saida, format="PNG")
    return saida.getvalue()


def _video(segundos=1):
    saida = io.BytesIO()
    with av.open(saida, mode="w", format="mp4") as c:
        s = c.add_stream("libx264", rate=10)
        s.width = s.height = 48
        s.pix_fmt = "yuv420p"
        for t in range(segundos * 10):
            frame = av.VideoFrame.from_image(Image.new("RGB", (48, 48), "blue"))
            frame.pts, frame.time_base = t, Fraction(1, 10)
            for packet in s.encode(frame):
                c.mux(packet)
        for packet in s.encode():
            c.mux(packet)
    return saida.getvalue()


def test_valida_imagem_e_video_por_conteudo_e_duracao():
    assert M.formatar(_foto())[0] == "image/jpeg"
    assert M.formatar(_video())[0] == "video/mp4"
    for conteudo in (b"falso", b"xxxxftypinvalidxxxx", _video(31)):
        with pytest.raises(SiteErro):
            M.formatar(conteudo)


def test_sete_slots_na_ficha_do_produto_e_publicacao_sem_vazar_rascunho(make_env, monkeypatch, tmp_path):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web.app import app

    monkeypatch.setenv("MOODUO_SITE_MEDIA_DIR", str(tmp_path))
    sufixo = uuid.uuid4().hex[:8]
    criou = []
    with make_env("A", rollback=False) as env:
        site = site_da_empresa(env)
        if not site:
            site = criar_site(env)
            criou.append("A")
        publicar_site(env)
        cid, chave = env.company_id, site.subdominio
        pid = _produto(env, "Mídia " + sufixo, 25).id
    with make_env("B", rollback=False) as env:
        outro = site_da_empresa(env)
        if not outro:
            outro = criar_site(env)
            criou.append("B")
        publicar_site(env)
        empresa_b, chave_b = env.company_id, outro.subdominio

    try:
        c, publico, comum = TestClient(app), TestClient(app), TestClient(app)
        rota = f"/produtos/{pid}"
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        c.post("/empresa", data={"company_id": str(cid), "next": rota})
        comum.post("/login", data={"login": "ana", "senha": "mooduo"})
        raiz = f"/site/ecommerce/produtos/{pid}/slots"
        loja = f"/s/{chave}{S.LOJA}"
        ficha = c.get(f"{rota}?tab=ecommerce")
        assert ficha.status_code == 200
        assert ficha.text.count("data-produto-slot") == 7
        assert "Foto Principal / Capa" in ficha.text and "Fotos e Vídeos do Produto" in ficha.text
        assert 'form="produto-slot-envio-6"' in ficha.text
        principal, externo = ficha.text.split('<form id="record-form"', 1)[1].split("</form>", 1)
        assert '<form' not in principal and 'id="produto-slot-envio-6"' in externo
        hdr = {"accept": "application/json"}

        def enviar(pos, nome, arquivo):
            return c.post(f"{raiz}/{pos}", files={"arquivo": (nome, arquivo, "application/octet-stream")},
                          headers=hdr, follow_redirects=False)

        assert enviar(0, "invalido.png", b"nao e uma imagem").status_code == 422
        img = enviar(0, "foto.png", _foto())
        assert img.status_code == 200, (img.status_code,img.text)
        url = img.json()["slot"]["url"]
        assert c.get(url).headers["content-type"] == "image/jpeg"
        ident = url.rsplit("=",1)[1]
        assert publico.get(f"{loja}/imagem/{pid}").status_code == 404
        assert publico.get(f"/s/{chave}/midia/{ident}").status_code == 404
        assert publico.get(f"{loja}/produto/{pid}").status_code == 404
        assert comum.get(url).status_code == 403
        assert comum.post(f"{raiz}/0/remover").status_code == 403

        c.post(f"{rota}/publicacao-loja", data={"publicado": "true", "descricao": "Confirmada"}, follow_redirects=False)
        assert publico.get(f"{loja}/imagem/{pid}").headers["Content-Type"] == "image/jpeg"
        assert publicar_legacy(c, pid).status_code == 303

        video = enviar(0, "curto.mp4", _video())
        assert video.status_code == 200, video.text
        url2 = video.json()["slot"]["url"]
        vid = url2.rsplit("=",1)[1]
        assert video.json()["slot"]["tipo"] == "video"
        assert enviar(6, "segunda.png", _foto()).status_code == 200
        assert enviar(7, "fora.png", _foto()).status_code == 404
        pg = publico.get(f"{loja}/produto/{pid}")
        assert "Vídeos do produto" in pg.text and "Texto do editor antigo" in pg.text
        assert publico.get(f"{loja}/imagem/{pid}").headers["content-type"] == "image/jpeg"
        clip = publico.get(f"{loja}/imagem/{pid}/{vid}", headers={"Range": "bytes=0-23"})
        assert clip.status_code == 206 and len(clip.content) == 24 and clip.headers["content-type"] == "video/mp4"
        assert publico.get(f"{loja}/imagem/{pid}/{vid}").headers["cache-control"] == "no-store"
        assert publico.get(f"/s/{chave_b}{S.LOJA}/imagem/{pid}/{vid}").status_code == 404
        c.post("/empresa", data={"company_id": str(empresa_b), "next": "/produtos"})
        assert c.get(url2).status_code == 404
        assert enviar(0, "sem acesso.png", _foto()).status_code == 404
        c.post("/empresa", data={"company_id": str(cid), "next": rota})
        assert c.post(f"{raiz}/0/remover", headers=hdr).json() == {"slot": None}
        assert c.get(url2).status_code == 404
        assert publico.get(f"{loja}/imagem/{pid}/{vid}").status_code == 404
        with make_env("A", rollback=False) as env:
            loc = site_da_empresa(env)
            assert list(M.slots(env, loc, pid)) == [6]
    finally:
        with make_env("A", rollback=False) as env:
            loc = site_da_empresa(env)
            if loc:
                env.conn.execute("DELETE FROM ecommerce_publicacao WHERE site_id=%s AND produto_id=%s", (loc.id, pid))
            env["core.produto"].browse([pid]).write({"ativo": False})
        for sigla in criou:
            with make_env(sigla, rollback=False) as env:
                remover_site(env)


def publicar_legacy(c, pid):
    return c.post(f"/site/ecommerce/produtos/{pid}", data={"publicado": "true", "descricao": "Texto do editor antigo"},
                  follow_redirects=False)
