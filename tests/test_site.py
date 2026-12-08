"""Site da empresa: modelo, blocos, publicação, isolamento e a página pública."""

from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website.blocos import validar_arvore
from mooduo.addons.mooduo_website.cores import tema_css
from mooduo.addons.mooduo_website.modelos import CODIGOS, paginas_do_modelo
from mooduo.addons.mooduo_website.servico import (
    SiteErro, arquivar_pagina, atualizar_pagina, criar_pagina, criar_site, paginas_ativas, publicar_pagina,
    publicar_site, reaplicar_modelo, remover_site, reverter, salvar_estrutura, site_da_empresa, versoes,
)
from mooduo.orm import Filter


def _ids(nos, tipo):
    for no in nos or []:
        if no.get("tipo") == tipo:
            yield no["id"]
        yield from _ids(no.get("filhos"), tipo)


def test_modelo_do_segmento_cria_paginas_filhas(make_env):
    with make_env("A") as env:
        site = criar_site(env)
        caminhos = {p.caminho: p.parent_id for p in paginas_ativas(env, site)}
        assert set(caminhos) == {"/", "/produtos", "/galeria", "/sobre", "/depoimentos", "/contato"}
        inicio = env["site.pagina"].search(Filter.eq("eh_inicio", True), limit=1)
        assert all(pai == inicio.id for c, pai in caminhos.items() if c != "/")
        assert site.subdominio
        assert site.tema["paleta"] == "empresa"
        assert env.conn.execute("SELECT 1 FROM site_endereco WHERE chave = %s", (site.subdominio,)).fetchone()

    with make_env("B") as env:
        site = criar_site(env)
        assert {p.caminho for p in paginas_ativas(env, site)} == {
            "/", "/cardapio", "/reservas", "/galeria", "/sobre", "/depoimentos", "/contato"}

    with make_env("C") as env:
        site = criar_site(env)
        assert {p.caminho for p in paginas_ativas(env, site)} == {
            "/", "/servicos", "/orcamento", "/sobre", "/depoimentos", "/contato"}
        home = env["site.pagina"].search(Filter.eq("caminho", "/"), limit=1)
        assert list(_ids(home.rascunho, "formulario"))


@pytest.mark.parametrize("codigo", CODIGOS)
def test_todos_os_modelos_passam_na_validacao(make_env, codigo):
    with make_env("A") as env:
        site = criar_site(env)
        _cab, _rod, paginas = paginas_do_modelo(codigo, "Fino Faro Rações")
        assert paginas[0]["origem"] == "modelo:inicio"
        assert len({p["slug"] for p in paginas}) == len(paginas)
        for pagina in paginas:
            validar_arvore(env, site.id, pagina["blocos"])


def test_trocar_modelo_exclui_paginas_do_modelo_anterior_e_mantem_as_da_pessoa(make_env):
    with make_env("A") as env:
        site = criar_site(env, "varejo")
        minha = criar_pagina(env, "Promoções")
        reaplicar_modelo(env, "petshop")
        caminhos = {p.caminho for p in paginas_ativas(env, site)}
        assert {"/banho-e-tosa", "/agendamento", "/produtos", "/promocoes"} <= caminhos
        assert "/galeria" not in caminhos
        assert env["site.pagina"].browse([minha.id]).ativo


def test_site_usa_as_cores_da_empresa(make_env):
    with make_env("A") as env:
        site = criar_site(env)
        env["core.company"].browse([env.company_id]).write(
            {"report_cor_primaria": "#AA3300", "report_cor_secundaria": "#225588"})
        css = tema_css(env, site.tema)
        assert css["primaria"] == "#aa3300" and css["secundaria"] == "#225588"
        assert css["tinta"] == "#ffffff"
        # paleta própria do site ignora a cor da empresa
        css = tema_css(env, {**site.tema, "paleta": "noite"})
        assert css["primaria"] == "#2f5bd3"


def test_site_sem_barro_nem_georgia(make_env):
    """A paleta "barro" e a fonte Georgia saíram do editor (sem estética Claude): o site gravado com elas
    mostra a paleta mata e Inter, sem perder a cor que o cliente personalizou."""
    from pathlib import Path

    from mooduo.addons.mooduo_website.blocos import FONTES, PALETAS
    from mooduo.addons.mooduo_website.render import fonte_css

    assert "Georgia" not in FONTES and "barro" not in PALETAS
    assert "serif" not in fonte_css({"fonte": "Georgia"}).replace("sans-serif", "")
    antigo = {"paleta": "barro", "primaria": "#8C4A2F", "secundaria": "#C48A2C", "superficie": "#F8F3EE",
              "texto": "#123456", "fundo": "#FFFCF8", "fonte": "Georgia", "raio": "16px"}
    with make_env("A") as env:
        css = tema_css(env, antigo)
        assert css["paleta"] == "mata" and css["primaria"] == "#0b6b57" and css["fundo"] == "#ffffff"
        assert css["texto"] == "#123456" and css["fonte_nome"] == "Inter" and css["raio"] == "16px"
        site = criar_site(env)
        env.conn.execute("UPDATE site_site SET tema = %s::jsonb, publicado_tema = %s::jsonb WHERE id = %s",
                         (json.dumps(antigo), json.dumps(antigo), site.id))
        sql = Path(__file__).resolve().parents[1] / "mooduo/addons/mooduo_website/migrations/0007_tema_sem_barro_georgia.sql"
        env.conn.execute(sql.read_text(encoding="utf-8"))
        tema, publicado = env.conn.execute("SELECT tema, publicado_tema FROM site_site WHERE id = %s",
                                           (site.id,)).fetchone()
        for t in (tema, publicado):
            assert t["paleta"] == "mata" and t["fonte"] == "Inter" and t["raio"] == "16px"
            assert t["primaria"] == "#0b6b57" and t["secundaria"] == "#245c9a" and t["fundo"] == "#ffffff"
            assert t["texto"] == "#123456"   # cor personalizada fica


def test_rascunho_recusa_bloco_desconhecido_e_script(make_env):
    with make_env("A") as env:
        criar_site(env)
        pagina = env["site.pagina"].search(Filter.eq("caminho", "/"), limit=1)
        with pytest.raises(SiteErro):
            salvar_estrutura(env, pagina, [{"id": str(uuid.uuid4()), "tipo": "html", "props": {}, "filhos": []}])
        with pytest.raises(SiteErro):
            validar_arvore(env, pagina.site_id, [{
                "tipo": "botao", "props": {"rotulo": "Ok", "url": "javascript:alert(1)"}, "filhos": []}])
        with pytest.raises(SiteErro):
            validar_arvore(env, pagina.site_id, [{
                "tipo": "depoimentos", "props": {"itens": "não é lista"}, "filhos": []}])
        salvar_estrutura(env, pagina, [{"tipo": "texto", "props": {"texto": "<script>alert(1)</script>Olá"}, "filhos": []}])
        pagina = env["site.pagina"].browse([pagina.id])
        assert "<script>" not in json.dumps(pagina.rascunho)
        assert pagina.rascunho[0]["props"]["texto"] == "alert(1)Olá"


def test_publicar_reverter_e_redirecionar(make_env):
    with make_env("A") as env:
        criar_site(env)
        home = env["site.pagina"].search(Filter.eq("caminho", "/"), limit=1)
        produtos = env["site.pagina"].search(Filter.eq("caminho", "/produtos"), limit=1)
        publicar_pagina(env, home)
        assert site_da_empresa(env).no_ar
        assert env["sync.outbox"].search(Filter.eq("event_type", "site.pagina.publicada"), limit=1)
        salvar_estrutura(env, home, [{"tipo": "texto", "props": {"texto": "Só no rascunho"}, "filhos": []}])
        publicada = env["site.versao"].browse([env["site.pagina"].browse([home.id]).publicado_versao_id])
        assert "Só no rascunho" not in json.dumps(publicada.arvore)
        atualizar_pagina(env, produtos, slug="catalogo", titulo_seo="Catálogo", descricao_seo="Itens",
                         palavras_chave="pao, queijo")
        produtos = env["site.pagina"].browse([produtos.id])
        assert produtos.caminho == "/catalogo"
        redir = env["site.redirecionamento"].search(Filter.eq("caminho_antigo", "/produtos"), limit=1)
        assert redir.caminho_novo == "/catalogo"
        filha = criar_pagina(env, "Queijo", produtos.id)
        assert filha.caminho == "/catalogo/queijo"
        with pytest.raises(SiteErro):
            arquivar_pagina(env, produtos)
        primeira = env["site.versao"].search(Filter.eq("pagina_id", home.id), limit=1).id
        reverter(env, env["site.pagina"].browse([home.id]), primeira)
        assert len(list(versoes(env, env["site.pagina"].browse([home.id])))) == 2


def test_isolamento_entre_empresas(make_env):
    with make_env("A", rollback=False) as env:
        criar_site(env)
    try:
        with make_env("B") as env:
            assert not site_da_empresa(env)
        with make_env("A") as env:
            assert site_da_empresa(env).segmento == "varejo"
    finally:
        with make_env("A", rollback=False) as env:
            remover_site(env)


def test_pagina_publica_formulario_e_editor(make_env):
    with make_env("A", rollback=False) as env:
        criar_site(env)
        sub = site_da_empresa(env).subdominio
        publicar_site(env)
        env["core.produto"].create({"sku": "AAA-SITE", "nome": "AAA Site", "preco_base": 10})
    try:
        from mooduo.web.app import app

        with TestClient(app) as cliente:
            pagina = cliente.get(f"/s/{sub}/")
            assert pagina.status_code == 200
            assert "AAA Site" in pagina.text
            assert "R$" in pagina.text
            assert "--site-secundaria:" in pagina.text
            assert cliente.get(f"/s/{sub}/produtos").status_code == 200
            assert cliente.get(f"/s/{sub}/nao-existe").status_code == 404
            css = cliente.get("/static/site.css")
            assert "max-width: 720px" in css.text
            cliente.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            tela = cliente.get("/site")
            assert tela.status_code == 200 and "Páginas" in tela.text and "Varejo" in tela.text
            assert "Pet shop" in tela.text and "Cores da empresa" in tela.text
            assert 'src="/site/modelos/petshop/previa"' in tela.text
            for codigo in ("petshop", "restaurante", "industria"):
                previa_modelo = cliente.get(f"/site/modelos/{codigo}/previa")
                assert previa_modelo.status_code == 200 and "site-banner" in previa_modelo.text
            assert cliente.get("/site/modelos/petshop/previa?p=banho-e-tosa").status_code == 200
            assert cliente.get("/site/modelos/nao-existe/previa").status_code == 404
            with make_env("A") as env:
                home_id = env["site.pagina"].search(Filter.eq("caminho", "/"), limit=1).id
            editor = cliente.get(f"/site/paginas/{home_id}")
            assert "Texto" in editor.text and "data-tipo=\"imagem\"" in editor.text
            assert "data-tipo=\"depoimentos\"" in editor.text
            salvo = cliente.put(f"/site/paginas/{home_id}/estrutura",
                                json={"arvore": [{"tipo": "texto", "props": {"texto": "Texto do editor"}, "filhos": []}]})
            assert salvo.status_code == 200 and salvo.json()["ok"]
            previa = cliente.get(f"/site/paginas/{home_id}/preview")
            assert "Texto do editor" in previa.text
            assert f'class="site-marca" href="/site/paginas/{home_id}/preview"' in previa.text   # a marca fica na prévia
            publicado = cliente.get(f"/s/{sub}/")
            assert "Texto do editor" not in publicado.text
            cliente.post(f"/site/paginas/{home_id}/publicar")
            assert "Texto do editor" in cliente.get(f"/s/{sub}/").text
        with make_env("C", rollback=False) as env:
            criar_site(env, "servicos")
            sub_c = site_da_empresa(env).subdominio
            home_c = env["site.pagina"].search(Filter.eq("caminho", "/"), limit=1)
            bloco = next(_ids(home_c.rascunho, "formulario"))
            publicar_pagina(env, home_c)
        with TestClient(app) as cliente:
            home_c_html = cliente.get(f"/s/{sub_c}/")
            assert home_c_html.status_code == 200
            assert f"/s/{sub_c}/servicos" not in home_c_html.text
            resp = cliente.post(f"/s/{sub_c}/envio/{bloco}", data={"nome": "Ana", "email": "ana@exemplo.com", "mensagem": "Preciso de visita"})
            assert resp.status_code == 200 and "Recebemos" in resp.text
            # orçamento: campos extras viram linhas da mensagem
            resp = cliente.post(f"/s/{sub_c}/envio/{bloco}", data={"nome": "Beto", "empresa": "ACME", "opcao": "Visita técnica",
                                                                   "mensagem": "Galpão de 2 mil m²"})
            assert resp.status_code == 200
            ruim = cliente.post(f"/s/{sub_c}/envio/{bloco}", data={"nome": "Ana", "email": "sem-arroba", "mensagem": "Oi"})
            assert ruim.status_code == 422
        with make_env("C") as env:
            assert env["site.envio"].search_count(Filter.eq("nome", "Ana")) == 1
            beto = env["site.envio"].search(Filter.eq("nome", "Beto"), limit=1)
            assert "Empresa: ACME" in beto.mensagem and "Escolha: Visita técnica" in beto.mensagem
    finally:
        with make_env("A", rollback=False) as env:
            prod = env["core.produto"].search(Filter.eq("sku", "AAA-SITE"), limit=1)
            if prod:
                prod.archive()
                env.conn.execute("DELETE FROM sync_outbox WHERE aggregate_id = %s", (prod.id,))
            env.conn.execute("DELETE FROM sync_outbox WHERE event_type = 'site.pagina.publicada'")
            remover_site(env)
        with make_env("C", rollback=False) as env:
            env.conn.execute("DELETE FROM sync_outbox WHERE event_type = 'site.pagina.publicada'")
            remover_site(env)
