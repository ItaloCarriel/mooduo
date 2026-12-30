"""Administrative cancellation/abandonment of synthetic attempts, never provider sends."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mooduo import db
from mooduo.addons.mooduo_core import segmentos
from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests.msg_helpers import como, usuario
from tests.qa_helpers import env_commit, empresa_isolada, web_qa  # noqa: F401
from tests.test_evolution_chat_transport import DEST, ORIGIN, ROW, Response


@pytest.mark.parametrize(("disparada", "token", "terminal", "reason"), [
    (None, None, None, "antes_disparo"),
    (True, None, None, "sem_prova"),
    (True, True, None, "sem_prova"),
    (True, True, True, "terminal"),
    (None, True, True, "sem_prova"),
])
def test_pending_reason_never_infers_terminality(disparada, token, terminal, reason):
    assert C._motivo_pendente(disparada, token, terminal) == reason
    assert C.TentativaPendente(reason).codigo == reason


def test_default_off_and_explicit_confirmation(monkeypatch):
    monkeypatch.setattr(C, "_admin", lambda *_: None)
    monkeypatch.setattr(C, "_config", lambda *_: None)
    monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_CANCELAMENTO", raising=False)
    rid = uuid4()
    with pytest.raises(C.ChatErro, match="habilitado"):
        C.cancelar_tentativa(None, uuid4(), rid, rid, modo="antes_disparo", confirmar=True)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_CANCELAMENTO", "1")
    with pytest.raises(C.ChatErro, match="Confirme"):
        C.cancelar_tentativa(None, uuid4(), rid, rid, modo="antes_disparo", confirmar=False)
    with pytest.raises(C.ChatErro, match="Confirme"):
        C.cancelar_tentativa(None, uuid4(), rid, uuid4(), modo="antes_disparo", confirmar=True)


def test_cancel_service_exact_scope_and_immutable_decision(monkeypatch):
    cid, aid, cv, rid, uid, token = (uuid4() for _ in range(6))
    state = {"row": ("incerto", None, None, None, None), "decision": [], "identity": "bound"}
    calls = []

    class Conn:
        def execute(self, sql, args):
            calls.append(sql)
            if "SELECT autor,nonce,motivo FROM wa_evo_cancelamento" in sql:
                assert args == (cid, aid, cv, rid, cid, aid, cv, rid)
                return SimpleNamespace(fetchall=lambda: state["decision"])
            if "coalesce(disparada_em,midia_claim_em)" in sql:
                assert args == (cid, aid, cv, rid) and "FOR UPDATE" in sql
                return SimpleNamespace(fetchone=lambda: state["row"])
            if "INSERT INTO wa_evo_cancelamento" in sql:
                assert args == (rid, cid, aid, cv, uid, rid)
                state["decision"] = [(uid, rid, "antes_disparo")]
                return None
            if "INSERT INTO wa_evo_resolucao_manual" in sql:
                assert args == (rid, cid, aid, cv, uid, rid, token)
                assert "encerrado_sem_confirmacao" in sql
                state["decision"] = [(uid, rid, "encerrado_sem_confirmacao")]
                return None
            pytest.fail("consulta fora do contrato")

    env = SimpleNamespace(company_id=cid, user_id=uid, conn=Conn())
    def account(*_a, **k):
        return (aid, "bound") if k == {"lock": True} else None
    def conversation(_e, target, a, **k):
        return ("1234567890", None) if (target, a, k) == (cv, aid, {"lock": True}) else None
    monkeypatch.setattr(C, "_conta", account)
    monkeypatch.setattr(C, "_conversa", conversation)
    monkeypatch.setattr(C, "_admin", lambda *_: None)
    monkeypatch.setattr(C, "_config", lambda *_: None)
    monkeypatch.setattr(C, "_identidade", lambda *_: (SimpleNamespace(conta_ref=state["identity"]), "mock"))
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_CANCELAMENTO", "1")
    assert C.cancelar_tentativa(env, cv, rid, rid, modo="antes_disparo", confirmar=True)
    assert not C.cancelar_tentativa(env, cv, rid, rid, modo="antes_disparo", confirmar=True)
    with pytest.raises(C.ChatErro, match="imutável"):
        C.cancelar_tentativa(env, cv, rid, rid, modo="encerrado_sem_confirmacao", confirmar=True)
    state["decision"] = []
    state["row"] = ("incerto", None, True, token, None)
    for mode in ("antes_disparo", "encerrado_sem_confirmacao"):
        with pytest.raises(C.TentativaPendente, match="comprovar"):
            C.cancelar_tentativa(env, cv, rid, rid, modo=mode, confirmar=True)
    state["row"] = ("incerto", None, True, token, True)
    state["identity"] = "different"
    with pytest.raises(C.ChatErro, match="conta mudou"):
        C.cancelar_tentativa(env, cv, rid, rid, modo="encerrado_sem_confirmacao", confirmar=True)
    state["identity"] = "bound"
    assert C.cancelar_tentativa(env, cv, rid, rid, modo="encerrado_sem_confirmacao", confirmar=True)
    assert not C.cancelar_tentativa(env, cv, rid, rid, modo="encerrado_sem_confirmacao", confirmar=True)
    assert len([s for s in calls if "INSERT INTO" in s]) == 2


def config(monkeypatch, cid):
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(cid))
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN", ORIGIN)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE", "pilot")
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_CANCELAMENTO", "1")
    identity = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    monkeypatch.setattr(T, "verificar", lambda *_a, **_k: identity)
    monkeypatch.setattr(T, "enviar", lambda *_a: pytest.fail("não pode enviar"))
    return identity


def set_config(env):
    S.set_values(env, {"servicos.wa_provedor": "evolution", "servicos.wa_url": ORIGIN,
                       "servicos.wa_instancia": "pilot", "servicos.wa_chave": "mock"})


def test_preclaim_postterminal_and_legacy_tenant_isolation(make_env, companies, monkeypatch):
    from mooduo.orm import Environment

    cid = companies["A"]
    config(monkeypatch, cid)
    with make_env("A", allowed="AB") as env:
        set_config(env)
        admin = usuario(env, "evo.cancel.admin", cid, admin=True)
        normal = usuario(env, "evo.cancel.normal", cid)
        e = como(env, admin)
        account = C.vincular(e, confirmar=True)
        cv = C.iniciar_numero(e, DEST)
        nonce = uuid4()
        old, _ = C.reservar(e, cv, nonce, "nunca disparada", consentimento=True)
        with pytest.raises(C.TentativaPendente, match="sem disparo"):
            C.reservar(e, cv, uuid4(), "nunca disparada", consentimento=False)
        with pytest.raises(C.ChatErro):
            C.cancelar_tentativa(como(env, normal), cv, old, old, modo="antes_disparo", confirmar=True)
        e.apply_db_context()
        with pytest.raises(C.ChatErro):
            C.cancelar_tentativa(e, uuid4(), old, old, modo="antes_disparo", confirmar=True)
        assert C.cancelar_tentativa(e, cv, old, old, modo="antes_disparo", confirmar=True)
        assert not C.cancelar_tentativa(e, cv, old, old, modo="antes_disparo", confirmar=True)
        assert C._claim(e, cv, old) == "nao_enviado"
        assert C.reservar(e, cv, nonce, "nunca disparada", consentimento=False) == (None, "nao_enviado")
        assert env.conn.execute("SELECT envio_estado,disparada_em,dispatch_token,dispatch_terminado_em,id_externo FROM wa_evo_item WHERE id=%s",
                                (old,)).fetchone() == ("nao_enviado", None, None, None, None)
        assert env.conn.execute("SELECT motivo FROM wa_evo_cancelamento WHERE item_id=%s", (old,)).fetchone()[0] == "antes_disparo"
        with pytest.raises(Exception, match="imutável"), env.conn.transaction():
            env.conn.execute("DELETE FROM wa_evo_cancelamento WHERE item_id=%s", (old,))
        current_nonce = uuid4()
        current, _ = C.reservar(e, cv, current_nonce, "resultado inconclusivo", consentimento=False)
        claim = C._claim(e, cv, current)
        assert claim
        for mode in ("antes_disparo", "encerrado_sem_confirmacao"):
            with pytest.raises(C.TentativaPendente, match="comprovar"):
                C.cancelar_tentativa(e, cv, current, current, modo=mode, confirmar=True)
        with pytest.raises(C.TentativaPendente, match="comprovar"):
            C.reservar(e, cv, uuid4(), "resultado inconclusivo", consentimento=False)
        C._marcar_terminal(e, cv, current, claim.token)
        with pytest.raises(C.ChatErro, match="já foi disparada"):
            C.cancelar_tentativa(e, cv, current, current, modo="antes_disparo", confirmar=True)
        with pytest.raises(C.TentativaPendente, match="pode ter sido entregue"):
            C.reservar(e, cv, uuid4(), "resultado inconclusivo", consentimento=False)
        assert C.cancelar_tentativa(e, cv, current, current, modo="encerrado_sem_confirmacao", confirmar=True)
        assert not C.cancelar_tentativa(e, cv, current, current, modo="encerrado_sem_confirmacao", confirmar=True)
        with pytest.raises(C.ChatErro):
            C.registrar_conferencia(e, cv, current, current, confirmar=True)
        assert env.conn.execute("SELECT envio_estado,id_externo FROM wa_evo_item WHERE id=%s",
                                (current,)).fetchone() == ("incerto", None)
        f = C.ficha(e, cv)
        assert not f["bloqueado"]
        m = next(m for m in f["mensagens"] if m["id"] == str(current))
        assert m["estado"] == "resolvido_manual" and m["resolucao_motivo"] == "encerrado_sem_confirmacao"
        assert C.reservar(e, cv, current_nonce, "resultado inconclusivo", consentimento=False) == (None, "resolvido_manual")
        assert C._claim(e, cv, current) is None
        legacy, _ = C.reservar(e, cv, uuid4(), "legado", consentimento=False)
        # Simulate a past schema without token; elapsed time must never be accepted.
        env.conn.execute("UPDATE wa_evo_item SET disparada_em=%s WHERE id=%s",
                         (datetime.now(timezone.utc)-timedelta(days=365), legacy))
        for mode in ("antes_disparo", "encerrado_sem_confirmacao"):
            with pytest.raises(C.TentativaPendente, match="suporte"):
                C.cancelar_tentativa(e, cv, legacy, legacy, modo=mode, confirmar=True)
        with pytest.raises(C.TentativaPendente, match="suporte"):
            C.reservar(e, cv, uuid4(), "legado", consentimento=False)
        assert not C.ficha(e, cv)["bloqueado"]
        fresh, state = C.reservar(e, cv, uuid4(), "mensagem nova independente", consentimento=False)
        assert fresh != legacy and state == "incerto"
        assert env.conn.execute("SELECT envio_estado,id_externo,dispatch_token FROM wa_evo_item WHERE id=%s",
                                (legacy,)).fetchone() == ("incerto", None, None)
        assert C._claim(e, cv, legacy) is None
        b = Environment(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]])
        b.apply_db_context()
        assert env.conn.execute("SELECT count(*) FROM wa_evo_cancelamento").fetchone()[0] == 0
        assert env.conn.execute("SELECT count(*) FROM wa_evo_resolucao_manual WHERE conta_id=%s", (account,)).fetchone()[0] == 0
        e.apply_db_context()


def test_claim_cancel_real_concurrency_and_csrf(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    config(monkeypatch, cid)
    with env_commit(cid) as env:
        segmentos._gravar(env.conn, cid, "mooduo_whatsapp", True, "manual")
        segmentos.limpar_cache()
        set_config(env)
        env.conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (uid,))
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        C.vincular(env, confirmar=True)
        cv = C.iniciar_numero(env, DEST)
        rid, _ = C.reservar(env, cv, uuid4(), "race sintético", consentimento=True)
    action = f"/chat/evolution/{cv}/mensagens/{rid}/cancelamento"
    fields = {"chave": str(rid), "confirmar": "1", "modo": "antes_disparo"}
    web_qa.sem_csrf_auto = True
    try:
        assert web_qa.post(action, data=fields, follow_redirects=False).status_code == 403
    finally:
        web_qa.sem_csrf_auto = False
    barrier = Barrier(2)
    def claim():
        barrier.wait(timeout=10)
        with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
            return isinstance(C._claim(env, cv, rid), C.Claim)
    def cancel():
        barrier.wait(timeout=10)
        try:
            with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
                return C.cancelar_tentativa(env, cv, rid, rid, modo="antes_disparo", confirmar=True)
        except C.TentativaPendente:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(claim), pool.submit(cancel)
        claimed, canceled = a.result(timeout=30), b.result(timeout=30)
    assert claimed != canceled
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        item = env.conn.execute("SELECT envio_estado,dispatch_token FROM wa_evo_item WHERE id=%s", (rid,)).fetchone()
        if claimed:
            assert item[0] == "incerto" and item[1] is not None
            C._marcar_terminal(env, cv, rid, item[1])
        else:
            assert item == ("nao_enviado", None)
    # Replay/cancel route accepted only for correct scope and explicit form values; never a provider call.
    if claimed:
        fields["modo"] = "encerrado_sem_confirmacao"
    assert web_qa.post(action, data=fields, follow_redirects=False).status_code == 303
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        assert not C.ficha(env, cv)["bloqueado"]
        assert C._claim(env, cv, rid) == (None if claimed else "nao_enviado")


def test_approved_cancel_ui_ssr_poll_and_form(web_qa, monkeypatch):
    cid, uid = web_qa.empresa.id, web_qa.empresa.user_id
    config(monkeypatch, cid)
    with env_commit(cid) as env:
        segmentos._gravar(env.conn, cid, "mooduo_whatsapp", True, "manual")
        segmentos.limpar_cache()
        set_config(env)
        env.conn.execute("UPDATE core_user SET is_admin=true WHERE id=%s", (uid,))
    outgoing_nonce = uuid4()
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        C.vincular(env, confirmar=True)
        cv = C.iniciar_numero(env, DEST)
        rid, _ = C.reservar(env, cv, outgoing_nonce, "Mensagem fictícia", consentimento=True)
    path = f"/chat/evolution/{cv}"
    action = path + f"/mensagens/{rid}/cancelamento"
    def page():
        response = web_qa.get(path)
        assert response.status_code == 200
        return response.text
    def item():
        response = web_qa.get(f"/chat/evolution/estado?conversa={cv}")
        assert response.status_code == 200
        return response.json()["conversa"]["mensagens"][0]
    pre = page()
    assert f'data-evo-cancel="{rid}" data-evo-cancel-modo="antes_disparo"' in pre
    assert "Aguardando disparo" in pre and "Cancelar tentativa" in pre
    assert item()["cancelamento"] == "antes_disparo"
    assert 'id="evo-cancel-confirm" type="checkbox" name="confirmar" value="1" required' in pre
    assert 'id="evo-cancel-submit" disabled' in pre
    assert 'aria-describedby="evo-cancel-tip"' in pre
    # Flag off: no new actions; ledger stays unchanged.
    monkeypatch.delenv("MOODUO_WA_EVOLUTION_CHAT_CANCELAMENTO")
    assert f'data-evo-cancel="{rid}"' not in page()
    assert item()["cancelamento"] == ""
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_CANCELAMENTO", "1")
    # A currently-dispatched attempt is also legacy-safe: do not offer an enabled action.
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        claim = C._claim(env, cv, rid)
        assert claim
    blocked = page()
    assert f'data-evo-cancel="{rid}"' not in blocked
    assert f'id="evo-cancel-tip-{rid}"' in blocked and 'aria-disabled="true"' in blocked
    assert "Encerramento não comprovado" in blocked
    assert item()["cancelamento"] == "sem_prova"
    fields = {"chave": str(rid), "confirmar": "1", "modo": "encerrado_sem_confirmacao"}
    assert web_qa.post(action, data=fields, follow_redirects=False).status_code == 303
    assert item()["cancelamento"] == "sem_prova"
    # Only the actual worker's terminal proof enables the post-dispatch decision.
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        C._marcar_terminal(env, cv, rid, claim.token)
    post = page()
    assert f'data-evo-cancel="{rid}" data-evo-cancel-modo="encerrado_sem_confirmacao"' in post
    assert f'data-evo-review="{rid}"' in post
    assert "A mensagem anterior pode ter sido entregue." in post
    assert item()["cancelamento"] == "encerrado_sem_confirmacao"
    assert web_qa.post(action, data={**fields, "confirmar": "0"}, follow_redirects=False).status_code == 303
    assert item()["estado"] == "incerto"
    web_qa.sem_csrf_auto = True
    try:
        assert web_qa.post(action, data=fields, follow_redirects=False).status_code == 403
    finally:
        web_qa.sem_csrf_auto = False
    assert web_qa.post(action, data=fields, follow_redirects=False).status_code == 303
    result = item()
    assert result["estado"] == "resolvido_manual" and result["resolucao_motivo"] == "encerrado_sem_confirmacao"
    assert result["cancelamento"] == "" and result["recibo"] == ""
    assert "Encerrada sem confirmação" in page()
    assert f'data-evo-cancel="{rid}"' not in page() and f'data-evo-review="{rid}"' not in page()
    with db.pooled_env(user_id=uid, company_id=cid, company_ids=[cid]) as env:
        assert C.reservar(env, cv, outgoing_nonce, "Mensagem fictícia", consentimento=False) == (None, "resolvido_manual")
