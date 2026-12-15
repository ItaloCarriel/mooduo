from __future__ import annotations

from io import BytesIO
import uuid

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from mooduo.addons.mooduo_ecommerce import ficha_publica as D, servico as S
from mooduo.addons.mooduo_website.midia import guardar
from mooduo.addons.mooduo_website.servico import criar_site, publicar_site, remover_site, site_da_empresa
from tests.test_ecommerce_site import _produto, _token


def test_video_aceita_so_provedores_e_canoniza():
    assert D.normalizar_video("https://youtu.be/Ab_CD23e450?si=seguimento") == "https://www.youtube.com/watch?v=Ab_CD23e450"
    assert D.normalizar_video("https://vimeo.com/123456?qualquer=1") == "https://vimeo.com/123456"
    assert D.normalizar_video("") == ""
    for url in ("javascript:alert(1)", "http://youtu.be/Ab_CD23e450",
                "https://youtube.com.exemplo.net/watch?v=Ab_CD23e450",
                "https://youtube.com@exemplo.net/watch?v=Ab_CD23e450", "https://youtu.be/fake"):
        with pytest.raises(S.LojaErro):
            D.normalizar_video(url)


def test_ficha_publica_galeria_variantes_favorito_e_compra_requer_conta(make_env,monkeypatch,tmp_path):
    from mooduo.web import app as W

    monkeypatch.setenv("MOODUO_SITE_MEDIA_DIR",str(tmp_path))
    sufixo = uuid.uuid4().hex[:8]
    criou = []
    sid = cat = p = v = oculto = None
    try:
        with make_env("A",rollback=False) as env:
            site = site_da_empresa(env)
            if not site:
                site = criar_site(env)
                criou.append("A")
            publicar_site(env)
            sid = site.id
            loja = f"/s/{site.subdominio}{S.LOJA}"
            S.criar_categoria(env,site,"Categoria "+sufixo)
            cat = next(c["id"] for c in S.categorias(env,site) if c["nome"]=="Categoria "+sufixo)
            nome = "Modelo "+sufixo
            p = _produto(env,nome,40).id
            v = _produto(env,"Modelo alternativo "+sufixo,47).id
            oculto = _produto(env,"Modelo não publicado "+sufixo,48).id
            for pid,ativo in ((p,True),(v,True),(oculto,False)):
                S.publicar_produto(env,site,pid,ativo=ativo,categoria=cat,descricao="Descrição de teste")
            D.salvar_detalhes(env,site,p,"https://vimeo.com/123456","6 meses declarados",sufixo,"Verde")
            D.salvar_detalhes(env,site,v,"","",sufixo,"Azul")
            D.salvar_detalhes(env,site,oculto,"","",sufixo,"Oculta")
            arquivo = BytesIO()
            Image.new("RGB",(32,32),"green").save(arquivo,format="PNG")
            foto = guardar(env,site,"teste.png",arquivo.getvalue()).id
            D.acrescentar_foto(env,site,p,foto,D.posicao_livre(env,site,p))
        with make_env("B",rollback=False) as env:
            outro = site_da_empresa(env)
            if not outro:
                outro = criar_site(env)
                criou.append("B")
            publicar_site(env)
            loja_b = f"/s/{outro.subdominio}{S.LOJA}"
        navegador = TestClient(W.app)
        ficha = navegador.get(f"{loja}/produto/{p}")
        assert ficha.status_code == 200 and "Modelo alternativo" in ficha.text
        for esperado in ("Azul", "Verde", "Fotos do produto","6 meses declarados","https://vimeo.com/123456"):
            assert esperado in ficha.text
        assert "Modelo não publicado" not in ficha.text and "Oculta" not in ficha.text
        assert navegador.get(f"{loja}/imagem/{p}/{foto}").headers["Content-Type"] == "image/jpeg"
        assert navegador.get(f"{loja}/imagem/{v}/{foto}").status_code == 404
        assert navegador.get(f"{loja_b}/imagem/{p}/{foto}").status_code == 404
        r = navegador.post(loja+"/acao", data={"acao":"favorito","produto":str(p),"loja_token":_token(ficha)})
        assert r.status_code == 200 and "Remover dos favoritos" in r.text
        favoritos = navegador.get(loja+"?favoritos=1")
        assert nome in favoritos.text and "Modelo alternativo" not in favoritos.text
        r = navegador.post(loja+"/acao", data={"acao":"comprar","produto":str(p),"quantidade":"1",
                                              "loja_token":_token(ficha)},follow_redirects=False)
        assert r.status_code == 303 and r.headers["Location"] == loja+"/conta"
        carrinho = navegador.get(loja+"/carrinho")
        assert "Entre para finalizar" in carrinho.text and nome in carrinho.text
        with make_env("A") as env:
            assert not env.conn.execute("SELECT 1 FROM ecommerce_pedido WHERE site_id=%s AND itens @> %s::jsonb",
                                        (sid,'[{"id":"'+str(p)+'"}]')).fetchone()
    finally:
        try:
            if sid and cat:
                with make_env("A", rollback=False) as env:
                    produtos = [pid for pid in (p, v, oculto) if pid]
                    env.conn.execute("DELETE FROM ecommerce_publicacao WHERE site_id=%s AND produto_id=ANY(%s)",
                                     (sid, produtos))
                    env.conn.execute("DELETE FROM ecommerce_categoria WHERE id=%s", (cat,))
        finally:
            for sigla in criou:
                with make_env(sigla, rollback=False) as env:
                    if site_da_empresa(env):
                        remover_site(env)
