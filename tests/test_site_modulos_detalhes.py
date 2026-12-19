import json

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_institucional.blocos_site import validar_blocos
from mooduo.addons.mooduo_institucional.modelos_site import pagina_do_modelo
from mooduo.site_publico import app as publico
from mooduo.site_publico.catalogo import MODULOS
from mooduo.site_publico.modulos_detalhes import DETALHES, ETIQUETAS_MODULOS
from mooduo.site_publico.paginas import DadosSite, renderizar


def _dados():
    paginas = []
    for caminho in ("/", "/solucoes", "/contato"):
        pagina = pagina_do_modelo("completo", caminho)
        paginas.append({**pagina, "blocos": validar_blocos(pagina["blocos"])})
    return DadosSite({"nome_fantasia": "Mooduo"}, {}, paginas=paginas,
                     ramos=[{"ramo": "varejo.petshop", "rotulo": "Pet Shop"}])


def test_catalogo_e_paginas_cobrem_todos_os_modulos():
    site = renderizar(_dados(), url_base="https://mooduo.example")
    catalogo, inicio = site["solucoes.html"], site["index.html"]
    assert 'href="/solucoes#modulos"' in inicio
    assert '<h2>Explore os módulos da Mooduo</h2>' in inicio
    assert 'href="/modulos/financeiro"' in inicio
    assert '<h3><a href="/modulos/pet-shop">Pet Shop</a></h3>' in catalogo
    modulos = [(codigo, nome) for _, lista in MODULOS for codigo, nome, _ in lista]
    assert set(ETIQUETAS_MODULOS) == set(DETALHES)
    assert 'class="ramo-modulos etiquetas-modulo"' in inicio
    assert ">Contas a pagar</li>" in inicio and ">Controle de pets</li>" in inicio
    assert len(DETALHES) == len(modulos) == 35
    assert len({val[0] for val in DETALHES.values()}) == len(DETALHES)
    for codigo, nome in modulos:
        slug, _, chamada, passos, _ = DETALHES[codigo]
        pagina = site[f"modulos/{slug}.html"]
        assert f'href="/modulos/{slug}"' in catalogo
        assert f"<h1>{nome}</h1>" in pagina
        assert chamada in pagina
        assert all(p in pagina for p in passos)
        assert 'href="/contato">Solicitar demonstração' in pagina
        assert f"https://mooduo.example/modulos/{slug}" in site["sitemap.xml"]


def test_sem_catalogo_nao_publica_paginas_nem_menu():
    dados = _dados()
    dados.paginas = [p for p in dados.paginas if p["caminho"] != "/solucoes"]
    site = renderizar(dados, url_base="https://mooduo.example")
    assert not any(nome.startswith("modulos/") for nome in site)
    assert "/solucoes#modulos" not in site["index.html"]


def test_serve_apenas_rotas_validas_do_snapshot(tmp_path, monkeypatch):
    pasta = tmp_path / "1"
    pasta.mkdir()
    (tmp_path / "atual").write_text("1")
    dados = _dados()
    for caminho in ("/privacidade", "/termos"):
        pagina = pagina_do_modelo("completo", caminho)
        dados.paginas.append({**pagina, "blocos": validar_blocos(pagina["blocos"])})
    dados.documentos = {
        "privacidade": {"numero": 2, "vigente_de": "18/12/2026", "texto": "Aviso de privacidade de teste."},
        "termos": {"numero": 3, "vigente_de": "18/12/2026", "texto": "Termos de uso de teste."},
    }
    dados.aceite = "Política de privacidade, versão 2"
    (pasta / "aceite.json").write_text(json.dumps({"versao_texto": dados.aceite}), encoding="utf-8")
    for nome, conteudo in renderizar(dados, url_base="https://mooduo.example").items():
        arquivo = pasta / nome
        arquivo.parent.mkdir(exist_ok=True, parents=True)
        if isinstance(conteudo, bytes):
            arquivo.write_bytes(conteudo)
        else:
            arquivo.write_text(conteudo, "utf-8")
    monkeypatch.setattr(publico, "RAIZ", tmp_path)
    entrada = tmp_path / "entrada"
    monkeypatch.setattr(publico, "ENTRADA", entrada)
    monkeypatch.setattr(publico, "_ENVIOS", {})
    with TestClient(publico.app) as c:
        assert c.get("/").status_code == 200
        for detalhes in DETALHES.values():
            r = c.get("/modulos/" + detalhes[0])
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/html")
        assert c.get("/modulos/inexistente").status_code == 404
        assert c.get("/modulos/financeiro.html").status_code == 404
        assert c.get("/modulos/financeiro/extra").status_code == 404
        contato = c.get("/contato")
        assert 'action="/contato/envio"' in contato.text and dados.aceite in contato.text
        assert "Aviso de privacidade de teste." in c.get("/privacidade").text
        assert "Termos de uso de teste." in c.get("/termos").text
        assert "Aviso de privacidade de teste." not in c.get("/termos").text
        envio = {"nome": "Pessoa de Teste", "email": "teste@example.invalid", "telefone": "69999990000"}
        assert c.post("/contato/envio", data=envio).status_code == 422
        assert not entrada.exists()
        assert c.post("/contato/envio", data={**envio, "aceite": "1"}).status_code == 200
        (arquivo,) = list(entrada.glob("*.json"))
        assert json.loads(arquivo.read_text(encoding="utf-8"))["versao_texto"] == dados.aceite
