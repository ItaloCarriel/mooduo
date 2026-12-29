"""Manual attestation: pure controls and native message render, no real provider."""
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_whatsapp import evolution_chat as C


def test_review_cas_scope_attestation_and_legacy(monkeypatch):
    cid, aid, cv, rid, uid, token = (uuid4() for _ in range(6))
    state = {"terminal": False, "saved": None, "identity": "identity"}

    class Conn:
        def execute(self, sql, args):
            if "SELECT autor,nonce,motivo FROM wa_evo_resolucao_manual" in sql:
                assert args == (cid, aid, cv, rid)
                return SimpleNamespace(fetchone=lambda: state["saved"])
            if "SELECT dispatch_token FROM wa_evo_item" in sql:
                assert args == (cid, aid, cv, rid)
                assert "dispatch_terminado_em IS NOT NULL" in sql and "FOR UPDATE" in sql
                return SimpleNamespace(fetchone=lambda: (token,) if state["terminal"] else None)
            if "INSERT INTO wa_evo_resolucao_manual" in sql:
                assert args == (rid, cid, aid, cv, uid, rid, token)
                assert "destinatario_confirmou" in sql
                state["saved"] = (uid, rid, "destinatario_confirmou")
                return None
            pytest.fail("consulta inesperada")

    env = SimpleNamespace(company_id=cid, user_id=uid, conn=Conn())
    monkeypatch.setattr(C, "_admin", lambda *_a: None)
    monkeypatch.setattr(C, "_config", lambda *_a: None)
    monkeypatch.setattr(C, "_conta", lambda *_a, **_k: (aid, "identity"))
    monkeypatch.setattr(C, "_conversa", lambda _e, target, _a, **_k: ("123", None) if target == cv else None)
    monkeypatch.setattr(C, "_identidade", lambda *_a: (SimpleNamespace(conta_ref=state["identity"]), "mock"))
    with pytest.raises(C.ChatErro, match="encerramento"):
        C.registrar_conferencia(env, cv, rid, rid, confirmar=True)
    state["terminal"] = True
    with pytest.raises(C.ChatErro):
        C.registrar_conferencia(env, cv, rid, rid, confirmar=False)
    with pytest.raises(C.ChatErro):
        C.registrar_conferencia(env, cv, rid, uuid4(), confirmar=True)
    with pytest.raises(C.ChatErro):
        C.registrar_conferencia(env, uuid4(), rid, rid, confirmar=True)
    state["identity"] = "stale"
    with pytest.raises(C.ChatErro, match="conta mudou"):
        C.registrar_conferencia(env, cv, rid, rid, confirmar=True)
    state["identity"] = "identity"
    assert C.registrar_conferencia(env, cv, rid, rid, confirmar=True)
    assert not C.registrar_conferencia(env, cv, rid, rid, confirmar=True)
    env.user_id = uuid4()
    with pytest.raises(C.ChatErro, match="já foi conferida"):
        C.registrar_conferencia(env, cv, rid, rid, confirmar=True)


def test_native_review_menu_only_terminal_and_manual_no_delivery_label():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js indisponível no executor")
    root = Path(__file__).resolve().parents[1]
    js = (root / "mooduo/web/static/chat_evolution.js").read_text()
    snippet = js[js.index("  function messageSignature"):js.index("  function warning")]
    template = (root / "mooduo/web/templates/chat.html").read_text()
    assert 'id="evo-review-confirm" type="checkbox" name="confirmar" value="1" required' in template
    assert 'id="evo-review-submit" disabled' in template
    assert "Este registro não confirma a entrega pela API" in template
    script = "const assert=require(\"node:assert/strict\");\nclass E {\n constructor(tag,cls,txt){this.tag=tag;this.className=cls;this.textContent=txt;this.dataset={};this.children=[];}\n append(...nodes){this.children.push(...nodes);}\n setAttribute(k,v){this[k]=v;}\n}\nconst elem=(...args)=>new E(...args);\nconst selected=\"11111111-1111-1111-1111-111111111111\";\n" + snippet + "\nconst row={id:\"22222222-2222-2222-2222-222222222222\",direcao:\"saida\",corpo:\"Texto de exemplo\",\nquando:\"2026-12-28T12:00:00+00:00\",estado:\"incerto\",midia:null,conferencia:true};\nconst flatten=n=>[n,...n.children.flatMap(flatten)];\nconst eligible=flatten(messageNode(row,messageSignature(row)));\nassert.ok(eligible.some(n=>n.dataset.evoReview===row.id));\nconst blocked=flatten(messageNode({...row,conferencia:false},\"\"));\nassert.ok(!blocked.some(n=>n.dataset.evoReview));\nconst resolved=flatten(messageNode({...row,estado:\"resolvido_manual\",conferencia:false},\"\"));\nassert.ok(resolved.some(n=>n.textContent===\"Conferida manualmente\"));\nassert.ok(!resolved.some(n=>n.dataset.evoReview || n.textContent===\"Entregue\" || n.textContent===\"Lida\"));\nconsole.log(\"PASS manual review render\");\n"
    result = subprocess.run([node], input=script, capture_output=True, text=True, check=True)
    assert "PASS manual review render" in result.stdout
