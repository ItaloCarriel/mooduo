"""Fase 1 do site: base central (institucional) e o app público.

O preço na página é o marcador. Nenhum e-mail sai. A área do cliente e o console não entram aqui.
"""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from mooduo import clock
from mooduo.addons.mooduo_core import segmentos as SEG
from mooduo.addons.mooduo_institucional import servico as SV
from mooduo.addons.mooduo_institucional.models import SiteErro
from mooduo.addons.mooduo_planos import servico as PS
from mooduo.seed import ADMIN_PASSWORD

RAIZ = Path(__file__).resolve().parents[1]
PROTEGIDOS = {
    "mooduo/web/app.py",
    "mooduo/web/templates/base.html",
    "mooduo/web/templates/_ui.html",
    "mooduo/web/templates/_arch.html",
    "mooduo/web/static/tokens.css",
    "mooduo/web/static/apple.css",
    "mooduo/web/static/mooduo.css",
    "mooduo/web/static/mooduo.js",
}


def test_nenhum_arquivo_protegido_no_diff():
    import subprocess

    saida = subprocess.check_output(["git", "diff", "--name-only", "origin/main"], cwd=RAIZ, text=True)
    mexidos = {linha.strip() for linha in saida.splitlines() if linha.strip()}
    assert not mexidos & PROTEGIDOS


def test_manifesto_sob_demanda_e_no_perfil():
    from mooduo.config import settings
    from mooduo.modules.manifest import load_manifests

    manifests = load_manifests(settings.addons_path)
    m = manifests["mooduo_institucional"]
    assert m.on_demand and not m.auto_install
    assert set(m.depends) >= {"mooduo_core", "mooduo_settings", "mooduo_crm", "mooduo_planos"}
    assert "mooduo_institucional" in SEG.fecho_do_perfil("mooduo_interno", manifests)
    assert SEG.OPCIONAIS["mooduo_institucional"]["so_a_mao"]
    assert not SEG.validar_mapa(manifests)


def _base(env, *, marcador=False):
    dados = env["inst.dados"].create({
        "whatsapp": "(92) 99999-0000",
        "email_publico": "contato@exemplo.invalid",
        "encarregado_nome": "Ana Teste",
        "encarregado_email": "dpo@exemplo.invalid",
        "teste_ativo": True,
        "teste_dias": 3,
        "mostrar_entrar": True,
    })
    texto = "Texto da política, sem marcador."
    if marcador:
        texto = "Ainda tem [A DEFINIR] no meio."
    doc = env["inst.documento"].create({
        "tipo": "privacidade", "vigente_de": clock.hoje(env), "texto": texto,
    })
    if not marcador:
        SV.publicar_documento(env, doc)
    return dados


def test_publicar_bloqueia_marcador_e_falta_de_encarregado(make_env, tmp_path):
    with make_env("A") as env:
        with pytest.raises(SiteErro, match="encarregado"):
            SV.publicar(env, pasta=tmp_path)
        _base(env, marcador=True)
        with pytest.raises(SiteErro, match="marcador"):
            SV.publicar(env, pasta=tmp_path)
        assert not (tmp_path / "atual" / "index.html").exists()


def test_documento_publicado_nao_muda(make_env):
    with make_env("A") as env:
        doc = env["inst.documento"].create({
            "tipo": "termos", "vigente_de": clock.hoje(env), "texto": "Termos da versão 1.",
        })
        SV.publicar_documento(env, doc)
        with pytest.raises(SiteErro, match="já está publicado"):
            SV.publicar_documento(env, env["inst.documento"].browse([doc.id]))
        with pytest.raises(psycopg.errors.CheckViolation), env.conn.transaction():
            env.conn.execute("UPDATE inst_documento SET texto = 'outro' WHERE id = %s", (doc.id,))


def test_publicar_grava_snapshot_com_preco_a_definir(make_env, tmp_path):
    with make_env("A") as env:
        _base(env)
        plano = env["pln.plano"].create({"codigo": "completo", "nome": "Completo"})
        versao = PS.nova_versao(env, plano)
        versao.write({"valido_de": clock.hoje(env), "visivel_site": True, "destaque": True,
                      "selo": "Mais escolhido", "botao_rotulo": "Falar sobre este plano"})
        env["pln.preco"].create({"versao_id": versao.id, "periodicidade": "mensal", "valor_centavos": 9900})
        env["pln.item"].create({"versao_id": versao.id, "tipo": "modulo", "modulo": "mooduo_financeiro",
                                "rotulo": "Financeiro", "incluido": True})
        PS.publicar(env, versao)
        pub = SV.publicar(env, pasta=tmp_path)
        html = (tmp_path / "atual" / "index.html").read_text(encoding="utf-8")
        assert "Gestão completa, do caixa ao contábil." in html
        assert "[preço a definir]" in html
        assert "R$ 99,00" not in html
        assert "Mais escolhido" in html
        assert (tmp_path / "atual" / "sitemap.xml").is_file()
        assert "Disallow: /teste/confira-seu-email" in (tmp_path / "atual" / "robots.txt").read_text(encoding="utf-8")
        SV.reverter(env, pub, pasta=tmp_path)
        assert (tmp_path / str(pub.numero) / "index.html").is_file()


def test_contato_grava_lead_com_consentimento(make_env):
    with make_env("A") as env:
        _base(env)
        lead = SV.contato_do_site(env, {"nome": "Pessoa Teste", "email": "pessoa@exemplo.invalid",
                                        "telefone": "(92) 98888-0000", "mensagem": "Quero conhecer."},
                                  ip="203.0.113.9", navegador="Teste")
        assert lead.origem == "site"
        assert env.conn.execute("SELECT versao_texto FROM crm_lead_consentimento WHERE lead_id = %s",
                                (lead.id,)).fetchone()[0].startswith("privacidade-")


def test_site_publico_home_contato_e_entrar(tmp_path, monkeypatch):
    from mooduo.site_publico import paginas as P
    from mooduo.site_publico.app import criar_app

    dados = {"sem_dados": False, "ano": 2026, "teste_ativo": True, "teste_dias": 3,
             "empresa": {"razao_social": "Mooduo Teste Ltda", "cnpj": "00000000000191", "cnpj_fmt": "00.000.000/0001-91",
                         "municipio": "Manaus", "uf": "AM", "slogan": "Gestão para empresas brasileiras."},
             "dados": {"whatsapp": "(92) 99999-0000", "whatsapp_digitos": "5592999990000",
                       "email": "contato@exemplo.invalid", "encarregado_nome": "Ana Teste",
                       "encarregado_email": "dpo@exemplo.invalid", "mostrar_entrar": True,
                       "teste_ativo": True, "teste_dias": 3, "mostrar_endereco": False,
                       "instagram": "", "linkedin": "", "youtube": "", "demo_url": "https://demo.mooduo.com.br"},
             "planos": [{"codigo": "completo", "nome": "Completo", "destaque": True, "selo": "Mais escolhido",
                         "botao": "Falar sobre este plano", "itens": ["Financeiro", "Fiscal"]}],
             "documentos": {"privacidade": {"numero": 1, "texto": "## Quem é\n\nA Mooduo.", "vigente_de": "14/12/2026"},
                            "termos": {"numero": 1, "texto": "Termos.", "vigente_de": "14/12/2026"}},
             "links": [], "ramos": [{"codigo": "varejo", "rotulo": "Varejo"}]}
    arquivos = P.renderizar(dados)
    atual = tmp_path / "atual"
    atual.mkdir()
    for nome, texto in arquivos.items():
        (atual / nome).write_text(texto, encoding="utf-8")
    monkeypatch.setenv("MOODUO_SITE_DIR", str(tmp_path))
    monkeypatch.setenv("MOODUO_SITE_TEMPO_MINIMO", "0")
    css = (atual / "site.css").read_text(encoding="utf-8")
    assert "overflow-x: clip" in css and "#0B6B57" in css and "#7A3E9D" not in css and "box-shadow" not in css
    with TestClient(criar_app()) as c:
        home = c.get("/")
        assert home.status_code == 200
        assert "Gestão completa, do caixa ao contábil." in home.text
        assert "Content-Security-Policy" in home.headers
        assert c.get("/planos").status_code == 200
        assert "[preço a definir]" in c.get("/planos").text
        pagina = c.get("/contato")
        assert pagina.status_code == 200
        token = c.cookies.get("mo_csrf")
        ruim = c.post("/contato", data={"csrf": token, "ts": "1", "nome": "A", "email": "x", "whatsapp": "1"})
        assert "2 a 120" in ruim.text
        ok = c.post("/contato", data={"csrf": token, "ts": "1", "nome": "Pessoa Teste",
                                      "email": "pessoa@exemplo.invalid", "whatsapp": "92988880000",
                                      "aceite": "1", "website": "http://spam.invalid"})
        assert ok.status_code == 200 and "Recebemos sua mensagem" in ok.text
        entrar = c.post("/entrar", data={"csrf": token, "ident": "pessoa@exemplo.invalid"}, follow_redirects=False)
        assert entrar.status_code == 200 and "Se pessoa@exemplo.invalid tiver acesso" in entrar.text
        vai = c.post("/entrar", data={"csrf": token, "ident": "teste-restaurante"}, follow_redirects=False)
        assert vai.status_code == 303 and vai.headers["location"] == "https://teste-restaurante.mooduo.com.br/login"
        assert c.get("/nao-existe").status_code == 404
        assert "Página não encontrada." in c.get("/nao-existe").text
        assert c.get("/teste").status_code == 200
    vazio = P.home({"sem_dados": True, "dados": {}, "empresa": {}, "planos": []})
    assert "Gestão completa" in vazio and "[preço a definir]" not in vazio and "ramos com telas próprias" not in vazio


def test_app_desligado_responde_404(conn):
    import mooduo.web.app as A

    with conn.transaction():
        for (cid,) in conn.execute("SELECT id FROM core_company").fetchall():
            conn.execute("""INSERT INTO core_company_module (company_id, module, ativo, origem)
                            VALUES (%s,'mooduo_institucional',false,'manual')
                            ON CONFLICT (company_id, module) DO UPDATE SET ativo = false""", (cid,))
    SEG.limpar_cache()
    try:
        with TestClient(A.app) as c:
            assert c.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD}).status_code == 200
            assert c.get("/institucional/dados").status_code == 404
    finally:
        with conn.transaction():
            conn.execute("DELETE FROM core_company_module WHERE module = 'mooduo_institucional'")
        SEG.limpar_cache()
