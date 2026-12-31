"""PostgreSQL fixture controls; no real HTTP, credentials, contacts or messages."""
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest

from mooduo.addons.mooduo_settings import models as S
from mooduo.addons.mooduo_whatsapp import evolution_chat as C
from mooduo.addons.mooduo_whatsapp import evolution_chat_transport as T
from tests.msg_helpers import como, usuario, voltar
from tests.test_evolution_chat_media import SILENCE, data, png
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
                                               "eh_cliente": True, "telefone": DEST, "telefone_2": "+1 415 555 0101", "foto": png()}).id
        other = env["core.parceiro"].create({"nome": "Outra empresa", "company_id": companies["B"],
                                             "eh_cliente": True, "telefone": DEST}).id
        e = como(env, common)
        with pytest.raises(C.ChatErro):
            C.vincular(e, confirmar=True)
        e = como(env, admin)
        account = C.vincular(e, confirmar=True)
        assert C.vincular(e, confirmar=True) == account
        with pytest.raises(C.ChatErro):
            C.registrar_autorizacoes(e, "+14155550111", confirmar=False)
        with pytest.raises(C.ChatErro):
            C.registrar_autorizacoes(e, "+14155550111\ninvalido", confirmar=True)
        with pytest.raises(C.ChatErro):
            C.registrar_autorizacoes(como(env, common), "+14155550111", confirmar=True)
        e.apply_db_context()
        assert C.registrar_autorizacoes(e, "+14155550111\n+14155550112", confirmar=True) == 2
        preautorizada = C.iniciar_numero(e, "+14155550111")
        assert C.ficha(e, preautorizada)["consentido"]
        teste, estado = C.reservar(e, preautorizada, uuid4(), "mensagem sintetica", consentimento=False)
        assert teste and estado == "incerto"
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
        assert C.foto_cadastro(e, secondary) == ("image/png", png())
        assert C.ficha(e, secondary)["foto"] == f"/chat/evolution/{secondary}/foto"
        with pytest.raises(C.ChatErro):
            C.foto_cadastro(como(env, common), cv)
        e.apply_db_context()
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
                   "data": {"messageType": "conversation", "pushName": "Nome do WhatsApp", "messageTimestamp": int(datetime.now(timezone.utc).timestamp()), "key": {"fromMe": False, "id": "mock-in",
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
        assert env.conn.execute("SELECT count(*) FROM wa_evo_item WHERE corpo <> 'mensagem sintetica'").fetchone()[0] == 3
        assert env.conn.execute("SELECT conversa_id FROM wa_evo_item WHERE direcao='entrada' AND chave='mock-in'").fetchone()[0] == cv
        e.apply_db_context()
        assert C.ficha(e, cv)["nome"] == "Cliente sintético"
        assert C.foto_cadastro(e, cv) == ("image/png", png())
        # The linked customer name/photo disappear when the contact number is no longer eligible.
        e["core.parceiro"].browse(partner).write({"telefone": "+14155550199"})
        assert C.ficha(e, cv)["nome"] == "Nome do WhatsApp" and not C.ficha(e, cv)["foto"]
        with pytest.raises(C.ChatErro):
            C.foto_cadastro(e, cv)
        # Same table rows cannot be read from the other company's scope.
        b = Environment(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]])
        b.apply_db_context()
        assert env.conn.execute("SELECT count(*) FROM wa_evo_item").fetchone()[0] == 0
        assert not C.receber(b, account, secret, payload)


def test_echo_externo_corrida_ack_ordenacao_e_isolamento(make_env, companies, monkeypatch):
    from mooduo.orm import Environment

    cid = companies["A"]
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(cid))
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN", ORIGIN)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE", "pilot")
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    ident = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    monkeypatch.setattr(T, "verificar", lambda *_a, **_k: ident)
    with make_env("A", allowed="AB") as env:
        S.set_values(env, {"servicos.wa_provedor": "evolution", "servicos.wa_url": ORIGIN,
                           "servicos.wa_instancia": "pilot", "servicos.wa_chave": "mock"})
        admin = usuario(env, "evo.echo.admin", cid, admin=True)
        comum = usuario(env, "evo.echo.normal", cid)
        e = como(env, admin)
        aid = C.vincular(e, confirmar=True)
        # Only a synthetic fixture: allow delayed delivery inside the validated binding window.
        env.conn.execute("UPDATE wa_evo_conta SET vinculado_em=now()-interval '10 minutes' WHERE id=%s", (aid,))
        cv = C.iniciar_numero(e, DEST)
        secret = C.segredo_webhook(e)
        now = int(datetime.now(timezone.utc).timestamp())

        def evento(mid, corpo, ts, numero=DEST, *, from_me=True):
            return {"event": "messages.upsert", "instance": "pilot", "sender": ROW["ownerJid"],
                    "data": {"messageType": "conversation", "messageTimestamp": ts,
                             "key": {"fromMe": from_me, "id": mid, "remoteJid": numero + "@s.whatsapp.net"},
                             "message": {"conversation": corpo}}}

        def receber(payload, supplied=secret):
            incoming = Environment(env.conn, user_id=None, company_id=cid, company_ids=[cid])
            incoming.apply_db_context()
            try:
                return C.receber(incoming, aid, supplied, payload)
            finally:
                e.apply_db_context()

        rid, _ = C.reservar(e, cv, uuid4(), "ACK primeiro", consentimento=True)
        assert C._claim(e, cv, rid)
        C._finalizar(e, rid, "aceito", "ack-first")
        assert receber(evento("ack-first", "ACK primeiro", now))
        assert receber(evento("ack-first", "ACK primeiro", now))
        assert env.conn.execute("SELECT count(*) FROM wa_evo_item WHERE id_externo='ack-first'").fetchone()[0] == 1

        rid, _ = C.reservar(e, cv, uuid4(), "mesmo texto", consentimento=False)
        assert C._claim(e, cv, rid)
        assert receber(evento("echo-first", "mesmo texto", now + 1))
        assert receber(evento("external-distinct", "mesmo texto", now + 2))
        assert not C.ficha(e, cv)["bloqueado"]
        assert len([m for m in C.ficha(e, cv)["mensagens"] if m["corpo"] == "mesmo texto"]) == 3
        C._finalizar(e, rid, "aceito", "echo-first")
        assert receber(evento("echo-first", "mesmo texto", now + 1))
        same = [m for m in C.ficha(e, cv)["mensagens"] if m["corpo"] == "mesmo texto"]
        assert len(same) == 2 and {m["origem"] for m in same} == {"mooduo", "whatsapp"}
        assert {m["estado"] for m in same} == {"aceito", ""}
        assert not C.ficha(e, cv)["bloqueado"]
        assert env.conn.execute("SELECT count(*) FROM wa_evo_item WHERE id_externo='echo-first'").fetchone()[0] == 2
        external = env.conn.execute(
            "SELECT autor,envio_estado,disparada_em FROM wa_evo_item WHERE direcao='saida_externa'"
        ).fetchall()
        assert external == [(None, None, None), (None, None, None)]

        # A truly distinct event with the same body and near timestamp is not evidence of the uncertain dispatch.
        uncertain, _ = C.reservar(e, cv, uuid4(), "incerto independente", consentimento=False)
        assert C._claim(e, cv, uncertain)
        assert receber(evento("not-ack", "incerto independente", now + 3))
        assert env.conn.execute("SELECT envio_estado,id_externo FROM wa_evo_item WHERE id=%s",
                                (uncertain,)).fetchone() == ("incerto", None)
        assert not C.ficha(e, cv)["bloqueado"]

        # Provider event time, not arrival order, determines chronology and preview.
        latest = evento("late", "mais recente", now + 120)
        delayed = evento("delayed", "mais antiga", now - 30)
        assert receber(latest) and receber(delayed)
        timeline = C.ficha(e, cv)["mensagens"]
        dates = [m["quando"] for m in timeline]
        assert dates == sorted(dates)
        assert timeline[0]["corpo"] == "mais antiga" and timeline[-1]["corpo"] == "mais recente"
        assert C.resumo(e)["conversas"][0]["previa"] == "mais recente"
        assert timeline[-1]["direcao"] == "saida" and timeline[-1]["estado"] == ""

        # No inferred BR ninth-digit alias: exact numbers remain distinct conversations.
        alternate = DEST[:4] + DEST[5:]
        assert alternate != DEST
        assert not receber(evento("ack-first", "conflito", now, alternate))
        assert receber(evento("another-number", "outro número", now + 121, alternate))
        rows = C.resumo(e)["conversas"]
        assert {c["numero"] for c in rows} == {"+" + DEST, "+" + alternate}
        assert all(m["corpo"] != "outro número" for m in C.ficha(e, cv)["mensagens"])
        assert not receber(evento("auth-bad", "não salvar", now), "0" * 64)
        assert not receber(evento("old", "não salvar", 1))
        assert not receber(evento("invalid", "não salvar", now, from_me=1))
        bad = evento("bad-lid", "não salvar", now)
        bad["data"]["key"]["remoteJid"] = "123456789012345@lid"
        assert not receber(bad)
        assert not receber({**evento("bad-owner", "não salvar", now), "sender": DEST + "@s.whatsapp.net"})

        with pytest.raises(C.ChatErro):
            C.ficha(como(env, comum), cv)


        # Inbound names are authenticated message data, never own phone pushName or replay.
        named = evento("named", "nome", now + 122, from_me=False)
        named["data"]["pushName"] = "  Joana   de Teste  "
        assert receber(named)
        assert C.ficha(e, cv)["nome"] == "Joana de Teste"
        impostor = evento("own-name", "enviado", now + 123)
        impostor["data"]["pushName"] = "Conta própria"
        assert receber(impostor)
        assert C.ficha(e, cv)["nome"] == "Joana de Teste"
        # Duplicates and late messages do not replace the newer observed name.
        named["data"]["pushName"] = "replay"
        assert receber(named)
        stale = evento("old-name", "antigo", now + 120, from_me=False)
        stale["data"]["pushName"] = "Nome antigo"
        assert receber(stale)
        assert C.ficha(e, cv)["nome"] == "Joana de Teste"
        assert C.resumo(e, "Joana")["conversas"][0]["id"] == str(cv)
        with pytest.raises(C.ChatErro):
            C.foto_cadastro(e, cv)

        # Upgrade only an exact placeholder, never replace valid bytes; test the same account lock/quota.
        monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_MEDIA", "1")
        def evento_midia(mid, fixture, from_me=False):
            event = evento(mid, "sintético", now + 122, from_me=from_me)
            event["data"].update(fixture)
            return event

        assert receber(evento_midia("image", data()))
        assert receber(evento_midia("image", data(raw=png())))
        assert receber(evento_midia("image", data(raw=png(255))))
        assert receber(evento_midia("audio", data("audioMessage", SILENCE, "audio/ogg"), True))
        attachments = [m for m in C.ficha(e, cv)["mensagens"] if m["midia"]]
        assert len(attachments) == 2
        pic = next(m for m in attachments if m["midia"]["tipo"] == "imagem")
        audio = next(m for m in attachments if m["midia"]["tipo"] == "audio")
        assert C.arquivo_midia(e, cv, UUID(pic["id"])) == ("image/png", png(), "imagem")
        assert C.arquivo_midia(e, cv, UUID(audio["id"])) == ("audio/ogg", SILENCE, "audio")
        with pytest.raises(C.ChatErro):
            C.arquivo_midia(e, uuid4(), UUID(pic["id"]))
        with pytest.raises(C.ChatErro):
            C.arquivo_midia(como(env, comum), cv, UUID(pic["id"]))
        e.apply_db_context()
        monkeypatch.setattr(C.media, "MAX_ACCOUNT", 1)
        assert receber(evento_midia("quota", data(raw=png())))
        assert sum(m["midia"]["estado"] == "indisponivel"
                   for m in C.ficha(e, cv)["mensagens"] if m["midia"]) == 1

        b = Environment(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]])
        b.apply_db_context()
        assert env.conn.execute("SELECT count(*) FROM wa_evo_item WHERE direcao='saida_externa'").fetchone()[0] == 0
        assert not C.receber(b, aid, secret, latest)
        assert env.conn.execute("SELECT count(*) FROM wa_evo_media").fetchone()[0] == 0


def test_manual_review_requires_committed_terminal_scope_and_never_reclaims(make_env, companies, monkeypatch):
    from mooduo.orm import Environment

    cid = companies["A"]
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_COMPANY", str(cid))
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_ORIGIN", ORIGIN)
    monkeypatch.setenv("MOODUO_WA_EVOLUTION_CHAT_INSTANCE", "pilot")
    monkeypatch.setenv("MOODUO_WHATSAPP_ENVIO_REAL", "1")
    identity = T.verificar(ORIGIN, "mock", "pilot", abrir=lambda *_a, **_k: Response([ROW]))
    monkeypatch.setattr(T, "verificar", lambda *_a, **_k: identity)
    with make_env("A", allowed="AB") as env:
        S.set_values(env, {"servicos.wa_provedor": "evolution", "servicos.wa_url": ORIGIN,
                           "servicos.wa_instancia": "pilot", "servicos.wa_chave": "mock"})
        admin = usuario(env, "evo.review.admin", cid, admin=True)
        normal = usuario(env, "evo.review.normal", cid)
        e = como(env, admin)
        aid = C.vincular(e, confirmar=True)
        cv = C.iniciar_numero(e, DEST)
        nonce = uuid4()
        rid, _ = C.reservar(e, cv, nonce, "incerto sintético", consentimento=True)
        claim = C._claim(e, cv, rid)
        assert claim and C._claim(e, cv, rid) is None
        assert not C.ficha(e, cv)["mensagens"][0]["conferencia"]
        with pytest.raises(C.ChatErro, match="encerramento"):
            C.registrar_conferencia(e, cv, rid, rid, confirmar=True)
        with pytest.raises(Exception, match="prova terminal"), env.conn.transaction():
            env.conn.execute(
                """INSERT INTO wa_evo_resolucao_manual
                   (item_id,company_id,conta_id,conversa_id,autor,nonce,dispatch_token,motivo)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,'destinatario_confirmou')""",
                (rid, cid, aid, cv, admin, rid, claim.token))
        with pytest.raises(C.ChatErro):
            C._marcar_terminal(e, cv, rid, uuid4())
        with pytest.raises(C.ChatErro):
            C.reservar(e, cv, uuid4(), "incerto sintético", consentimento=False)
        C._marcar_terminal(e, cv, rid, claim.token)
        assert C.ficha(e, cv)["mensagens"][0]["conferencia"]
        with pytest.raises(C.ChatErro):
            C.registrar_conferencia(e, cv, rid, rid, confirmar=False)
        with pytest.raises(C.ChatErro):
            C.registrar_conferencia(e, cv, rid, uuid4(), confirmar=True)
        with pytest.raises(C.ChatErro):
            C.registrar_conferencia(e, uuid4(), rid, rid, confirmar=True)
        with pytest.raises(C.ChatErro):
            C.registrar_conferencia(como(env, normal), cv, rid, rid, confirmar=True)
        e.apply_db_context()
        assert C.registrar_conferencia(e, cv, rid, rid, confirmar=True)
        assert not C.registrar_conferencia(e, cv, rid, rid, confirmar=True)
        assert env.conn.execute("SELECT envio_estado,id_externo FROM wa_evo_item WHERE id=%s",
                                (rid,)).fetchone() == ("incerto", None)
        assert env.conn.execute("SELECT autor,dispatch_token,motivo FROM wa_evo_resolucao_manual WHERE item_id=%s",
                                (rid,)).fetchone() == (admin, claim.token, "destinatario_confirmou")
        ficha = C.ficha(e, cv)
        assert not ficha["bloqueado"] and ficha["mensagens"][0]["estado"] == "resolvido_manual"
        assert not ficha["mensagens"][0]["conferencia"]
        assert C.reservar(e, cv, nonce, "incerto sintético", consentimento=False) == (None, "resolvido_manual")
        assert C._claim(e, cv, rid) is None
        fresh, _ = C.reservar(e, cv, uuid4(), "apenas nova", consentimento=False)
        assert fresh and fresh != rid
        # Late exact ACK may prevail, but the operator's attestation remains immutable.
        C._finalizar(e, rid, "aceito", "late-ack-review")
        assert env.conn.execute("SELECT count(*) FROM wa_evo_resolucao_manual WHERE item_id=%s", (rid,)).fetchone()[0] == 1
        assert next(m for m in C.ficha(e, cv)["mensagens"] if m["id"] == str(rid))["estado"] == "aceito"
        with pytest.raises(Exception, match="imutável"), env.conn.transaction():
            env.conn.execute("UPDATE wa_evo_resolucao_manual SET motivo='destinatario_confirmou' WHERE item_id=%s", (rid,))
        with pytest.raises(Exception, match="imutável"), env.conn.transaction():
            env.conn.execute("DELETE FROM wa_evo_resolucao_manual WHERE item_id=%s", (rid,))
        # Legacy row: deliberately no dispatch token, even if timestamp is old.
        legacy_cv = C.iniciar_numero(e, "+14155550100")
        legacy, _ = C.reservar(e, legacy_cv, uuid4(), "anterior", consentimento=True)
        env.conn.execute("UPDATE wa_evo_item SET disparada_em=now()-interval '1 day' WHERE id=%s", (legacy,))
        assert C._claim(e, legacy_cv, legacy) is None
        with pytest.raises(C.ChatErro, match="encerramento"):
            C.registrar_conferencia(e, legacy_cv, legacy, legacy, confirmar=True)
        assert not C.ficha(e, legacy_cv)["bloqueado"]
        with pytest.raises(C.ChatErro):
            C.reservar(e, legacy_cv, uuid4(), "anterior", consentimento=False)
        next_rid, _ = C.reservar(e, legacy_cv, uuid4(), "nova independente", consentimento=False)
        assert next_rid != legacy
        assert env.conn.execute("SELECT envio_estado,id_externo FROM wa_evo_item WHERE id=%s",
                                (legacy,)).fetchone() == ("incerto", None)
        b = Environment(env.conn, user_id=None, company_id=companies["B"], company_ids=[companies["B"]])
        b.apply_db_context()
        assert env.conn.execute("SELECT count(*) FROM wa_evo_resolucao_manual").fetchone()[0] == 0
        assert env.conn.execute("SELECT count(*) FROM wa_evo_item WHERE conta_id=%s", (aid,)).fetchone()[0] == 0
