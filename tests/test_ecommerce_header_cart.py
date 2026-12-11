"""O carrinho da loja continua acessível no cabeçalho ao navegar no site."""
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_ecommerce import servico as S
from mooduo.addons.mooduo_website.servico import criar_site, publicar_site, remover_site, site_da_empresa
from tests.test_ecommerce_site import _produto, _token


def test_cabecalho_cart_aparece_em_paginas_e_atualiza_sem_criar_ou_trocar_carrinho(make_env, monkeypatch):
    from mooduo.web.app import app

    criados = []
    try:
        for sigla in ("A", "B"):
            with make_env(sigla, rollback=False) as env:
                site = site_da_empresa(env)
                if not site:
                    site = criar_site(env)
                    criados.append(sigla)
                publicar_site(env)
                if sigla == "A":
                    site_a = site.subdominio
                    pid = _produto(env, "Caneca no cabeçalho").id
                    S.publicar_produto(env, site, pid, ativo=True, categoria=None, descricao="")
                else:
                    site_b = site.subdominio

        browser = TestClient(app)
        base = "/s/" + site_a
        loja = base + S.LOJA
        ficha_url = loja + "/produto/" + str(pid)
        pagina = browser.get(base)
        assert 'aria-label="Carrinho: 0 itens, subtotal R$ 0,00"' in pagina.text
        assert f'href="{loja}/carrinho"' in pagina.text
        assert "no-store" in pagina.headers["Cache-Control"] and "Cookie" in pagina.headers["Vary"]
        ficha = browser.get(ficha_url)
        rota = loja + "/acao"
        dados = {"acao": "adicionar", "produto": str(pid), "quantidade": "2", "loja_token": _token(ficha)}
        resposta = browser.post(rota, data=dados)
        assert resposta.status_code == 200 and 'aria-label="Carrinho: 2 itens, subtotal R$ 20,00"' in resposta.text
        pagina = browser.get(base)
        assert 'aria-label="Carrinho: 2 itens, subtotal R$ 20,00"' in pagina.text
        assert '<dialog id="site-carrinho-gaveta"' in pagina.text
        assert 'Caneca no cabeçalho' in pagina.text and "Continuar para finalizar" in pagina.text
        assert 'aria-label="Carrinho: 0 itens, subtotal R$ 0,00"' in browser.get("/s/" + site_b).text
        assert 'aria-label="Carrinho: 2 itens, subtotal R$ 20,00"' in browser.get(base).text
        carrinho = browser.get(loja + "/carrinho")
        mudar = browser.post(rota, data={
            "acao": "atualizar", "produto": str(pid), "quantidade": "1", "loja_token": _token(carrinho), "gaveta": "1",
        }, follow_redirects=False)
        assert mudar.headers["Location"] == loja + "/carrinho?abrir_carrinho=1"
        carrinho = browser.get(mudar.headers["Location"])
        assert 'aria-label="Carrinho: 1 item, subtotal R$ 10,00"' in carrinho.text and "data-abrir" in carrinho.text
        resposta = browser.post(rota, data={"acao": "remover", "produto": str(pid),
                                           "loja_token": _token(carrinho), "gaveta": "1"})
        assert resposta.status_code == 200 and 'aria-label="Carrinho: 0 itens, subtotal R$ 0,00"' in resposta.text

        host = TestClient(app, base_url=f"https://{site_a}.sites.mooduo.app")
        pagina = host.get("/")
        assert 'href="/loja-online/carrinho"' in pagina.text
        assert host.get("/loja-online/carrinho").status_code == 200

        # Sem módulo ativo, a página não promete um carrinho que não existe.
        monkeypatch.setattr(S, "instalada", lambda env: False)
        pagina = browser.get(base)
        assert pagina.status_code == 200 and "site-carrinho-topo" not in pagina.text
    finally:
        for sigla in criados:
            with make_env(sigla, rollback=False) as env:
                if site_da_empresa(env):
                    remover_site(env)
