"""Contrato especializado do chat: sem usuário real, sem mensagens externas, sem banco."""
import ast
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

ROOT = Path(__file__).resolve().parents[1]


class Denied(ValueError):
    pass


@pytest.fixture()
def lab():
    source = ROOT / "mooduo/addons/mooduo_mcp/chat_mcp.py"
    raw = ast.parse(source.read_text())
    raw.body = [n for n in raw.body if not isinstance(n, (ast.Import, ast.ImportFrom))]
    cid = uuid4()
    outro = uuid4()
    user = uuid4()
    mid = uuid4()
    rec = SimpleNamespace(id=cid, company_id="empresa-a", ativo=True, tipo="direto")
    outsider = SimpleNamespace(id=outro, company_id="empresa-b", ativo=True, tipo="canal")
    state = SimpleNamespace(mode="todas", chat=True, member=True, portal=False, posted=[], received=None,
                            names=["mooduo_criar_conversas_chat"], scopes=["mcp:write"], versao="v1", consent={"mooduo_criar_conversas_chat": "v1"})
    class Conn:
        def execute(self, sql, args):
            if "SELECT modo" in sql:
                return SimpleNamespace(fetchone=lambda: (state.mode,))
            if "SELECT ferramentas_oauth" in sql:
                return SimpleNamespace(fetchone=lambda: (state.names, state.scopes, state.consent))
            if "SELECT f.id::text" in sql:
                return SimpleNamespace(fetchone=lambda: (state.versao,))
            if "pg_advisory_xact_lock" in sql:
                return None
            if "SELECT canal_id" in sql:
                return SimpleNamespace(fetchone=lambda: state.received)
            if "INSERT INTO mcp_chat_envio" in sql:
                state.received = args[3:]
                return None
            raise AssertionError(sql)
    class Env:
        company_id = "empresa-a"
        user_id = user
        conn = Conn()
        acesso = SimpleNamespace(pode=lambda model, perm: model == "msg.canal" and perm == "read")
        def __contains__(self, model):
            return model == "msg.canal"
    env = Env()
    def postar(_env, id_, corpo):
        state.posted.append((id_, corpo))
        return SimpleNamespace(id=mid)
    ch = SimpleNamespace(chat_ligado=lambda _: state.chat, eh_portal=lambda _: state.portal,
                         eh_membro=lambda _env, c: state.member and c.id == cid,
                         diretos=lambda _: [{"id": cid, "nome": "Contato teste"}],
                         listar=lambda _: [{"id": outro, "nome": "Segredo", "membro": False}],
                         mensagens=lambda *_a, **_k: {"mensagens": [
                             {"id": mid, "quando": "2026-12-28", "apagada": False, "autor": "Pessoa QA", "corpo": "secreto"},
                         ], "tem_anteriores": False}, postar=postar)
    ac = SimpleNamespace(registro=lambda _e, _m, id_, _p: rec if id_ == cid else outsider)
    scope = {"UUID":UUID, "sha256":sha256, "AccessError":Denied, "AC":ac, "CH":ch}
    exec(compile(raw, str(source), "exec"), scope)
    return SimpleNamespace(api=scope, env=env, state=state, cid=cid, outro=outro)


def test_busca_so_membros_e_leitura_corpo_opt_in(lab):
    r = lab.api["buscar"](lab.env, {}, ["nome"], 20)
    assert r["quantidade"] == 1 and r["registros"][0]["id"] == str(lab.cid)
    args = {"id": str(lab.cid)}
    assert "corpo" not in lab.api["ler"](lab.env, args, ["nome"], 30)["mensagens"][0]
    assert lab.api["ler"](lab.env, args, ["corpo"], 30)["mensagens"][0]["corpo"] == "secreto"
    with pytest.raises(Denied):
        lab.api["ler"](lab.env, {"id": str(lab.outro)}, ["corpo"], 30)


def test_perm_conexao_e_modo_leitura(lab):
    autoriza = lab.api["autorizada_conexao"]
    nome = "mooduo_criar_conversas_chat"
    assert autoriza(lab.env, uuid4(), nome, "create")
    lab.state.scopes = ["mcp:read"]
    assert not autoriza(lab.env, uuid4(), nome, "create")
    lab.state.names = None
    assert not autoriza(lab.env, uuid4(), nome, "create")
    lab.state.mode = "leitura"
    args = {"id": str(lab.cid), "nonce": str(uuid4()), "corpo": "mensagem sintética"}
    with pytest.raises(Denied):
        lab.api["postar"](lab.env, args, ["corpo"])
    assert not lab.state.posted


def test_idempotencia_e_revalidacao_de_membro(lab):
    args = {"id": str(lab.cid), "nonce": str(uuid4()), "corpo": "mensagem sintética"}
    enviar = lab.api["postar"]
    r = enviar(lab.env, args, ["corpo"])
    assert not r["repetido"]
    assert enviar(lab.env, args, ["corpo"])["repetido"]
    assert len(lab.state.posted) == 1
    with pytest.raises(ValueError):
        enviar(lab.env, {**args, "corpo": "outra"}, ["corpo"])
    lab.state.member = False
    with pytest.raises(Denied):
        enviar(lab.env, args, ["corpo"])
    assert len(lab.state.posted) == 1


@pytest.mark.parametrize("status", ["chat", "portal", "campos"])
def test_recusa_sem_chat_ou_portal_ou_campo(lab, status):
    if status == "chat":
        lab.state.chat = False
    if status == "portal":
        lab.state.portal = True
    campos = [] if status == "campos" else ["corpo"]
    with pytest.raises(Denied):
        lab.api["postar"](lab.env, {"id": str(lab.cid), "nonce": str(uuid4()), "corpo": "exemplo"}, campos)
    assert not lab.state.posted


def test_alteracao_de_permissao_exige_novo_consentimento(lab):
    autorizar = lab.api["autorizada_conexao"]
    nome = "mooduo_criar_conversas_chat"
    assert autorizar(lab.env, uuid4(), nome, "create")
    lab.state.versao = "v2"
    assert not autorizar(lab.env, uuid4(), nome, "create")
    lab.state.consent[nome] = "v2"
    assert autorizar(lab.env, uuid4(), nome, "create")


def test_nome_desabilitado_nao_pode_ser_inferido_por_busca(lab):
    with pytest.raises(Denied):
        lab.api["buscar"](lab.env, {"busca": "Contato"}, [], 20)
