"""Site: entrada inválida no editor/prévia/mídia não vira 500, e o formulário público só aceita formulário publicado."""
from mooduo.seed import ADMIN_PASSWORD  # senha descartável dos testes (tests/conftest.py)
import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_website.servico import (
    SiteErro, arquivar_pagina, criar_pagina, criar_site, publicar_pagina, publicar_site, registrar_envio, remover_site,
    site_da_empresa,
)
from mooduo.orm import Filter


def _ids(nos, tipo):
    for no in nos or []:
        if no.get("tipo") == tipo:
            yield no["id"]
        yield from _ids(no.get("filhos"), tipo)


@pytest.fixture
def site_a(make_env):
    with make_env("A", rollback=False) as env:
        remover_site(env)
        criar_site(env)
        publicar_site(env)
        site = site_da_empresa(env)
        home = env["site.pagina"].search(Filter.eq("caminho", "/"), limit=1)
        arquivada = criar_pagina(env, "Arquivada TESTE")
        arquivar_pagina(env, arquivada)
        dados = {"sub": site.subdominio, "home": home.id, "arquivada": arquivada.id}
    yield dados
    with make_env("A", rollback=False) as env:
        env.conn.execute("DELETE FROM sync_outbox WHERE event_type = 'site.pagina.publicada'")
        remover_site(env)


@pytest.fixture
def cliente(site_a):
    from mooduo.web.app import app

    with TestClient(app, raise_server_exceptions=False) as c:
        c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
        yield c


@pytest.mark.parametrize("corpo", [b"nao json", b"[1]", b'"x"'])
def test_salvar_estrutura_com_corpo_invalido_responde_422(cliente, site_a, corpo):
    r = cliente.put(f"/site/paginas/{site_a['home']}/estrutura", content=corpo,
                    headers={"content-type": "application/json"})
    assert r.status_code == 422 and r.json()["ok"] is False


def test_previa_de_pagina_excluida_ou_inexistente_responde_404(cliente, site_a):
    assert cliente.get(f"/site/paginas/{site_a['arquivada']}/preview").status_code == 404
    assert cliente.get(f"/site/paginas/{uuid.uuid4()}/preview").status_code == 404
    assert cliente.get(f"/site/paginas/{site_a['home']}/preview").status_code == 200


def test_formulario_de_agendamento_na_previa_do_modelo_envia_sem_403_e_nao_grava(cliente, make_env):
    """Log de 01/12/2026: o agendamento na prévia do modelo salão postava para a própria prévia ("#/...") e dava 403."""
    cliente.sem_csrf_auto = True          # a página do site não carrega o csrf.js: vale só o que está no HTML
    tela = cliente.get("/site/modelos/salao/previa?p=agendamento")
    assert tela.status_code == 200
    form = re.search(r'<form class="site-form" id="agendamento" method="post" action="([^"]+)">(.*?)</form>',
                     tela.text, re.S)
    assert form, "a prévia do salão deveria ter o formulário de agendamento"
    acao, corpo = form.group(1), form.group(2)
    assert acao.startswith("/site/modelos/salao/previa/envio/")
    token = re.search(r'name="csrf_token" value="([^"]+)"', corpo)
    assert token, "o formulário da prévia precisa levar o csrf_token"
    dados = {"csrf_token": token.group(1), "website": "", "nome": "TESTE Previa", "telefone": "+5569999999999",
             "email": "teste@exemplo.invalid", "opcao": "Corte", "data": "2026-12-01", "periodo": "Manhã",
             "mensagem": "teste"}
    r = cliente.post(acao, data=dados, follow_redirects=False)
    assert r.status_code == 200 and "nada foi enviado" in r.text
    sem_token = {k: v for k, v in dados.items() if k != "csrf_token"}
    assert cliente.post(acao, data=sem_token, follow_redirects=False).status_code == 403   # CSRF continua valendo
    assert cliente.post("/site/modelos/nao-existe/previa/envio/x", data=dados).status_code == 404
    with make_env("A") as env:
        assert env["site.envio"].search_count(Filter.eq("nome", "TESTE Previa")) == 0

def test_midia_sem_arquivo_responde_422(cliente, site_a):
    r = cliente.post("/site/midia", data={"arquivo": "texto"})
    assert r.status_code == 422 and r.json()["erro"] == "Escolha uma imagem."


def test_envio_para_formulario_que_nao_existe_e_recusado(cliente, site_a, make_env):
    r = cliente.post(f"/s/{site_a['sub']}/envio/{uuid.uuid4()}", data={"nome": "TESTE", "mensagem": "spam"})
    assert r.status_code == 422 and "Formulário desconhecido" in r.text
    with make_env("A") as env:
        assert env["site.envio"].search_count(Filter.eq("nome", "TESTE")) == 0


def test_envio_aceita_formulario_publicado_e_recusa_o_que_so_esta_no_rascunho(make_env):
    try:
        with make_env("C", rollback=False) as env:
            remover_site(env)
            criar_site(env, "servicos")
            site = site_da_empresa(env)
            home = env["site.pagina"].search(Filter.eq("caminho", "/"), limit=1)
            bloco = next(_ids(home.rascunho, "formulario"))
            with pytest.raises(SiteErro, match="Formulário desconhecido"):      # ainda não publicado
                registrar_envio(env, site, bloco, "TESTE", "", "Oi", "1.1.1.1")
            publicar_pagina(env, home)
            registrar_envio(env, site, bloco, "TESTE", "", "Oi", "1.1.1.1")
            assert env["site.envio"].search_count(Filter.eq("bloco_id", uuid.UUID(bloco))) == 1
    finally:
        with make_env("C", rollback=False) as env:
            env.conn.execute("DELETE FROM sync_outbox WHERE event_type = 'site.pagina.publicada'")
            remover_site(env)


# ---------------------------------------------------------------- editor (JS, rodado no Node)
JS = Path(__file__).resolve().parents[1] / "mooduo" / "web" / "static" / "site-editor.js"


@pytest.mark.skipif(not shutil.which("node"), reason="Node não instalado")
def test_editor_gera_uuid_valido_sem_randomuuid():
    """Pelo IP da rede (http, contexto inseguro) não há crypto.randomUUID; o id do bloco novo tem de ser UUID."""
    fonte = JS.read_text(encoding="utf-8")
    m = re.search(r"  function id\(\) \{.*?\n  \}\n", fonte, re.S)
    assert m, "função id() não encontrada"
    # o Node tem crypto global com randomUUID: o bloco é isolado para enxergar só o crypto de um navegador em http
    prog = ("const window = {crypto: {getRandomValues: (b) => require('crypto').randomFillSync(b)}};\n"
            "const crypto = window.crypto;\n"
            + m.group(0) + "\nconst a = []; for (let i = 0; i < 50; i++) a.push(id()); console.log(JSON.stringify(a));")
    saida = subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=30)
    assert saida.returncode == 0, saida.stderr
    ids = json.loads(saida.stdout)
    assert len(set(ids)) == 50
    for i in ids:
        assert uuid.UUID(i).version == 4 and str(uuid.UUID(i)) == i


def test_editor_mostra_o_motivo_quando_nao_salva_ou_nao_envia_imagem():
    fonte = JS.read_text(encoding="utf-8")
    assert "res.j.erro" in fonte and "j.erro ||" in fonte


# ---------------------------------------------------------------- decisões do dono (24/11/2026)
def test_publicar_religa_o_site_que_estava_fora_do_ar(make_env, site_a):
    from mooduo.addons.mooduo_website.servico import definir_no_ar

    with make_env("A") as env:
        site = site_da_empresa(env)
        definir_no_ar(env, site, False)
        publicar_pagina(env, env["site.pagina"].browse([site_a["home"]]))
        assert site_da_empresa(env).no_ar is True                # uma página: volta ao ar
        definir_no_ar(env, site_da_empresa(env), False)
        publicar_site(env)
        assert site_da_empresa(env).no_ar is True                # todas: também volta


def test_botao_publicar_do_editor_publica_todas_as_paginas(cliente, site_a, make_env):
    with make_env("A", rollback=False) as env:
        nova = criar_pagina(env, "Nova TESTE")                     # rascunho que nunca foi publicado
        nova_id = nova.id
    editor = cliente.get(f"/site/paginas/{site_a['home']}").text
    assert 'action="/site/publicar"' in editor and "Publicar todas as páginas" in editor
    assert f'action="/site/paginas/{site_a["home"]}/publicar"' not in editor
    assert "data-confirm=" in editor                             # avisa que não é só a página aberta
    r = cliente.post("/site/publicar", data={"volta": f"/site/paginas/{site_a['home']}"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/site/paginas/{site_a['home']}"
    with make_env("A") as env:
        assert env["site.pagina"].browse([nova_id]).publicado_versao_id    # a outra página também foi
    r = cliente.post("/site/publicar", data={"volta": "https://fora.example/x"}, follow_redirects=False)
    assert r.headers["location"] == "/site"                     # não redireciona para fora


def test_tela_do_site_pede_confirmacao_para_publicar_todas(cliente, site_a):
    tela = cliente.get("/site").text
    assert "Publicar todas as páginas" in tela and 'data-confirm-title="Publicar o site?"' in tela
