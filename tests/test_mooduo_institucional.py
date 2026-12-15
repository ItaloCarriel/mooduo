"""Site da Mooduo (mooduo_institucional): dados públicos, documentos publicados que não mudam, publicação que bloqueia o
que falta, snapshot servido pelo site público (sem login e sem banco) e isolamento por empresa.

Dados sintéticos: e-mails em .invalid e textos de exemplo.
"""

from __future__ import annotations

import contextlib
import pathlib

import psycopg
import pytest
from fastapi.testclient import TestClient

from mooduo import clock
from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.addons.mooduo_institucional import servico as S
from mooduo.addons.mooduo_institucional.models import InstErro
from mooduo.orm import Filter
from mooduo.site_publico import app as SITE

PRIVACIDADE = "## Quem somos\nA Mooduo cuida dos dados de quem fala com ela.\n\nDados coletados: nome e WhatsApp."
TERMOS = "## Uso\nO site apresenta a Mooduo. Este texto é de exemplo."


def _preparar_site(env, *, publicar_docs: bool = True):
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


def test_manifesto_sob_demanda_so_a_mao_e_no_perfil_da_base_central():
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    manifests = load_manifests(settings.addons_path)
    m = manifests["mooduo_institucional"]
    assert m.on_demand and not m.auto_install
    assert set(m.depends) == {"mooduo_core", "mooduo_settings", "mooduo_planos"}
    assert "mooduo_institucional" in SEG.fecho_do_perfil("mooduo_interno", manifests)
    assert SEG.OPCIONAIS["mooduo_institucional"]["so_a_mao"]
    assert not SEG.validar_mapa(manifests) and not SEG.validar_perfis(manifests)


def test_sem_dados_a_publicacao_lista_o_que_falta(make_env):
    with make_env("A") as env:
        erros = S.pendencias_para_publicar(env)
        texto = " ".join(erros)
        assert "Dados públicos" in texto
        assert "Política de privacidade publicada e vigente" in texto
        assert "Termos de uso publicada e vigente" in texto
        with pytest.raises(InstErro, match="Não publicado"):
            S.publicar(env, diretorio=pathlib.Path("."), url_base="https://exemplo.invalid")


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


def test_marcador_no_texto_bloqueia_a_publicacao(make_env):
    with make_env("A") as env:
        _preparar_site(env)
        env["inst.ramo"].create({"ramo": "varejo.oficina", "rotulo": "Oficina [A DEFINIR]", "visivel": True})
        assert any("marcador" in e for e in S.pendencias_para_publicar(env))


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
        env["inst.ramo"].create({"ramo": "varejo.oficina", "rotulo": "<script>alert(1)</script>",
                                 "visivel": True})
        S.publicar(env, diretorio=tmp_path, url_base="https://exemplo.invalid")
    pagina = (tmp_path / "1" / "home.html").read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in pagina
    assert "&lt;script&gt;" in pagina


def test_caminho_da_url_nao_vira_arquivo(tmp_path, monkeypatch):
    monkeypatch.setattr(SITE, "RAIZ", tmp_path)
    (tmp_path / "1").mkdir()
    (tmp_path / "1" / "home.html").write_text("ok", encoding="utf-8")
    (tmp_path / "atual").write_text("1", encoding="utf-8")
    (tmp_path / "segredo.txt").write_text("nao", encoding="utf-8")
    cliente = TestClient(SITE.app)
    for caminho in ("/../segredo.txt", "/%2e%2e/segredo.txt", "/home.html", "/atual"):
        assert cliente.get(caminho).status_code == 404
    assert cliente.get("/planos").status_code == 404      # a página não existe nesta publicação


def test_tabelas_com_rls_forcada(conn):
    for tabela in ("inst_dados", "inst_ramo", "inst_documento", "inst_publicacao"):
        (forcada,) = conn.execute("SELECT relforcerowsecurity FROM pg_class WHERE relname = %s", (tabela,)).fetchone()
        assert forcada, tabela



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


def test_app_desligado_nao_responde(conn):
    import mooduo.web.app as A
    from mooduo.seed import ADMIN_PASSWORD

    with _institucional_ligado(conn, False), TestClient(A.app) as c:
        assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
        assert c.get("/institucional/dados").status_code == 404


def test_telas_do_app_site_e_publicar(conn, make_env, monkeypatch, tmp_path):
    from mooduo.seed import ADMIN_PASSWORD
    from mooduo.web import app as A
    from mooduo.web import institucional_web as W
    from mooduo.web import records as R

    with _institucional_ligado(conn, True), make_env("A") as env:
        _preparar_site(env)
        monkeypatch.setattr(W, "env_of", lambda ctx: contextlib.nullcontext(env))
        monkeypatch.setattr(R, "env_of", lambda ctx: contextlib.nullcontext(env))
        monkeypatch.setattr(W, "_pasta_do_site", lambda: tmp_path)
        monkeypatch.setenv("MOODUO_SITE_URL_PUBLICA", "https://exemplo.invalid")
        with TestClient(A.app) as c:
            assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            assert c.get("/institucional/dados").status_code == 200
            assert c.get("/institucional/ramos").status_code == 200
            documentos = c.get("/institucional/documentos")
            assert documentos.status_code == 200 and "Documentos legais" in documentos.text
            assert c.get("/institucional/publicacoes").status_code == 200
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
