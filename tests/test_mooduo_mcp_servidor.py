"""Servidor MCP: lista das ferramentas geradas, histórico lateral e eventos de geração."""
import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_mcp import catalogo as K, conexoes as C
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W, mcp_web as M
from tests.test_mooduo_mcp_catalogo import _formulario, garantir_modulo_mcp
from tests.test_mooduo_mcp_registro import _como_admin

MODULO = "mooduo_catalogo"
SERVIDOR = "/integracoes/mcp/servidor"
GERAR = SERVIDOR + "/gerar-ferramentas"


def _limpar(a):
    a.conn.execute("DELETE FROM mcp_modulo_ferramentas WHERE company_id=%s", (a.company_id,))
    a.conn.execute("DELETE FROM mcp_servidor_evento WHERE company_id=%s", (a.company_id,))
    a.conn.execute("DELETE FROM mcp_ferramenta WHERE company_id=%s AND modelo=ANY(%s)",
                   (a.company_id, ["catalogo.marca", "catalogo.linha", "catalogo.categoria"]))


def test_gerar_registra_eventos_na_ordem_e_isola_empresas(make_env, monkeypatch):
    garantir_modulo_mcp()
    monkeypatch.setattr(segmentos, "_cache", {})
    monkeypatch.setattr(segmentos, "_perfil_cache", [])
    with make_env("B") as b:
        de_b = b.conn.execute("SELECT count(*) FROM mcp_servidor_evento").fetchone()[0]
    try:
        with make_env("A", rollback=False) as base:
            a = _como_admin(base)
            cid = a.company_id
            _limpar(a)
            nome = a.conn.execute("SELECT nome FROM core_user WHERE id=%s", (a.user_id,)).fetchone()[0]
            K.gerar(a, MODULO, "leitura")
            K.gerar(a, MODULO, "leitura")
            K.gerar(a, MODULO, "todas")
            eventos = K.historico(a)
            assert [(e[0], e[1], e[2], e[3], e[4]) for e in eventos] == [
                (MODULO, "alterou", "leitura", "todas", nome),
                (MODULO, "regerou", "leitura", "leitura", nome),
                (MODULO, "gerou", None, "leitura", nome),
            ]
            assert [(g[0], g[1], g[2]) for g in K.geradas(a)] == [(MODULO, "todas", nome)]
        with make_env("B") as b:
            assert b.conn.execute("SELECT count(*) FROM mcp_servidor_evento").fetchone()[0] == de_b
            assert b.conn.execute("SELECT count(*) FROM mcp_modulo_ferramentas WHERE company_id=%s AND modulo=%s",
                                  (cid, MODULO)).fetchone()[0] == 0   # a linha de A não aparece para B
    finally:
        with make_env("A", rollback=False) as base:
            _limpar(base)


def test_migracao_0013_leva_o_que_ja_estava_gerado_para_o_historico(make_env):
    garantir_modulo_mcp()
    sql = (Path(M.__file__).parents[1] / "addons" / "mooduo_mcp" / "migrations"
           / "0013_historico_servidor.sql").read_text(encoding="utf-8")
    preenchimento = sql[sql.index("INSERT INTO mcp_servidor_evento"):]
    with make_env("A") as base:
        a = _como_admin(base)
        _limpar(a)
        a.conn.execute("""INSERT INTO mcp_modulo_ferramentas(company_id,modulo,modo,alterado_por,alterado_em)
            VALUES (%s,%s,'todas',%s,'2026-01-02 03:04:05+00')""", (a.company_id, MODULO, a.user_id))
        a.conn.execute(preenchimento)
        linhas = a.conn.execute("""SELECT modulo, acao, modo_anterior, modo, usuario_id, criado_em
            FROM mcp_servidor_evento WHERE company_id=%s""", (a.company_id,)).fetchall()
        assert len(linhas) == 1
        modulo, acao, anterior, modo, usuario, quando = linhas[0]
        assert (modulo, acao, anterior, modo, usuario) == (MODULO, "gerou", None, "todas", a.user_id)
        assert quando.astimezone(timezone.utc) == datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def test_lista_nao_perde_modulo_gerado_quando_o_inventario_nao_o_traz(make_env, monkeypatch):
    garantir_modulo_mcp()
    monkeypatch.setattr(M, "_opcoes_modulos", lambda env, geraveis: [])
    with make_env("A") as base:
        a = _como_admin(base)
        _limpar(a)
        K.gerar(a, MODULO, "todas")
        geradas = M._servidor_dados(a)["geradas"]
        assert [(g["codigo"], g["modo"], g["rotulo"]) for g in geradas] == [(MODULO, "todas", "Todas")]
        assert geradas[0]["nome"]   # sem o inventário, cai no nome do registro ou no código: nunca vazio
        assert geradas[0]["editavel"] is False   # e a linha não abre o diálogo para um módulo que o seletor não oferece


def test_servidor_mostra_a_lista_das_ferramentas_geradas_e_o_historico_lateral(make_env, monkeypatch):
    garantir_modulo_mcp()
    monkeypatch.setattr(M, "_JANELAS", {})
    monkeypatch.setattr(segmentos, "_cache", {})
    monkeypatch.setattr(segmentos, "_perfil_cache", [])
    with make_env("A", rollback=False) as a:
        cid = a.company_id
        antes = a.conn.execute("SELECT ativo FROM core_company_module WHERE company_id=%s AND module=%s",
                               (cid, C.MODULO)).fetchone()
        a.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
            ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (cid, C.MODULO))
        _limpar(a)
        registradas = a.conn.execute("SELECT count(*) FROM mcp_ferramenta WHERE company_id=%s", (cid,)).fetchone()[0]
        conhecimento = a.conn.execute("SELECT count(*) FROM mcp_conhecimento WHERE company_id=%s AND arquivado_em IS NULL",
                                      (cid,)).fetchone()[0]
    segmentos.limpar_cache()
    try:
        with TestClient(W.app):
            painel = TestClient(W.app)
            painel.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            painel.post("/empresa", data={"company_id": str(cid)})
            vazia = painel.get(SERVIDOR)
            assert vazia.status_code == 200
            assert "Nenhuma ferramenta gerada" in vazia.text and 'data-mcp-modulo="' not in vazia.text
            assert "O histórico do servidor aparece aqui" in vazia.text
            dados = {"modulo": MODULO, "modo": "leitura", "mcp_csrf": _formulario(vazia.text)}
            assert painel.post(GERAR, data=dados, follow_redirects=False).status_code == 303
            assert painel.post(GERAR, data={**dados, "modo": "todas"}, follow_redirects=False).status_code == 303
            html = painel.get(SERVIDOR + "?gerado=1").text
            # lista: uma linha por módulo gerado, com o modo atual, e a linha inteira abre "Gerar ferramenta"
            linha = re.search(r'<tr data-mcp-modulo="mooduo_catalogo" data-mcp-modo="todas"[^>]*>(.*?)</tr>', html, re.S)
            assert linha and "Produtos (Catálogo)" in linha[1] and "Todas" in linha[1]
            assert html.count('data-mcp-modulo="') == 1 and 'class="o-list"' in html
            # formulário em largura total com o histórico ao lado, do mais novo para o mais antigo
            assert "o-form-wide" in html and 'class="o-chatter"' in html
            assert html.index("Produtos (Catálogo): operações alteradas") < html.index("Produtos (Catálogo): ferramentas geradas")
            assert '<span class="o-track-old">Somente leitura</span> → <span class="o-track-new">Todas</span>' in html
            # botões inteligentes com as contagens da empresa
            botoes = re.findall(r'<a class="o-smart"[^>]*href="([^"]+)".*?<b class="num">(\d+)</b>', html, re.S)
            assert botoes == [("/integracoes/mcp/ferramentas", str(registradas + 12)),
                              ("/integracoes/mcp/conhecimento", str(conhecimento))]
    finally:
        with make_env("A", rollback=False) as a:
            _limpar(a)
            if antes is None:
                a.conn.execute("DELETE FROM core_company_module WHERE company_id=%s AND module=%s", (cid, C.MODULO))
            else:
                a.conn.execute("UPDATE core_company_module SET ativo=%s WHERE company_id=%s AND module=%s",
                               (antes[0], cid, C.MODULO))
        segmentos.limpar_cache()
