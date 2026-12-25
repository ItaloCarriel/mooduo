"""Site da Mooduo (mooduo_institucional): dados públicos, tema, modelos e páginas com blocos, documentos publicados que
não mudam, publicação que bloqueia o que falta, snapshot servido pelo site público (sem login e sem banco), prévia e
isolamento por empresa.

Dados sintéticos: e-mails em .invalid e textos de exemplo.
"""

from __future__ import annotations

import contextlib
import json

import psycopg
import pytest
from fastapi.testclient import TestClient

from mooduo import clock
from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.addons.mooduo_institucional import blocos_site as BS
from mooduo.addons.mooduo_institucional import servico as S
from mooduo.addons.mooduo_institucional.models import InstErro
from mooduo.orm import Filter
from mooduo.site_publico import app as SITE
from mooduo.site_publico import paginas as PG

PRIVACIDADE = "## Quem somos\nA Mooduo cuida dos dados de quem fala com ela.\n\nDados coletados: nome e WhatsApp."
TERMOS = "## Uso\nO site apresenta a Mooduo. Este texto é de exemplo."


def _preparar_site(env, *, publicar_docs: bool = True, modelo: str = "completo"):
    """O mínimo que a publicação exige, na empresa do env (tudo desfeito no fim do teste)."""
    env["inst.dados"].create({"whatsapp": "(69) 99999-0000", "email_publico": "contato@exemplo.invalid",
                              "encarregado_nome": "Encarregada de Teste",
                              "encarregado_email": "dpo@exemplo.invalid", "link_demo": "https://demo.exemplo.invalid",
                              "link_entrar": "https://app.exemplo.invalid/entrar"})
    env["inst.ramo"].create({"ramo": "servicos.salao", "rotulo": "Salão de beleza", "ja_vem": "Agenda\nCaixa",
                             "ordem": 10, "visivel": True})
    for tipo, texto in (("privacidade", PRIVACIDADE), ("termos", TERMOS)):
        doc = env["inst.documento"].create({"tipo": tipo, "numero": 1, "texto": texto,
                                            "vigente_de": clock.now().date()})
        if publicar_docs:
            S.publicar_documento(env, doc.id)
    S.aplicar_modelo(env, modelo)


def _pagina(env, caminho: str):
    return env["inst.pagina"].search(Filter.eq("caminho", caminho), limit=1)


def _form(blocos: list[dict], acao: str, **extra) -> dict:
    """O formulário que o editor envia: ordem, tipo e campos de cada bloco, e a ação do botão."""
    dados = {"acao": acao, "ordem": ",".join(b["id"] for b in blocos)}
    for b in blocos:
        dados[f"t-{b['id']}"] = b["tipo"]
        for chave, valor in b["props"].items():
            if isinstance(valor, list):                  # itens voltam do banco como lista; o editor manda linhas
                valor = "\n".join(f"{i.get('titulo', '')} | {i.get('texto', '')}" for i in valor)
            dados[f"p-{b['id']}-{chave}"] = valor
    dados.update(extra)
    return dados


@contextlib.contextmanager
def _institucional_ligado(conn, ligado: bool):
    """``so_a_mao``: o app só aparece na empresa em que o administrador liga (como no teste do CRM)."""
    with conn.transaction():
        for (cid,) in conn.execute("SELECT id FROM core_company").fetchall():
            conn.execute("""INSERT INTO core_company_module (company_id, module, ativo, origem) VALUES (%s,%s,%s,'manual')
                            ON CONFLICT (company_id, module) DO UPDATE SET ativo = EXCLUDED.ativo""",
                         (cid, "mooduo_institucional", ligado))
    SEG.limpar_cache()
    try:
        yield
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE module = 'mooduo_institucional'")
        SEG.limpar_cache()


# ----------------------------------------------------------------------------- regras e cadastro
def test_manifesto_sob_demanda_so_a_mao_e_no_perfil_da_base_central():
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    manifests = load_manifests(settings.addons_path)
    m = manifests["mooduo_institucional"]
    assert m.on_demand and not m.auto_install
    assert set(m.depends) == {"mooduo_core", "mooduo_settings", "mooduo_planos", "mooduo_crm"}
    assert "mooduo_institucional" in SEG.fecho_do_perfil("mooduo_interno", manifests)
    assert SEG.OPCIONAIS["mooduo_institucional"]["so_a_mao"]
    assert not SEG.validar_mapa(manifests) and not SEG.validar_perfis(manifests)


def test_sem_dados_a_publicacao_lista_o_que_falta(make_env):
    with make_env("A") as env:
        texto = " ".join(S.pendencias_para_publicar(env))
        assert "Dados públicos" in texto
        assert "Política de privacidade publicada e vigente" in texto
        assert "Uma página inicial ativa" in texto


def test_email_publico_invalido_e_recusado(make_env):
    with make_env("A") as env:
        dados = env["inst.dados"].create({"whatsapp": "(69) 99999-0000"})
        with pytest.raises(InstErro, match="e-mail inválido"):
            dados.write({"email_publico": "sem-arroba"})


def test_documento_publicado_nao_muda_nem_se_apaga(make_env):
    with make_env("A") as env:
        doc = env["inst.documento"].create({"tipo": "termos", "numero": 1, "texto": TERMOS,
                                            "vigente_de": clock.now().date()})
        S.publicar_documento(env, doc.id)
        doc = env["inst.documento"].browse([doc.id])        # relido: já publicado
        with pytest.raises(InstErro, match="não muda"):
            doc.write({"texto": "outro texto"})
        with pytest.raises(InstErro, match="não se apaga"):
            doc.unlink()
        # o banco segura mesmo sem o ORM
        with pytest.raises(psycopg.errors.RaiseException, match="não pode ser alterado"):
            env.conn.execute("UPDATE inst_documento SET texto = 'x' WHERE id = %s", (doc.id,))


def test_marcador_no_ramo_bloqueia_a_publicacao(make_env):
    with make_env("A") as env:
        _preparar_site(env)
        env["inst.ramo"].create({"ramo": "varejo.oficina", "rotulo": "Oficina [A DEFINIR]", "visivel": True})
        assert any("marcador" in e for e in S.pendencias_para_publicar(env))


def test_marcador_em_bloco_da_pagina_bloqueia(make_env):
    with make_env("A") as env:
        _preparar_site(env)
        home = _pagina(env, "/")
        S.salvar_blocos(env, home, [{"tipo": "hero", "props": {"titulo": "Olá [A DEFINIR]"}}])
        assert any('Página Início com texto "[...]"' in e for e in S.pendencias_para_publicar(env))


def test_documento_sem_publicacao_aparece_nas_pendencias(make_env):
    with make_env("A") as env:
        _preparar_site(env, publicar_docs=False)
        assert any("sem versão publicada vigente" in e for e in S.pendencias_para_publicar(env))


def test_sem_pagina_inicial_e_pendencia(make_env):
    with make_env("A") as env:
        _preparar_site(env)
        _pagina(env, "/").write({"inicial": False})
        assert any("página inicial" in e for e in S.pendencias_para_publicar(env))


def test_caminho_invalido_e_reservado_sao_recusados(make_env):
    with make_env("A") as env:
        with pytest.raises(InstErro, match="Endereço"):
            env["inst.pagina"].create({"nome": "X", "caminho": "/Planos"})
        with pytest.raises(InstErro, match="reservado"):
            env["inst.pagina"].create({"nome": "X", "caminho": "/health"})
        with pytest.raises(InstErro, match="Endereço"):
            env["inst.pagina"].create({"nome": "X", "caminho": "/a/b"})


def test_aplicar_modelo_cria_paginas_e_nao_troca_as_existentes(make_env):
    with make_env("A") as env:
        criadas = S.aplicar_modelo(env, "completo")
        assert len(criadas) == 6
        with pytest.raises(InstErro, match="já existem"):
            S.aplicar_modelo(env, "completo")
        assert len(S.paginas_do_sistema(env)) == 6


def test_restaurar_volta_o_conteudo_do_modelo(make_env):
    with make_env("A") as env:
        _preparar_site(env)
        home = _pagina(env, "/")
        n = len(home.blocos)
        S.salvar_blocos(env, home, [{"tipo": "texto", "props": {"titulo": "Só isto"}}])
        S.restaurar_blocos(env, _pagina(env, "/"))
        assert len(_pagina(env, "/").blocos) == n


def test_pagina_sem_modelo_nao_restaura(make_env):
    with make_env("A") as env:
        pagina = env["inst.pagina"].create({"nome": "Sobre", "caminho": "/sobre"})
        with pytest.raises(InstErro, match="não veio de um modelo"):
            S.restaurar_blocos(env, pagina)


@pytest.mark.parametrize("blocos, erro", [
    ([{"tipo": "script", "props": {}}], "desconhecido"),
    ([{"tipo": "texto", "props": {"html": "<b>x</b>"}}], "campo desconhecido"),
    ([{"tipo": "hero", "props": {"link": "javascript:alert(1)"}}], "use /caminho"),
    ([{"tipo": "hero", "props": {"titulo": "x" * 121}}], "passa de 120"),
    ([{"tipo": "cards", "props": {"itens": "\n".join(f"t{i} | x" for i in range(13))}}], "no máximo 12"),
    ([{"tipo": "documento", "props": {"tipo": "outro"}}], "escolha"),
    ([{"tipo": "texto", "props": {"estilo": "gigante"}}], "escolha"),
])
def test_blocos_invalidos_sao_recusados(blocos, erro):
    with pytest.raises(InstErro, match=erro):
        BS.validar_blocos(blocos)


def test_links_aceitos_e_recusados():
    assert BS.link_valido("/planos") == "/planos"
    assert BS.link_valido("#contato") == "#contato"
    assert BS.link_valido("https://exemplo.invalid/x") == "https://exemplo.invalid/x"
    assert BS.link_valido("whatsapp") == "whatsapp"
    for ruim in ("//evil.invalid", "javascript:alert(1)", "/com espaco", "ftp://x.invalid"):
        with pytest.raises(InstErro):
            BS.link_valido(ruim)


def test_tema_validado_e_usado_no_css(make_env):
    with make_env("A") as env:
        with pytest.raises(InstErro, match="#RRGGBB"):
            S.salvar_tema(env, {"cor_primaria": "vermelho"})
        with pytest.raises(InstErro, match="fonte"):
            S.salvar_tema(env, {"fonte": "Comic Sans"})
        salvo = S.salvar_tema(env, {"cor_primaria": "#1a2b3c", "fonte": "Serifada", "raio": "16px"})
        assert salvo["cor_primaria"] == "#1A2B3C"
        css = S.previa_tema_css(env)
        assert "--cor-primaria:#1A2B3C" in css and "--raio:16px" in css and "Georgia" in css
        # cor escura: texto sobre o primário fica branco
        assert "--cor-sobre-primaria:#FFFFFF" in css
    assert PG.tema_css({"cor_primaria": "#FFFF00"}).count("--cor-sobre-primaria:#1F1B24") == 1


# ----------------------------------------------------------------------------- publicação e snapshot
def test_publicacao_completa_serve_o_snapshot(make_env, tmp_path, monkeypatch):
    monkeypatch.setattr(SITE, "RAIZ", tmp_path)
    with make_env("A") as env:
        _preparar_site(env)
        assert S.pendencias_para_publicar(env) == []
        numero = S.publicar(env, diretorio=tmp_path, url_base="https://exemplo.invalid", criado_por="Teste")
        assert numero == 1
        assert (tmp_path / "atual").read_text(encoding="utf-8") == "1"

        cliente = TestClient(SITE.app)
        home = cliente.get("/")
        assert home.status_code == 200 and "Salão de beleza" in home.text
        assert "text/html" in home.headers["content-type"]
        assert cliente.get("/privacidade").status_code == 200
        assert "Quem somos" in cliente.get("/privacidade").text
        assert cliente.get("/termos").status_code == 200
        assert cliente.get("/planos").status_code == 200
        assert cliente.get("/contato").status_code == 200
        assert cliente.get("/tema.css").status_code == 200
        assert "--cor-primaria" in cliente.get("/tema.css").text
        assert cliente.get("/robots.txt").status_code == 200
        assert "https://exemplo.invalid/planos" in cliente.get("/sitemap.xml").text
        nao_achou = cliente.get("/nao-existe")
        assert nao_achou.status_code == 404 and "Página não encontrada" in nao_achou.text
        assert cliente.get("/health").json() == {"ok": True, "publicacao": "1"}
        cabecalhos = cliente.get("/").headers
        assert cabecalhos["x-content-type-options"] == "nosniff"
        assert "frame-ancestors 'none'" in cabecalhos["content-security-policy"]


def test_site_sem_publicacao_responde_manutencao(tmp_path, monkeypatch):
    monkeypatch.setattr(SITE, "RAIZ", tmp_path)
    resposta = TestClient(SITE.app).get("/")
    assert resposta.status_code == 503 and "atualizando" in resposta.text
    assert resposta.headers["retry-after"] == "600"


def test_texto_do_cadastro_e_escapado_na_pagina(make_env, tmp_path):
    with make_env("A") as env:
        _preparar_site(env)
        S.salvar_blocos(env, _pagina(env, "/"), [{"tipo": "hero", "props": {"titulo": "<script>alert(1)</script>"}},
                                                 {"tipo": "ramos", "props": {}}])
        env["inst.ramo"].create({"ramo": "varejo.oficina", "rotulo": "<img src=x onerror=1>", "visivel": True})
        S.publicar(env, diretorio=tmp_path, url_base="https://exemplo.invalid")
    pagina = (tmp_path / "1" / "index.html").read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in pagina and "<img src=x" not in pagina
    assert "&lt;script&gt;" in pagina and "&lt;img src=x" in pagina


def test_caminho_da_url_nao_vira_arquivo(tmp_path, monkeypatch):
    monkeypatch.setattr(SITE, "RAIZ", tmp_path)
    (tmp_path / "1").mkdir()
    (tmp_path / "1" / "index.html").write_text("ok", encoding="utf-8")
    (tmp_path / "atual").write_text("1", encoding="utf-8")
    (tmp_path / "segredo.txt").write_text("nao", encoding="utf-8")
    cliente = TestClient(SITE.app)
    for caminho in ("/../segredo.txt", "/%2e%2e/segredo.txt", "/index.html", "/atual", "/planos"):
        assert cliente.get(caminho).status_code == 404


def test_tabelas_com_rls_forcada(conn):
    for tabela in ("inst_dados", "inst_ramo", "inst_documento", "inst_publicacao", "inst_pagina"):
        (forcada,) = conn.execute("SELECT relforcerowsecurity FROM pg_class WHERE relname = %s", (tabela,)).fetchone()
        assert forcada, tabela


# ----------------------------------------------------------------------------- app
def _envio(**campos) -> dict:
    base = {"nome": "Contato de Teste", "email": "lead@exemplo.invalid", "telefone": "(69) 99999-0000",
            "aceite": "1"}
    base.update(campos)
    return base


def test_formulario_so_aparece_com_aceite_e_grava_na_entrada(make_env, tmp_path):
    with make_env("A") as env:
        _preparar_site(env)
        S.publicar(env, diretorio=tmp_path, url_base="https://exemplo.invalid")
    contato = (tmp_path / "1" / "contato.html").read_text(encoding="utf-8")
    assert 'action="/contato/envio"' in contato and "Política de privacidade, versão 1" in contato
    assert "versao_texto" in (tmp_path / "1" / "aceite.json").read_text(encoding="utf-8")


def test_envio_do_site_cai_na_entrada_com_as_regras(tmp_path, monkeypatch):
    monkeypatch.setattr(SITE, "RAIZ", tmp_path)
    monkeypatch.setattr(SITE, "ENTRADA", tmp_path / "entrada")
    monkeypatch.setattr(SITE, "_ENVIOS", {})
    (tmp_path / "1").mkdir()
    (tmp_path / "1" / "aceite.json").write_text('{"versao_texto": "Política v1"}', encoding="utf-8")
    (tmp_path / "atual").write_text("1", encoding="utf-8")
    cliente = TestClient(SITE.app)
    entrada = tmp_path / "entrada"

    assert cliente.post("/contato/envio", data=_envio(website="sou robô")).status_code == 200
    assert not entrada.exists()                                   # campo-armadilha: nada gravado
    assert cliente.post("/contato/envio", data=_envio(aceite="")).status_code == 422
    assert cliente.post("/contato/envio", data=_envio(email="sem-arroba")).status_code == 422
    assert cliente.post("/contato/envio", data=_envio(telefone="123")).status_code == 422
    assert not entrada.exists()

    assert cliente.post("/contato/envio", data=_envio(mensagem="Quero conhecer")).status_code == 200
    (arquivo,) = list(entrada.glob("*.json"))
    envio = json.loads(arquivo.read_text(encoding="utf-8"))
    assert envio["versao_texto"] == "Política v1" and envio["mensagem"] == "Quero conhecer"

    for _ in range(4):
        cliente.post("/contato/envio", data=_envio())
    assert cliente.post("/contato/envio", data=_envio()).status_code == 429   # sexto envio no mesmo IP


def test_entrada_vira_lead_com_aceite_e_erro_fica_separado(make_env, tmp_path):
    from mooduo.addons.mooduo_crm import servico as CRM

    with make_env("A") as env:
        _preparar_site(env)
        pasta = tmp_path / "entrada"
        pasta.mkdir()
        (pasta / "bom.json").write_text(json.dumps({
            "nome": "Lead de Teste", "email": "lead@exemplo.invalid", "telefone": "(69) 99999-0000",
            "versao_texto": "Política v1", "ip": "127.0.0.1"}), encoding="utf-8")
        (pasta / "ruim.json").write_text(json.dumps({"nome": "", "email": "x", "telefone": ""}), encoding="utf-8")
        resultado = S.importar_entrada(env, pasta)
        assert resultado == {"importados": 1, "falhas": 1}
        assert (pasta / "processados" / "bom.json").exists() and (pasta / "erros" / "ruim.json").exists()
        lead = env["crm.lead"].search(Filter.eq("email", "lead@exemplo.invalid"), limit=1)
        assert lead and lead.origem == "site"
        assert env["crm.lead_consentimento"].search(Filter.eq("lead_id", lead.id), limit=1)
        assert CRM.FINALIDADE_CONTATO


def test_app_desligado_nao_responde(conn):
    import mooduo.web.app as A
    from mooduo.seed import ADMIN_PASSWORD

    with _institucional_ligado(conn, False), TestClient(A.app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        assert c.get("/institucional/dados").status_code == 404


def _app_com_env(monkeypatch, env):
    from mooduo.web import institucional_web as W
    from mooduo.web import records as R

    monkeypatch.setattr(W, "env_of", lambda ctx: contextlib.nullcontext(env))
    monkeypatch.setattr(R, "env_of", lambda ctx: contextlib.nullcontext(env))


def test_telas_do_app_site_e_publicar(conn, make_env, monkeypatch, tmp_path):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as A
    from mooduo.web import institucional_web as W

    with _institucional_ligado(conn, True), make_env("A") as env:
        _preparar_site(env)
        _app_com_env(monkeypatch, env)
        monkeypatch.setattr(W, "_pasta_do_site", lambda: tmp_path)
        monkeypatch.setenv("MOODUO_SITE_URL_PUBLICA", "https://exemplo.invalid")
        with TestClient(A.app) as c:
            assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            for tela in ("/institucional/dados", "/institucional/modelos", "/institucional/paginas",
                         "/institucional/tema", "/institucional/imagens", "/institucional/ramos", "/institucional/documentos",
                         "/institucional/publicacoes"):
                assert c.get(tela).status_code == 200, tela
            home = _pagina(env, "/")
            assert c.get(f"/institucional/paginas/{home.id}/editor").status_code == 200
            previa = c.get(f"/institucional/paginas/{home.id}/previa")
            assert previa.status_code == 200 and "Salão de beleza" in previa.text
            assert "default-src 'self'" in previa.headers["content-security-policy"]
            assert c.get("/institucional/previa/tema.css").status_code == 200

            r = c.get("/institucional/publicacoes/novo", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == "/institucional/publicacoes"

            r = c.post("/institucional/publicar", follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"] == "/institucional/dados"
            assert (tmp_path / "atual").read_text(encoding="utf-8") == "1"

            rascunho = env["inst.documento"].create({"tipo": "termos", "numero": 2, "texto": TERMOS,
                                                     "vigente_de": clock.now().date()})
            r = c.post(f"/institucional/documentos/{rascunho.id}/publicar", follow_redirects=False)
            assert r.status_code == 303
            assert env["inst.documento"].browse([rascunho.id]).publicado_em is not None


def test_editor_adiciona_move_remove_e_recusa_link_ruim(conn, make_env, monkeypatch):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as A

    with _institucional_ligado(conn, True), make_env("A") as env:
        _preparar_site(env)
        _app_com_env(monkeypatch, env)
        home = _pagina(env, "/")
        with TestClient(A.app) as c:
            assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            url = f"/institucional/paginas/{home.id}/editor"

            def blocos():
                return [{"id": str(b["id"]), "tipo": b["tipo"], "props": b["props"]}
                        for b in _pagina(env, "/").blocos]

            n = len(blocos())
            c.post(url, data=_form(blocos(), "novo", novo_tipo="texto"), follow_redirects=False)
            assert len(blocos()) == n + 1 and blocos()[-1]["tipo"] == "texto"
            ultimo = blocos()[-1]["id"]
            c.post(url, data=_form(blocos(), f"subir:{ultimo}"), follow_redirects=False)
            assert blocos()[-2]["id"] == ultimo
            c.post(url, data=_form(blocos(), f"remover:{ultimo}"), follow_redirects=False)
            assert len(blocos()) == n and all(b["id"] != ultimo for b in blocos())

            ruim = blocos()
            destaque = next(b for b in ruim if b["tipo"] == "hero")
            destaque["props"]["link"] = "javascript:alert(1)"
            tela = c.post(url, data=_form(ruim, "salvar"), follow_redirects=False)
            assert tela.status_code == 200 and "use /caminho" in tela.text
            assert all(b["props"].get("link") != "javascript:alert(1)" for b in _pagina(env, "/").blocos)


def test_publicar_sem_url_publica_avisa(conn, make_env, monkeypatch, tmp_path):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as A
    from mooduo.web import institucional_web as W

    with _institucional_ligado(conn, True), make_env("A") as env:
        _preparar_site(env)
        monkeypatch.setattr(W, "env_of", lambda ctx: contextlib.nullcontext(env))
        monkeypatch.setattr(W, "_pasta_do_site", lambda: tmp_path)
        monkeypatch.delenv("MOODUO_SITE_URL_PUBLICA", raising=False)
        with TestClient(A.app) as c:
            assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            r = c.post("/institucional/publicar", follow_redirects=False)
            assert r.status_code == 303
            assert not (tmp_path / "atual").exists()


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP = b"RIFF\x40\x00\x00\x00WEBPVP8 " + b"\x00" * 40


def test_imagem_aceita_so_png_jpeg_webp_ate_2_mb(make_env):
    with make_env("A") as env:
        assert S.enviar_imagem(env, "Tela do DRE", PNG)
        assert S.enviar_imagem(env, "", JPEG) and S.enviar_imagem(env, "Foto", WEBP)
        with pytest.raises(InstErro, match="PNG, JPEG ou WebP"):
            S.enviar_imagem(env, "Texto", b"isso nao e imagem")
        with pytest.raises(InstErro, match="2 MB"):
            S.enviar_imagem(env, "Grande", PNG + b"\x00" * BS.IMAGEM_MAX_BYTES)
        nomes = [i["nome"] for i in S.listar_imagens(env)]
        assert "Tela do DRE" in nomes and "imagem" in nomes


def test_bloco_com_imagem_publica_o_arquivo_e_mostra_no_site(make_env, tmp_path, monkeypatch):
    monkeypatch.setattr(SITE, "RAIZ", tmp_path)
    with make_env("A") as env:
        _preparar_site(env)
        iid = S.enviar_imagem(env, "Tela do DRE", PNG)
        pagina = _pagina(env, "/")
        blocos = [{"id": b["id"], "tipo": b["tipo"], "props": b["props"]} for b in pagina.blocos]
        blocos.insert(1, {"tipo": "imagem", "props": {"imagem": iid, "legenda": "Financeiro · DRE"}})
        S.salvar_blocos(env, pagina, blocos)
        S.publicar(env, diretorio=tmp_path, url_base="https://exemplo.invalid")

    pasta = tmp_path / "1"
    assert (pasta / "img" / f"{iid}.png").read_bytes() == PNG
    assert f"/img/{iid}.png" in (pasta / "index.html").read_text(encoding="utf-8")
    cliente = TestClient(SITE.app)
    imagem = cliente.get(f"/img/{iid}.png")
    assert imagem.status_code == 200 and imagem.headers["content-type"] == "image/png"
    assert imagem.content == PNG
    assert cliente.get("/img/nao-existe.png").status_code == 404
    assert cliente.get("/img/../../atual").status_code == 404


def test_imagem_de_outra_empresa_ou_inexistente_e_recusada(make_env):
    with make_env("A") as env:
        _preparar_site(env)
        pagina = _pagina(env, "/")
        blocos = [{"id": b["id"], "tipo": b["tipo"], "props": b["props"]} for b in pagina.blocos]
        blocos.append({"tipo": "imagem", "props": {"imagem": "00000000-0000-7000-8000-000000000000", "legenda": ""}})
        with pytest.raises(InstErro, match="não existe mais"):
            S.salvar_blocos(env, pagina, blocos)
        with pytest.raises(InstErro, match="imagem inválida"):
            BS.validar_props("imagem", {"imagem": "nao-e-uuid"})


def test_telas_diferenciais_e_imagem_sem_arquivo_nao_aparecem_vazias(make_env, tmp_path, monkeypatch):
    monkeypatch.setattr(SITE, "RAIZ", tmp_path)
    with make_env("A") as env:
        _preparar_site(env)
        S.publicar(env, diretorio=tmp_path, url_base="https://exemplo.invalid")
    home = (tmp_path / "1" / "index.html").read_text(encoding="utf-8")
    # A versão aprovada não usa mais título genérico nesta faixa; os três
    # diferenciais concretos devem continuar presentes no HTML publicado.
    assert home.count('class="destaque-numero"') == 3
    for titulo in ("Apps por ramo", "Fiscal brasileiro", "Do caixa ao contábil"):
        assert f'<div class="destaque-numero"><strong>{titulo}</strong>' in home
    assert "Telas próprias para cada segmento." in home
    assert "Telas do dia a dia" not in home            # galeria sem imagem não aparece
    assert "<figure" not in home                       # imagem sem escolha não aparece
    solucoes = (tmp_path / "1" / "solucoes.html").read_text(encoding="utf-8")
    assert "Um sistema só" in solucoes and "/contato" in solucoes
    assert "--cor-primaria:#0B6B57" in (tmp_path / "1" / "tema.css").read_text(encoding="utf-8").replace(" ", "")


def test_modelo_completo_tem_solucoes_no_menu(make_env):
    with make_env("A") as env:
        _preparar_site(env)
        caminhos = {p["caminho"] for p in S.carregar(env).paginas}
    assert {"/", "/solucoes", "/planos", "/contato", "/privacidade", "/termos"} <= caminhos


def test_tela_de_imagens_envia_e_mostra_a_imagem(conn, make_env, monkeypatch):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as A

    with _institucional_ligado(conn, True), make_env("A") as env:
        _preparar_site(env)
        _app_com_env(monkeypatch, env)
        with TestClient(A.app) as c:
            assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            enviado = c.post("/institucional/imagens", data={"nome": "Tela do DRE"},
                             files={"arquivo": ("dre.png", PNG, "image/png")}, follow_redirects=False)
            assert enviado.status_code == 303
            (imagem,) = [i for i in S.listar_imagens(env) if i["nome"] == "Tela do DRE"]
            arquivo = c.get(f"/institucional/imagens/{imagem['id']}/arquivo")
            assert arquivo.status_code == 200 and arquivo.content == PNG
            assert arquivo.headers["content-type"] == "image/png"
            recusado = c.post("/institucional/imagens", data={"nome": "Texto"},
                              files={"arquivo": ("x.txt", b"nao e imagem", "text/plain")})
            assert recusado.status_code == 200 and "PNG, JPEG ou WebP" in recusado.text
            assert c.get("/institucional/imagens/00000000-0000-7000-8000-000000000000/arquivo").status_code == 404


def test_publicacao_inclui_as_fontes_e_o_site_so_serve_os_nomes_da_lista(make_env, tmp_path, monkeypatch):
    monkeypatch.setattr(SITE, "RAIZ", tmp_path)
    with make_env("A") as env:
        _preparar_site(env)
        S.publicar(env, diretorio=tmp_path, url_base="https://exemplo.invalid")
    pasta = tmp_path / "1"
    for nome in ("Sora-Variable.ttf", "IBMPlexSans-Regular.woff2", "IBMPlexSans-Medium.woff2",
                 "IBMPlexSans-SemiBold.woff2"):
        assert (pasta / "fontes" / nome).read_bytes()[:4] in (b"\x00\x01\x00\x00", b"wOF2")

    cliente = TestClient(SITE.app)
    fonte = cliente.get("/fontes/IBMPlexSans-Regular.woff2")
    assert fonte.status_code == 200 and fonte.headers["content-type"] == "font/woff2"
    assert cliente.get("/fontes/../../atual").status_code == 404
    assert cliente.get("/fontes/outro.ttf").status_code == 404


def test_mapa_de_fontes_da_tela_e_do_site_sao_iguais():
    # blocos_site.FONTES (tela de Tema) e paginas.FONTES_CSS (site e prévia) precisam descrever as mesmas fontes.
    from mooduo.site_publico import paginas as PG

    assert BS.FONTES == PG.FONTES_CSS
