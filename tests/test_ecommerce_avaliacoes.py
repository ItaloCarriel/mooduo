"""Compra verificada, moderação, foto e isolamento das avaliações."""
from __future__ import annotations

import io
import re
import uuid

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from psycopg.types.json import Jsonb

from mooduo.addons.mooduo_ecommerce import avaliacoes as R, servico as S
from mooduo.addons.mooduo_website.servico import criar_site, publicar_site, remover_site, site_da_empresa


def _token(resp):
    return re.search(r'name="loja_token" value="([^"]+)"', resp.text).group(1)


def _publicar(env, produto):
    site = site_da_empresa(env)
    criado = not site
    if criado:
        site = criar_site(env)
    publicar_site(env)
    if produto:
        p = env["core.produto"].create({"company_id":env.company_id,"sku":uuid.uuid4().hex,
                                        "nome":"Produto da avaliação","preco_base":10})
        S.publicar_produto(env,site,p.id,ativo=True,categoria=None,descricao="")
        return site, criado, p.id
    return site, criado, None


def test_avaliacao_foto_moderacao_e_compra_autenticada(make_env, request):
    from mooduo.web import app as W

    email = f"{uuid.uuid4().hex}@example.invalid"
    with make_env("A", rollback=False) as env:
        site, criado, produto = _publicar(env, True)
        raiz = f"/s/{site.subdominio}{S.LOJA}"
    with make_env("B", rollback=False) as env:
        outro, criada_2, _ = _publicar(env, False)
        raiz_b = f"/s/{outro.subdominio}{S.LOJA}"
    ficha = f"{raiz}/produto/{produto}"
    cliente = TestClient(W.app)

    def limpar():
        with make_env("A",rollback=False) as env:
            env.conn.execute("DELETE FROM ecommerce_pedido WHERE company_id=%s AND email=%s",(env.company_id,email))
            env.conn.execute("DELETE FROM ecommerce_cliente WHERE company_id=%s AND email=%s",(env.company_id,email))
            env.conn.execute("DELETE FROM ecommerce_publicacao WHERE company_id=%s AND produto_id=%s",(env.company_id,produto))
            if criado:
                remover_site(env)
        if criada_2:
            with make_env("B",rollback=False) as env:
                remover_site(env)
    request.addfinalizer(limpar)

    assert "Opiniões do produto" not in cliente.get(ficha).text
    assert cliente.post(ficha+"/avaliacao",files={"nota":(None,"5")}).status_code == 403
    senha = "senha-sintetica-2026"
    pag = cliente.get(raiz+"/conta")
    assert cliente.post(raiz+"/acao", data={"acao":"cadastrar","nome":"Pessoa teste","email":email,
        "senha":senha,"confirmacao":senha,"loja_token":_token(pag)}, follow_redirects=False).status_code == 303
    t = _token(cliente.get(ficha))
    form = {"nota":(None,"5"),"comentario":(None,"Foto real do teste <b>escapar</b>"),"loja_token":(None,t)}
    assert cliente.post(ficha+"/avaliacao",files=form).status_code == 422
    with make_env("A",rollback=False) as env:
        conta = env.conn.execute("SELECT id FROM ecommerce_cliente WHERE email=%s",(email,)).fetchone()[0]
        pid = uuid.uuid4()
        env.conn.execute("""INSERT INTO ecommerce_pedido (id,company_id,site_id,chave,numero,nome,email,itens,
            subtotal,frete,entrega,pagamento,estado,cliente_loja_id)
           VALUES (%s,%s,%s,%s,%s,'Teste',%s,%s,10,0,'Retirada','Manual','pendente',%s)""",
            (pid,env.company_id,site.id,uuid.uuid4(),"WEB-"+pid.hex,email,Jsonb([{"id":str(produto)}]),conta))
    assert cliente.post(ficha+"/avaliacao",files=form).status_code == 422
    with make_env("A",rollback=False) as env:
        env.conn.execute("UPDATE ecommerce_pedido SET estado='pago' WHERE id=%s",(pid,))
    assert "Avalie sua compra" in cliente.get(ficha).text
    assert cliente.post(ficha+"/avaliacao",files={**form,"loja_token":(None,"inválido")}).status_code == 403
    im=io.BytesIO()
    Image.new("RGB",(32,32),"red").save(im,format="PNG")
    resposta = cliente.post(ficha+"/avaliacao",files={**form,"foto":("teste.png",im.getvalue(),"image/png")},
                             follow_redirects=False)
    assert resposta.status_code == 303, resposta.text[:2500]
    assert "aguarda moderação" in cliente.get(ficha).text
    assert "Opiniões do produto" not in TestClient(W.app).get(ficha).text
    assert cliente.post(ficha+"/avaliacao",files=form).status_code == 422
    with make_env("A") as env:
        rid = R.moderacao(env,site,"pendente",1)[0]["id"]
        assert R.foto(env,site,rid,publica=False).startswith(b"\xff\xd8")
    foto = f"{raiz}/foto-avaliacao/{rid}"
    assert cliente.get(foto).status_code == 404
    with make_env("B",allowed="AB") as env:
        assert not R.moderar(env,outro,rid,"publicada")
    with make_env("A",rollback=False) as env:
        assert R.moderar(env,site,rid,"publicada")
    publicada = TestClient(W.app).get(ficha)
    assert "5,0 de 5" in publicada.text and "&lt;b&gt;escapar&lt;/b&gt;" in publicada.text
    assert email not in publicada.text
    assert "Nenhuma avaliação com esse filtro" in cliente.get(ficha+"?nota_av=4").text
    assert cliente.get(foto).headers["content-type"] == "image/jpeg"
    assert cliente.get(foto).headers["cache-control"] == "private, no-store"
    assert cliente.get(f"{raiz_b}/foto-avaliacao/{rid}").status_code == 404
    with make_env("A",rollback=False) as env:
        assert R.moderar(env,site,rid,"oculta")
    assert cliente.get(foto).status_code == 404


def test_recodificacao_nao_aceita_arquivo_falso():
    with pytest.raises(S.LojaErro):
        R._foto(b"<script>imagem falsa</script>")
    with pytest.raises(S.LojaErro):
        R._foto(b"x"*(R.MAX_FOTO+1))
