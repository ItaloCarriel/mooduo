"""PostgreSQL fixture controls; no real HTTP, credentials, contacts or messages."""
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests.msg_helpers import como, usuario, voltar
from tests.test_evolution_chat_transport import DEST, ORIGIN, ROW, Response


def test_tenant_binding_consent_nonce_and_inbound(make_env, companies, monkeypatch):
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(companies["A"]))
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN", ORIGIN)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE", "pilot")
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    ident = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    monkeypatch.setattr(T, "verificar", lambda *_a, **_k: ident)
    with make_env("A", allowed="AB") as env:
        S.set_values(env, {"servicos.wa_provedor": "evolution", "servicos.wa_url": ORIGIN,
                           "servicos.wa_instancia": "pilot", "servicos.wa_chave": "mock"})
        admin = usuario(env, "evo.lab.admin", companies["A"], admin=True)
        common = usuario(env, "evo.lab.common", companies["A"])
        partner = env["core.parceiro"].create({"nome": "Cliente sintético", "company_id": companies["A"],
                                               "eh_cliente": True, "telefone": DEST, "telefone_2": "+1 415 555 0101"}).id
        other = env["core.parceiro"].create({"nome": "Outra empresa", "company_id": companies["B"],
                                             "eh_cliente": True, "telefone": DEST}).id
        e = como(env, common)
        with pytest.raises(C.ChatErro):
            C.vincular(e, confirmar=True)
        e = como(env, admin)
        account = C.vincular(e, confirmar=True)
        assert C.vincular(e, confirmar=True) == account
        with pytest.raises(C.ChatErro):
            C.iniciar(e, other)
        assert C.buscar_clientes(e, "Cliente sintético") == [{"id": str(partner), "nome": "Cliente sintético"}]
        assert C.buscar_clientes(e, "%_") == []
        with pytest.raises(C.ChatErro):
            C.telefones_cliente(e, other)
        options = C.telefones_cliente(e, partner)
        assert {x["campo"] for x in options} == {"telefone", "telefone_2"}
        with pytest.raises(C.ChatErro):
            C.iniciar(e, partner)
        with pytest.raises(C.ChatErro):
            C.iniciar(e, partner, "+14155550100")
        cv = C.iniciar(e, partner, "telefone")
        secondary = C.iniciar(e, partner, "telefone_2")
        assert secondary != cv
        assert C.ficha(e, secondary)["numero"] == "+14155550101"
        nonce = uuid4()
        with pytest.raises(C.ChatErro):
            C.reservar(e, cv, nonce, "hello", consentimento=False)
        rid, estado = C.reservar(e, cv, nonce, "hello", consentimento=True)
        assert estado == "incerto" and rid
        assert C.reservar(e, cv, nonce, "hello", consentimento=False) == (None, "incerto")
        with pytest.raises(C.ChatErro):
            C.reservar(e, cv, uuid4(), "hello", consentimento=True)
        with pytest.raises(C.ChatErro):
            C.reservar(e, cv, nonce, "different", consentimento=True)
        claim = C._claim(e, cv, rid)
        assert claim.number == DEST and C._claim(e, cv, rid) is None
        C._finalizar(e, rid, "aceito", "mock-send")
        assert C.reservar(e, cv, nonce, "hello", consentimento=False) == (None, "aceito")
        # Number is not required to belong to any partner and has its own consent.
        unknown = C.iniciar_numero(e, "+1 415 555 0100")
        assert C.iniciar_numero(e, "+14155550100") == unknown
        with pytest.raises(C.ChatErro):
            C.reservar(e, unknown, uuid4(), "manual", consentimento=False)
        unknown_rid, unknown_state = C.reservar(e, unknown, uuid4(), "manual", consentimento=True)
        assert unknown_rid and unknown_state == "incerto"
        unknown_claim = C._claim(e, unknown, unknown_rid)
        assert unknown_claim.number == "14155550100"
        C._finalizar(e, unknown_rid, "aceito", "mock-send-unknown")
        assert any(r[0] == unknown and r[2] is None for r in C.listar(e))
        secret = C.segredo_webhook(e)
        assert len(C.ler(e, cv)) == 1
        voltar(env)
        # A trusted inbound route will construct exactly this actor/company scope.
        from mooduo.orm import Environment
        incoming = Environment(env.conn, user_id=None, company_id=companies["A"], company_ids=[companies["A"]])
        incoming.apply_db_context()
        payload = {"event": "messages.upsert", "instance": "pilot", "sender": ROW["ownerJid"],
                   "data": {"messageType": "conversation", "messageTimestamp": int(datetime.now(timezone.utc).timestamp()), "key": {"fromMe": False, "id": "mock-in",
                            "remoteJid": "123456789012345@lid", "remoteJidAlt": DEST + "@s.whatsapp.net"},
                            "message": {"conversation": "Oi"}}}
        assert not C.receber(incoming, account, "0" * 64, payload)
        assert not C.receber(incoming, account, secret, {**payload, "instance": "other"})
        assert not C.receber(incoming, account, secret, {**payload, "data": {**payload["data"], "messageTimestamp": 1}})
        chave_msg = payload["data"]["key"]
        for bad in ({**chave_msg, "remoteJidAlt": None}, {**chave_msg, "remoteJid": "123@g.us"},
                    {**chave_msg, "remoteJid": "+14155550101@s.whatsapp.net"}):
            assert not C.receber(incoming, account, secret, {**payload, "data": {**payload["data"], "key": bad}})
        assert C.receber(incoming, account, secret, payload)
        assert C.receber(incoming, account, secret, payload)
        assert env.conn.execute("SELECT count(*) FROM wa_evo_item").fetchone()[0] == 3
        assert env.conn.execute("SELECT conversa_id FROM wa_evo_item WHERE direcao='entrada' AND chave='mock-in'").fetchone()[0] == cv
        # Same table rows cannot be read from the other company's scope.
        b = Environment(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]])
        b.apply_db_context()
        assert env.conn.execute("SELECT count(*) FROM wa_evo_item").fetchone()[0] == 0
        assert not C.receber(b, account, secret, payload)
