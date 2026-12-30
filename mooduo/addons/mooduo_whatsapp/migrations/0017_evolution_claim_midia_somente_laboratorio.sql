-- Experimental typed claim/ACK for TEST DATABASES ONLY. No dispatcher or route.
-- 0016 remains unchanged: the legacy dispatch fields are physically forbidden.
ALTER TABLE wa_evo_item
 ADD COLUMN midia_reserva_xid xid8,
 ADD COLUMN midia_token uuid,
 ADD COLUMN midia_claim_xid xid8,
 ADD COLUMN midia_claim_em timestamptz,
 ADD COLUMN midia_terminal_em timestamptz,
 ADD COLUMN midia_ack_id text;
ALTER TABLE wa_evo_item
 ADD CONSTRAINT wa_evo_midia_lab_state CHECK (
  (tipo_saida<>'texto' OR (midia_reserva_xid IS NULL AND midia_token IS NULL
   AND midia_claim_xid IS NULL AND midia_claim_em IS NULL AND midia_terminal_em IS NULL AND midia_ack_id IS NULL))
  AND ((midia_token IS NULL)=(midia_claim_xid IS NULL))
  AND ((midia_token IS NULL)=(midia_claim_em IS NULL))
  AND (midia_token IS NULL OR (
    tipo_saida<>'texto' AND midia_reserva_xid IS NOT NULL
    AND midia_reserva_xid<>midia_claim_xid AND envio_estado='incerto'
  ))
  AND (midia_terminal_em IS NULL OR (midia_token IS NOT NULL AND midia_terminal_em>=midia_claim_em))
  AND (midia_ack_id IS NULL OR (
   midia_terminal_em IS NOT NULL AND length(midia_ack_id) BETWEEN 1 AND 256
   AND midia_ack_id COLLATE "C" !~ '[^A-Za-z0-9_-]'
  ))
 );
CREATE UNIQUE INDEX wa_evo_midia_lab_token_unique ON wa_evo_item(midia_token) WHERE midia_token IS NOT NULL;
-- The provider's message ID is shared by text and attachment acceptance within
-- the exact account; still allows a separately authenticated external echo.
CREATE UNIQUE INDEX wa_evo_midia_lab_provider_id
 ON wa_evo_item(company_id,conta_id,(coalesce(id_externo,midia_ack_id)))
 WHERE direcao='saida' AND coalesce(id_externo,midia_ack_id) IS NOT NULL;

CREATE FUNCTION wa_evo_midia_lab_reserva_xid() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.midia_token IS NOT NULL OR NEW.midia_claim_xid IS NOT NULL OR NEW.midia_claim_em IS NOT NULL
    OR NEW.midia_terminal_em IS NOT NULL OR NEW.midia_ack_id IS NOT NULL OR NEW.midia_reserva_xid IS NOT NULL
 THEN RAISE EXCEPTION 'Insercao de claim/ACK de midia proibida'; END IF;
 IF NEW.tipo_saida<>'texto' THEN
  NEW.midia_reserva_xid:=pg_current_xact_id();
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER wa_evo_midia_lab_reserva_xid BEFORE INSERT ON wa_evo_item
 FOR EACH ROW EXECUTE FUNCTION wa_evo_midia_lab_reserva_xid();

CREATE FUNCTION wa_evo_midia_lab_transicao() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF ROW(OLD.midia_reserva_xid,OLD.midia_token,OLD.midia_claim_xid,OLD.midia_claim_em,
        OLD.midia_terminal_em,OLD.midia_ack_id) IS NOT DISTINCT FROM
    ROW(NEW.midia_reserva_xid,NEW.midia_token,NEW.midia_claim_xid,NEW.midia_claim_em,
        NEW.midia_terminal_em,NEW.midia_ack_id)
 THEN RETURN NEW; END IF;
 IF current_database() NOT LIKE 'mooduo_test%' OR
    current_setting('mooduo.evo_midia_claim_lab',true) IS DISTINCT FROM '1'
 THEN RAISE EXCEPTION 'Claim de midia restrito ao laboratorio'; END IF;
 IF OLD.tipo_saida='texto' OR OLD.midia_reserva_xid IS NULL
    OR OLD.midia_reserva_xid IS DISTINCT FROM NEW.midia_reserva_xid
 THEN RAISE EXCEPTION 'Reserva de midia nao confirmada'; END IF;
 IF OLD.midia_token IS NULL THEN
  -- The reservation must have committed in a prior transaction. No fabricated
  -- claim XID, terminal/ACK jump, or cancelled-state resurrection.
  IF OLD.midia_reserva_xid=pg_current_xact_id() OR OLD.envio_estado<>'incerto'
     OR NEW.midia_token IS NULL OR NEW.midia_claim_em IS NULL OR NEW.midia_claim_xid IS NOT NULL
     OR NEW.midia_terminal_em IS NOT NULL OR NEW.midia_ack_id IS NOT NULL
     OR NEW.envio_estado<>'incerto'
  THEN RAISE EXCEPTION 'Claim exige reserva comitada sem despacho'; END IF;
  NEW.midia_claim_xid:=pg_current_xact_id();
  NEW.midia_claim_em:=clock_timestamp();
 ELSE
  IF OLD.midia_claim_xid=pg_current_xact_id() OR OLD.midia_token IS DISTINCT FROM NEW.midia_token
     OR OLD.midia_claim_xid IS DISTINCT FROM NEW.midia_claim_xid
     OR OLD.midia_claim_em IS DISTINCT FROM NEW.midia_claim_em
     OR OLD.midia_terminal_em IS NOT NULL OR NEW.midia_terminal_em IS NULL
     OR NEW.envio_estado<>'incerto'
  THEN RAISE EXCEPTION 'Claim/encerramento imutavel ou sem commit'; END IF;
  NEW.midia_terminal_em:=clock_timestamp();
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER wa_evo_midia_lab_transicao
 BEFORE UPDATE OF midia_reserva_xid,midia_token,midia_claim_xid,midia_claim_em,midia_terminal_em,midia_ack_id
 ON wa_evo_item FOR EACH ROW EXECUTE FUNCTION wa_evo_midia_lab_transicao();
