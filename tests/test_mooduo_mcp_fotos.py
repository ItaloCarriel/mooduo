"""Fotos de produto pelo MCP: envio com código, proposta e aprovação no ERP."""
import io
import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_mcp import catalogo as K, conexoes as C, fotos as F
from mooduo.orm.env import Environment
from mooduo.seed import ADMIN_PASSWORD
from mooduo.web import app as W, mcp_web as M
from tests.test_mooduo_mcp_catalogo import _rpc, garantir_modulo_mcp

PRODUTO = "core.produto"
BASE = "https://app.mooduo.com.br"


def _foto(formato="PNG", tamanho=(64, 48), cor=(200, 30, 30)):
    saida = io.BytesIO()
    Image.new("RGB", tamanho, cor).save(saida, formato)
    return saida.getvalue()


def _como_admin(base):
    uid = base.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]
    env = Environment(base.conn, user_id=uid, company_id=base.company_id, company_ids=[base.company_id],
                      node_id=base.node_id, node_tag=base.node_tag)
    env.apply_db_context()
    return env, uid


def _preparar(base):
    env, uid = _como_admin(base)
    base.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
        ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (env.company_id, C.MODULO))
    K.gerar(env, "mooduo_catalogo", "todas")
    token = C.emitir(env, "Fotos de teste", uid, 7, operacoes=["search", "read", "create", "write"])
    conexao = env.conn.execute("SELECT id FROM mcp_conexao WHERE segredo_digest=%s", (C._digest(token),)).fetchone()[0]
    return env, token, conexao


def test_normalizar_aceita_imagem_real_e_recusa_o_resto():
    jpg = F.normalizar(_foto("PNG", (3000, 2000)))
    with Image.open(io.BytesIO(jpg)) as im:
        assert im.format == "JPEG" and max(im.size) <= F.LADO
    for ruim in (b"", b"GIF89a" + b"0" * 50, b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"MZ" + b"\0" * 80,
                 _foto("BMP"), b"x" * (F.MAX_ENVIO + 1), None, "texto"):
        with pytest.raises(ValueError):
            F.normalizar(ruim)


def test_enviar_propor_e_aprovar_troca_a_foto_so_depois_da_aprovacao(make_env):
    garantir_modulo_mcp()
    with make_env("A") as base:
        env, token, conexao = _preparar(base)
        produto = env[PRODUTO].create({"sku": "foto-" + uuid4().hex[:8], "nome": "Com foto"})
        assert not produto.imagem
        codigo = F.enviar(env, "frente.png", _foto())
        assert F.CODIGO.fullmatch(codigo)
        # propostas só aceitam SKU/código válidos
        for ruim in ({}, {"sku": produto.sku}, {"sku": produto.sku, "codigo": "FT-000000"},
                     {"sku": produto.sku, "codigo": codigo, "extra": 1}, {"sku": "nao-existe", "codigo": codigo}):
            with pytest.raises(ValueError):
                F.propor(env, conexao, ruim)
        saida = F.propor(env, conexao, {"sku": produto.sku, "codigo": codigo})
        assert saida["estado"] == "pendente" and saida["previa"]["substitui_foto_atual"] is False
        assert not env[PRODUTO].browse([produto.id]).imagem  # nada gravado antes de aprovar
        with pytest.raises(ValueError):  # o código é de uso único
            F.propor(env, conexao, {"sku": produto.sku, "codigo": codigo})
        assert F.decidir(env, UUID_(saida["id"]), True) == "aprovada"
        assert bytes(env[PRODUTO].browse([produto.id]).imagem)[:3] == b"\xff\xd8\xff"
        with pytest.raises(ValueError):  # já decidida
            F.decidir(env, UUID_(saida["id"]), True)


def UUID_(valor):
    from uuid import UUID

    return UUID(valor)


def test_rejeitar_descarta_a_foto_e_nao_altera_o_produto(make_env):
    garantir_modulo_mcp()
    with make_env("A") as base:
        env, token, conexao = _preparar(base)
        produto = env[PRODUTO].create({"sku": "foto-" + uuid4().hex[:8], "nome": "Rejeitar"})
        saida = F.propor(env, conexao, {"sku": produto.sku, "codigo": F.enviar(env, "a.png", _foto())})
        assert F.decidir(env, UUID_(saida["id"]), False) == "rejeitada"
        assert not env[PRODUTO].browse([produto.id]).imagem
        assert F.imagem(env, UUID_(saida["id"])) == b"\x00"


def test_codigo_de_outro_usuario_ou_empresa_nao_serve_e_limite_de_envios(make_env):
    garantir_modulo_mcp()
    with make_env("A", allowed="AB") as base:
        env, token, conexao = _preparar(base)
        produto = env[PRODUTO].create({"sku": "foto-" + uuid4().hex[:8], "nome": "Dono"})
        codigo = F.enviar(env, "a.png", _foto())
        outro = base.conn.execute("""SELECT id FROM core_user WHERE id<>%s AND ativo LIMIT 1""", (env.user_id,)).fetchone()
        if outro:  # o código pertence a quem enviou: outro usuário não o usa
            base.conn.execute("UPDATE mcp_foto_envio SET user_id=%s WHERE company_id=%s AND codigo=%s",
                              (outro[0], env.company_id, codigo))
            with pytest.raises(ValueError):
                F.propor(env, conexao, {"sku": produto.sku, "codigo": codigo})
        for _ in range(F.ATIVOS_POR_USUARIO):
            try:
                F.enviar(env, "b.png", _foto())
            except ValueError:
                break
        with pytest.raises(ValueError):
            F.enviar(env, "c.png", _foto())


def test_ferramenta_de_foto_aparece_e_funciona_pelo_mcp_e_pela_tela(make_env, monkeypatch):
    garantir_modulo_mcp()
    monkeypatch.setattr(M, "_JANELAS", {})
    monkeypatch.setattr(segmentos, "_cache", {})
    monkeypatch.setattr(segmentos, "_perfil_cache", [])
    sku = "foto-web-" + uuid4().hex[:8]
    with make_env("A", rollback=False) as base:
        empresa = base.company_id
        anterior = base.conn.execute("SELECT ativo FROM core_company_module WHERE company_id=%s AND module=%s",
                                     (empresa, C.MODULO)).fetchone()
        env, token, conexao = _preparar(base)
        pid = env[PRODUTO].create({"sku": sku, "nome": "Pela tela"}).id
        somente = C.emitir(env, "Somente busca", env.user_id, 7)
    try:
        with TestClient(W.app, base_url=BASE, follow_redirects=False) as app, \
                TestClient(W.app, base_url=BASE, follow_redirects=False) as navegador:
            assert F.NOME not in [t["name"] for t in _rpc(app, somente, "tools/list")["result"]["tools"]]
            assert F.NOME in [t["name"] for t in _rpc(app, token, "tools/list")["result"]["tools"]]
            navegador.post("/login", data={"login": "admin", "senha": ADMIN_PASSWORD})
            navegador.post("/empresa", data={"company_id": str(empresa)})
            tela = navegador.get("/integracoes/mcp/fotos")
            assert tela.status_code == 200
            csrf = re.search(r'name="mcp_csrf" value="([^"]+)"', tela.text)[1]
            assert navegador.post("/integracoes/mcp/fotos", data={"mcp_csrf": "x"},
                                  files=[("arquivos", ("a.png", _foto(), "image/png"))]).status_code == 403
            ruim = navegador.post("/integracoes/mcp/fotos", data={"mcp_csrf": csrf},
                                  files=[("arquivos", ("a.png", b"nao e imagem", "image/png"))])
            assert ruim.status_code == 400 and "válida" in ruim.text
            ok = navegador.post("/integracoes/mcp/fotos", data={"mcp_csrf": csrf},
                                files=[("arquivos", ("frente.png", _foto(), "image/png"))])
            assert ok.status_code == 200
            codigo = re.search(r"<code>(FT-[A-Z2-9]{6})</code>", ok.text)[1]
            chamada = _rpc(app, somente, "tools/call", {"name": F.NOME, "arguments": {"sku": sku, "codigo": codigo}})
            assert "error" in chamada  # chave sem escrita não propõe foto
            chamada = _rpc(app, token, "tools/call", {"name": F.NOME, "arguments": {"sku": sku, "codigo": codigo}})
            assert "error" not in chamada, chamada
            revisar = re.search(r"propostas-foto/([0-9a-f-]{36})", chamada["result"]["content"][0]["text"])[1]
            pagina = navegador.get(f"/integracoes/mcp/propostas-foto/{revisar}")
            assert pagina.status_code == 200 and sku in pagina.text
            img = navegador.get(f"/integracoes/mcp/propostas-foto/{revisar}/imagem")
            assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
            assert img.headers["x-content-type-options"] == "nosniff" and img.content[:3] == b"\xff\xd8\xff"
            csrf2 = re.search(r'name="mcp_csrf" value="([^"]+)"', pagina.text)[1]
            decide = navegador.post(f"/integracoes/mcp/propostas-foto/{revisar}",
                                    data={"decisao": "aprovar", "mcp_csrf": csrf2})
            assert decide.status_code == 303
        with make_env("A", rollback=False) as env2:
            linha = env2.conn.execute("SELECT imagem IS NOT NULL FROM core_produto WHERE id=%s", (pid,)).fetchone()
            assert linha[0] is True
    finally:
        with make_env("A", rollback=False) as env2:
            c = env2.conn
            c.execute("DELETE FROM mcp_foto_proposta WHERE company_id=%s", (empresa,))
            c.execute("DELETE FROM mcp_foto_envio WHERE company_id=%s", (empresa,))
            c.execute("DELETE FROM mcp_conexao WHERE company_id=%s AND nome IN ('Fotos de teste','Somente busca')", (empresa,))
            c.execute("DELETE FROM core_produto WHERE id=%s", (pid,))
            c.execute("DELETE FROM mcp_modulo_ferramentas WHERE company_id=%s AND modulo=%s", (empresa, "mooduo_catalogo"))
            c.execute("DELETE FROM mcp_servidor_evento WHERE company_id=%s AND modulo=%s", (empresa, "mooduo_catalogo"))
            if anterior is None:
                c.execute("DELETE FROM core_company_module WHERE company_id=%s AND module=%s", (empresa, C.MODULO))
            else:
                c.execute("UPDATE core_company_module SET ativo=%s WHERE company_id=%s AND module=%s",
                          (anterior[0], empresa, C.MODULO))


def test_concessao_oauth_inclui_a_foto_so_com_escrita_de_produto():
    from mooduo.web import mcp_oauth as O

    snap = {"leitura": ["search"], "escrita": ["write"], "modulos": [], "consultas": [], "reg_leitura": [],
            "reg_escrita": []}
    todos = set(O.ESCOPOS_PUBLICOS)
    assert F.NOME in O._concessao(snap, todos, True)[2]
    assert F.NOME not in O._concessao(snap, todos, False)[2]
    assert F.NOME not in O._concessao({**snap, "escrita": []}, todos, True)[2]
