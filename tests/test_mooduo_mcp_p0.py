"""P0 do MCP (plano do Arquiteto rev 1.1): camada controlada, guarda fiscal, D6, auditoria e transporte.

Critérios: CA-0 (fiscal/DF-e/segredos fora), CA-F2 (recusa com nota ligada em fatura, pedido e PDV, sem chamar
cancelamento fiscal), arquivar no lugar de excluir, auditoria sem valores, isError, cotas, Host/recurso, LRU,
cloud_only, ISSUER configurável e chave mdu_ recusada.
"""
from __future__ import annotations

import importlib
import json
import secrets
import uuid
from decimal import Decimal as D

import pytest
from fastapi.testclient import TestClient

from mooduo.addons.mooduo_fatura import servico as S
from mooduo.addons.mooduo_mcp import acoes as A
from mooduo.addons.mooduo_mcp import conexoes as C
from mooduo.addons.mooduo_mcp import contratos as K
from mooduo.addons.mooduo_mcp import denylist as DL
from mooduo.addons.mooduo_mcp import generico as G
from mooduo.addons.mooduo_mcp import nucleo as N
from mooduo.orm.registry import registry
from mooduo.web import app as W
from mooduo.web import mcp_oauth as O
from mooduo.web import mcp_web as M

MODULOS = ["mooduo_core", "mooduo_clientes", "mooduo_catalogo", "mooduo_fatura", "mooduo_financeiro"]


# ------------------------------------------------------------------ apoio
def _ligar_mcp(env):
    env.conn.execute("""INSERT INTO core_company_module(company_id,module,ativo) VALUES (%s,%s,true)
        ON CONFLICT (company_id,module) DO UPDATE SET ativo=true""", (env.company_id, C.MODULO))


def _admin(env):
    return env.conn.execute("SELECT id FROM core_user WHERE login='admin'").fetchone()[0]


def _conexao(env, perfil="amplo", nivel="B", escrita=("mooduo_clientes", "mooduo_catalogo", "mooduo_fatura")):
    _ligar_mcp(env)
    leitura = sorted(set(MODULOS) | set(escrita))
    token = C.emitir(env, f"P0 {perfil} {uuid.uuid4().hex[:6]}", _admin(env), 7, ["search"], leitura,
                     list(escrita) if perfil != "leitura" else [], perfil=perfil, nivel_max=nivel)
    cid = env.conn.execute("SELECT id FROM mcp_conexao WHERE segredo_digest=%s", (C._digest(token),)).fetchone()[0]
    return token, cid


def _pedido(env, *, confirmar=False):
    cli = env["core.parceiro"].create({"nome": f"Cliente P0 {uuid.uuid4().hex[:5]}", "tipo_pessoa": "fisica",
                                       "eh_cliente": True})
    prod = env["core.produto"].create({"sku": f"P0-{uuid.uuid4().hex[:6]}", "nome": "Produto P0", "preco_base": "10"})
    ped = env["venda.pedido"].create({"parceiro_id": cli.id, "item_ids": [("create", {
        "produto_id": prod.id, "descricao": "Item", "quantidade": D("1"), "preco_unitario": D("10")})]})
    return S.confirmar_venda(env, ped) if confirmar else ped


def _nota(env, modelo, rid, situacao="autorizada", documento="nfe"):
    return env["fiscal.emitido"].create({"documento": documento, "chave": secrets.token_hex(22), "ambiente": 2,
                                         "situacao": situacao, "origem_modelo": modelo, "origem_id": str(rid)})


@pytest.fixture
def sem_fiscal(monkeypatch):
    """Qualquer chamada de cancelamento/emissão fiscal derruba o teste (CA-F2: o MCP nunca chama)."""
    chamadas = []

    def proibido(*a, **k):
        chamadas.append(a)
        raise AssertionError("o MCP chamou função fiscal proibida")

    for caminho in DL.FUNCOES_FISCAIS_PROIBIDAS + ("mooduo.addons.mooduo_fiscal_br.fila.pedir_cancelamento",):
        mod, nome = caminho.rsplit(".", 1)
        try:
            modulo = importlib.import_module(mod)
        except ImportError:
            continue
        if hasattr(modulo, nome):
            monkeypatch.setattr(modulo, nome, proibido)
    return chamadas


def _chamar(env, conexao, nome, args):
    alvo = N.resolver(env, conexao, nome)
    assert alvo is not None, f"ferramenta {nome} indisponível"
    return N.chamar(env, conexao, *alvo, nome, args)


# ------------------------------------------------------------------ CA-0: denylist e catálogo
def test_denylist_fixa_cobre_fiscal_dfe_segredos_e_dinheiro():
    for nome in ("fiscal.emitido", "fiscal.fila_nfce", "dfe.documento", "escrituracao.x", "settings.value",
                 "svc.token", "mcp_conexao", "core.user", "fin.conexao_bancaria"):
        assert not DL.modelo_legivel(nome), nome
    for nome in ("fiscal.emitido", "fin.movimento", "fin.caixa", "pdv.config", "pos.venda", "estoque.movimento",
                 "core.company", "svc.tipo", "rest.comanda", "settings.value"):
        assert not DL.modelo_gravavel(nome), nome
    assert DL.modelo_legivel("fiscal.ncm") and not DL.modelo_gravavel("fiscal.ncm")
    for campo in ("cert_pfx", "cert_senha_enc", "csc", "token_csc", "webhook_url", "segredo_digest", "api_key"):
        assert DL.nome_secreto(campo), campo
    if "fiscal.emitido" in registry:              # Fiscal F1: chave e protocolo legíveis; XML não
        cls = registry["fiscal.emitido"]
        assert DL.campo_legivel(cls, "chave") and DL.campo_legivel(cls, "protocolo")
        assert not DL.campo_legivel(cls, "xml_autorizado")


def test_todo_modelo_classificado_e_contratos_sem_campo_de_servico():
    contratos = K.contratos()
    for nome in registry:
        assert DL.classificar(nome, contratos) in ("negado", "leitura_ok", "contrato")
    for modelo, c in contratos.items():
        assert not set(c["campos"]) & DL.CAMPOS_SERVICO, modelo
        assert "estado" not in c["campos"] and "situacao" not in c["campos"]
        assert DL.modelo_gravavel(modelo), modelo
    assert {"core.parceiro", "core.produto", "venda.pedido", "compra.pedido"} <= set(contratos)


def test_catalogo_controlado_sem_fiscal_nem_escrita_proibida(make_env):
    with make_env("A") as env:
        _, cid = _conexao(env)
        tools = N.ferramentas(env, cid)
        nomes = {t["name"] for t in tools}
        assert nomes and len(tools) <= G.MAX_FERRAMENTAS
        assert len(json.dumps(tools)) <= G.MAX_CATALOGO + 64 * 1024
        assert not any("__fiscal_emitido" in n or "__dfe_" in n or "__settings_" in n for n in nomes)
        assert not any(n.startswith("financeiro__fin_") and n.endswith(("_criar", "_alterar", "_arquivar"))
                       for n in nomes)
        assert "clientes__core_parceiro_arquivar" in nomes and "fatura__venda_pedido_criar" in nomes
        assert not any(n.endswith("_excluir") or n.endswith("_unlink") for n in nomes)
        assert "venda_pedido_cancelar" in nomes and "fin_movimento_cancelar" in nomes
        assert not set(A.DESLIGADAS) & nomes                       # Contador/Fiscal: desligadas no P0
        for t in tools:
            assert t["inputSchema"]["additionalProperties"] is False
            if t["name"].endswith(("_alterar", "_criar")):
                assert "estado" not in json.dumps(t["inputSchema"]["properties"])


def test_perfil_leitura_nao_escreve_e_legado_nao_ganha_generico(make_env):
    with make_env("A") as env:
        _, cid = _conexao(env, perfil="leitura")
        nomes = {t["name"] for t in N.ferramentas(env, cid)}
        assert nomes and all(n.endswith(("_buscar", "_ler")) for n in nomes)
        _ligar_mcp(env)
        legado = C.emitir(env, "legado p0", _admin(env), 7)
        lid = env.conn.execute("SELECT id FROM mcp_conexao WHERE segredo_digest=%s", (C._digest(legado),)).fetchone()[0]
        assert N.ferramentas(env, lid) == []


# ------------------------------------------------------------------ escrita controlada
def test_criar_alterar_arquivar_com_auditoria_sem_valores(make_env):
    with make_env("A") as env:
        _, cid = _conexao(env)
        cpf = "52998224725"
        res, aud = _chamar(env, cid, "clientes__core_parceiro_criar",
                           {"registros": [{"nome": "Fulano P0", "cpf_cnpj": cpf}]})
        assert res["isError"] is False, res
        pid = res["structuredContent"]["criados"][0]["id"]
        assert aud["escrita"] and aud["registro_ids"] and "cpf_cnpj" in aud["campos"]
        assert cpf not in json.dumps(aud, default=str) and len(aud["hash_args"]) == 64
        C.registrar_uso(env, cid, "tools/call", aud.pop("resultado"), aud)
        linha = env.conn.execute("""SELECT ferramenta, modelo, operacao, escrita, campos, hash_args, registro_ids
            FROM mcp_requisicao WHERE conexao_id=%s ORDER BY id DESC LIMIT 1""", (cid,)).fetchone()
        assert linha[0] == "clientes__core_parceiro_criar" and linha[1] == "core.parceiro" and linha[3] is True
        assert cpf not in json.dumps([str(x) for x in linha])
        with pytest.raises(Exception):                         # trilha imutável
            with env.conn.transaction():
                env.conn.execute("UPDATE mcp_requisicao SET resultado='ok' WHERE conexao_id=%s", (cid,))
        # campo de serviço e campo fora do contrato voltam como isError, com o campo
        res, _ = _chamar(env, cid, "clientes__core_parceiro_alterar", {"id": pid, "valores": {"company_id": pid}})
        assert res["isError"] and res["structuredContent"]["erro"]["campo"] == "company_id"
        # arquivar no lugar de excluir: o registro continua no banco
        res, aud = _chamar(env, cid, "clientes__core_parceiro_arquivar", {"ids": [pid]})
        assert res["isError"] is False
        assert env.conn.execute("SELECT count(*) FROM core_parceiro WHERE id=%s", (pid,)).fetchone()[0] == 1
        assert not env["core.parceiro"].browse([uuid.UUID(pid)])


def test_simular_nao_grava_e_idempotencia_repete(make_env):
    with make_env("A") as env:
        _, cid = _conexao(env)
        sku = f"SIM-{uuid.uuid4().hex[:6]}"
        res, aud = _chamar(env, cid, "catalogo__core_produto_criar",
                           {"registros": [{"sku": sku, "nome": "Simulado"}], "simular": True})
        assert res["structuredContent"]["nada_gravado"] and aud["simulado"]
        assert env.conn.execute("SELECT count(*) FROM core_produto WHERE sku=%s", (sku,)).fetchone()[0] == 0
        args = {"registros": [{"sku": sku, "nome": "Real"}], "chave_idempotencia": "chave-" + sku}
        r1, _ = _chamar(env, cid, "catalogo__core_produto_criar", args)
        r2, _ = _chamar(env, cid, "catalogo__core_produto_criar", args)
        assert r2["structuredContent"]["repetida"] is True
        assert r1["structuredContent"]["criados"][0]["id"] == r2["structuredContent"]["criados"][0]["id"]
        r3, _ = _chamar(env, cid, "catalogo__core_produto_criar",
                        {**args, "registros": [{"sku": sku + "X", "nome": "Outro"}]})
        assert r3["isError"] and r3["structuredContent"]["erro"]["codigo"] == "chave_idempotencia"


def test_lote_acima_de_10_vira_proposta(make_env):
    with make_env("A") as env:
        _, cid = _conexao(env)
        regs = [{"sku": f"LT-{uuid.uuid4().hex[:8]}", "nome": f"Lote {i}"} for i in range(11)]
        res, aud = _chamar(env, cid, "catalogo__core_produto_criar", {"registros": regs})
        assert res["structuredContent"]["situacao"] == "pendente" and aud["resultado"] == "proposta"
        assert env.conn.execute("SELECT count(*) FROM core_produto WHERE sku=%s", (regs[0]["sku"],)).fetchone()[0] == 0


def test_cota_de_escrita_no_postgres(make_env):
    with make_env("A") as env:
        _, cid = _conexao(env)
        for _ in range(N.COTA_MINUTO):
            C.registrar_uso(env, cid, "tools/call", "ok", {"escrita": True})
        res, aud = _chamar(env, cid, "catalogo__core_produto_criar",
                           {"registros": [{"sku": "COTA-" + uuid.uuid4().hex[:6], "nome": "x"}]})
        assert res["isError"] and aud["codigo_erro"] == "cota"
        res, _ = _chamar(env, cid, "catalogo__core_produto_buscar", {"limite": 1})     # leitura segue
        assert res["isError"] is False


# ------------------------------------------------------------------ D6 e guarda fiscal (CA-F2)
def test_cancelar_pedido_rascunho_nivel_a(make_env, sem_fiscal):
    with make_env("A") as env:
        _, cid = _conexao(env)
        ped = _pedido(env)
        res, aud = _chamar(env, cid, "venda_pedido_cancelar",
                           {"id": str(ped.id), "justificativa": "cliente desistiu da compra hoje"})
        assert res["isError"] is False and aud["nivel"] == "A", res
        assert env["venda.pedido"].browse([ped.id]).estado == "cancelado"
        res, _ = _chamar(env, cid, "venda_pedido_cancelar", {"id": str(ped.id), "justificativa": "curta"})
        assert res["isError"] is False or res["structuredContent"]["erro"]["codigo"] == "justificativa"
        assert not sem_fiscal


def test_cancelar_pedido_confirmado_vira_proposta_e_aprovador_diferente(make_env, sem_fiscal):
    with make_env("A") as env:
        _, cid = _conexao(env)
        ped = _pedido(env, confirmar=True)
        assert ped.estado == "confirmado"
        res, aud = _chamar(env, cid, "venda_pedido_cancelar",
                           {"id": str(ped.id), "justificativa": "pedido duplicado pelo vendedor"})
        assert res["isError"] is False and aud["nivel"] == "B" and aud["resultado"] == "proposta", res
        assert env["venda.pedido"].browse([ped.id]).estado == "confirmado"       # nada gravado
        pid = uuid.UUID(res["structuredContent"]["proposta"])
        from mooduo.orm import Environment

        dono = Environment(env.conn, user_id=_admin(env), company_id=env.company_id,
                           company_ids=[env.company_id], node_id=env.node_id, node_tag=env.node_tag)
        with pytest.raises(G.Recusa):                          # D20: o responsável não aprova a própria proposta
            N.decidir(dono, pid, True)
        out = N.decidir(env, pid, True)                         # outro humano (sessão do ERP)
        assert out["estado"] == "aprovada"
        assert env["venda.pedido"].browse([ped.id]).estado == "cancelado"
        assert not sem_fiscal


def test_recusa_sempre_com_nota_ligada_ao_pedido_e_a_fatura(make_env, sem_fiscal):
    with make_env("A") as env:
        _, cid = _conexao(env)
        ped = _pedido(env, confirmar=True)
        _nota(env, "venda.pedido", ped.id)
        res, _ = _chamar(env, cid, "venda_pedido_cancelar",
                         {"id": str(ped.id), "justificativa": "teste com nota autorizada"})
        assert res["isError"] and "documento fiscal" in res["structuredContent"]["erro"]["mensagem"]
        assert "devolução" in res["structuredContent"]["erro"]["mensagem"]
        with pytest.raises(S.FaturaErro):
            S.cancelar_pedido(env, ped, "teste direto com nota", permitir_confirmado=True)
        # fatura em rascunho com NFC-e em contingência ligada: cancelar pelo MCP recusa
        fat = env["fin.movimento"].search(S.Filter.eq("venda_id", ped.id), limit=1)
        assert fat
        _nota(env, "fin.movimento", fat.id, situacao="contingencia", documento="nfce")
        res, _ = _chamar(env, cid, "fin_movimento_cancelar", {"id": str(fat.id)})
        assert res["isError"] and "documento fiscal" in res["structuredContent"]["erro"]["mensagem"]
        assert env["fin.movimento"].browse([fat.id]).estado == "rascunho"
        # a guarda do serviço também vale para o caminho interno (estornar/cancelar) sob MCP
        marca = S.SEM_EFEITO_FISCAL.set(True)
        try:
            with pytest.raises(S.FaturaErro):
                S._cancelar_notas_fiscais(env, fat, "teste")
        finally:
            S.SEM_EFEITO_FISCAL.reset(marca)
        assert not sem_fiscal


def test_nota_cancelada_ou_inutilizada_nao_bloqueia(make_env, sem_fiscal):
    with make_env("A") as env:
        ped = _pedido(env)
        _nota(env, "venda.pedido", ped.id, situacao="cancelada")
        _nota(env, "venda.pedido", ped.id, situacao="inutilizada")
        assert S.documentos_fiscais_ligados(env, pedido=ped) == []
        _nota(env, "venda.pedido", ped.id, situacao="retorno_desconhecido")
        assert S.documentos_fiscais_ligados(env, pedido=ped)


def test_faturado_e_pdv_recusam(make_env, sem_fiscal, monkeypatch):
    with make_env("A") as env:
        _, cid = _conexao(env)
        ped = _pedido(env, confirmar=True)
        fat = env["fin.movimento"].search(S.Filter.eq("venda_id", ped.id), limit=1)
        env.conn.execute("UPDATE fin_movimento SET origem='PDV caixa 1' WHERE id=%s", (fat.id,))
        res, _ = _chamar(env, cid, "venda_pedido_cancelar",
                         {"id": str(ped.id), "justificativa": "venda do balcão pelo pdv"})
        assert res["isError"] and "PDV" in res["structuredContent"]["erro"]["mensagem"]
        res, _ = _chamar(env, cid, "venda_pedido_confirmar", {"id": str(_pedido(env).id)})
        assert res["isError"] is False                                 # confirmar segue nível A
        assert not sem_fiscal


def test_escrita_direta_de_estado_recusada(make_env):
    with make_env("A") as env:
        _, cid = _conexao(env)
        ped = _pedido(env)
        res, _ = _chamar(env, cid, "fatura__venda_pedido_alterar", {"id": str(ped.id), "valores": {"estado": "cancelado"}})
        assert res["isError"] and res["structuredContent"]["erro"]["campo"] == "estado"
        res, _ = _chamar(env, cid, "fatura__venda_pedido_alterar", {"id": str(ped.id), "valores": {"nome": "X"}})
        assert res["isError"]


# ------------------------------------------------------------------ transporte (Integrações I1-I6)
def _rpc(cliente, token, metodo, params=None, **heads):
    return cliente.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": metodo, "params": params or {}},
                        headers={"Authorization": "Bearer " + token, **heads})


def test_http_iserror_host_mdu_versao_e_cloud_only(make_env, monkeypatch):
    monkeypatch.setattr(M, "_JANELAS", {})
    with make_env("A", rollback=False) as env:
        token, cid = _conexao(env)
        pid = str(env["core.parceiro"].create({"nome": "HTTP P0"}).id)
    try:
        with TestClient(W.app, base_url=O.ISSUER) as c:
            assert _rpc(c, token, "initialize", {"protocolVersion": "1999-01-01"}).json()["result"]["protocolVersion"]
            nomes = {t["name"] for t in _rpc(c, token, "tools/list").json()["result"]["tools"]}
            assert "clientes__core_parceiro_ler" in nomes
            r = _rpc(c, token, "tools/call", {"name": "clientes__core_parceiro_ler", "arguments": {"ids": "x"}}).json()
            assert r["result"]["isError"] is True
            r = _rpc(c, token, "tools/call", {"name": "clientes__core_parceiro_ler", "arguments": {"ids": [pid]}}).json()
            assert r["result"]["isError"] is False and r["result"]["structuredContent"]["registros"]
            assert _rpc(c, token, "tools/call", {"name": "nao_existe"}).json()["error"]["code"] == -32602
            assert _rpc(c, token, "ping", Origin="https://x.example").status_code == 403
            assert _rpc(c, "mdu_" + secrets.token_urlsafe(32), "tools/list").status_code == 401
            monkeypatch.setenv("MOODUO_PAPEL_INSTALACAO", "loja")
            assert _rpc(c, token, "tools/list").status_code == 404
            assert c.get("/mcp").status_code == 404
            monkeypatch.delenv("MOODUO_PAPEL_INSTALACAO")
        with TestClient(W.app) as outro_host:                       # chave manual também confere o Host
            assert _rpc(outro_host, token, "tools/list").status_code == 404
        with make_env("A") as env2:
            linha = env2.conn.execute("""SELECT ferramenta, resultado, codigo_erro, ip_prefixo, duracao_ms
                FROM mcp_requisicao WHERE conexao_id=%s AND ferramenta IS NOT NULL ORDER BY id DESC LIMIT 1""",
                                      (cid,)).fetchone()
            assert linha and linha[0] == "clientes__core_parceiro_ler" and linha[4] is not None
    finally:
        with make_env("A", rollback=False) as env:
            env.conn.execute("UPDATE mcp_conexao SET revogado_em=now() WHERE id=%s", (cid,))


def test_limitador_descarta_a_chave_mais_antiga(monkeypatch):
    monkeypatch.setattr(M, "_JANELAS", {})
    for i in range(M.MAX_JANELAS):
        assert M._permitir(("ip", f"10.0.{i // 256}.{i % 256}"), 240)
    assert M._permitir(("ip", "203.0.113.9"), 240)                # antes: 429 para todo mundo
    assert len(M._JANELAS) == M.MAX_JANELAS and ("ip", "10.0.0.0") not in M._JANELAS


def test_recurso_do_token_oauth_conferido_no_uso(make_env):
    with make_env("A") as env:
        _ligar_mcp(env)
        token, cid = _conexao(env, perfil="leitura")
        oauth_token = f"mooduo_oauth.{uuid.UUID(str(env.company_id)).hex}.{secrets.token_hex(32)}"
        env.conn.execute("UPDATE mcp_conexao SET segredo_digest=%s WHERE id=%s", (C._digest(oauth_token), cid))
        env.conn.execute("""INSERT INTO mcp_oauth_renovacao (conexao_id, company_id, digest, cliente, recurso, expira_em)
            VALUES (%s,%s,%s,'teste','https://outro.example/mcp', now()+interval '1 day')""",
                         (cid, env.company_id, secrets.token_hex(32)))
        assert C.autenticar(env, oauth_token, O._recurso()) is None
        env.conn.execute("UPDATE mcp_oauth_renovacao SET recurso=%s WHERE conexao_id=%s", (O._recurso(), cid))
        assert C.autenticar(env, oauth_token, O._recurso()) is not None
        assert C.autenticar(env, oauth_token, None) is None


def test_issuer_configuravel(monkeypatch):
    try:
        monkeypatch.setenv("MOODUO_MCP_ISSUER", "https://staging.mooduo.example/")
        importlib.reload(O)
        assert O.ISSUER == "https://staging.mooduo.example" and O._recurso() == O.ISSUER + "/mcp"
    finally:
        monkeypatch.delenv("MOODUO_MCP_ISSUER", raising=False)
        importlib.reload(O)
    assert O.ISSUER == "https://app.mooduo.com.br"


def test_cloud_only_recusa_instalar_fora_da_central(monkeypatch, conn):
    from mooduo.config import settings
    from mooduo.modules import installer as I
    from mooduo.modules.manifest import load_manifests

    assert load_manifests(settings.addons_path)["mooduo_mcp"].runtime == "cloud_only"
    monkeypatch.setenv("MOODUO_PAPEL_INSTALACAO", "loja")
    assert not I.e_central()
    with pytest.raises(I.PerfilError):
        I._instalar_um(conn, load_manifests(settings.addons_path)["mooduo_mcp"])
    monkeypatch.setenv("MOODUO_PAPEL_INSTALACAO", "central")
    assert I.e_central()
