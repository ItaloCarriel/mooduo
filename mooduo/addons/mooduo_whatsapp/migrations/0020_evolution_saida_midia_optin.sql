-- Production-capable but default-off. No row is seeded and no activation endpoint.
-- Exact company/account/identity authorization requires a separately reviewed deployment.
ALTER TABLE wa_evo_item ADD COLUMN midia_fonte text NOT NULL DEFAULT 'laboratorio'
 CHECK (midia_fonte IN ('laboratorio','provider') AND (midia_fonte='laboratorio' OR tipo_saida<>'texto'));
CREATE TABLE wa_evo_midia_autorizacao (
 company_id uuid NOT NULL, conta_id uuid NOT NULL, conta_ref text NOT NULL,
 ativo boolean NOT NULL DEFAULT false, revisado_em timestamptz NOT NULL,
 PRIMARY KEY(company_id,conta_id),
 FOREIGN KEY(company_id,conta_id) REFERENCES wa_evo_conta(company_id,id),
 CHECK (length(conta_ref)=64 AND conta_ref COLLATE "C" !~ '[^0-9a-f]')
);
ALTER TABLE wa_evo_midia_autorizacao ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evo_midia_autorizacao FORCE ROW LEVEL SECURITY;
CREATE POLICY wa_evo_midia_autorizacao_empresa ON wa_evo_midia_autorizacao
 USING(company_id=ANY(mooduo_allowed_companies()) AND company_id::text=current_setting('mooduo.evo_saida_empresa',true))
 WITH CHECK(company_id=ANY(mooduo_allowed_companies()) AND company_id::text=current_setting('mooduo.evo_saida_empresa',true));
CREATE FUNCTION wa_evo_midia_real_liberada(cid uuid,aid uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS(SELECT 1 FROM wa_evo_midia_autorizacao p JOIN wa_evo_conta a
 ON a.company_id=p.company_id AND a.id=p.conta_id AND a.conta_ref=p.conta_ref
 WHERE p.company_id=cid AND p.conta_id=aid AND p.ativo AND a.ativo)
$$;
CREATE FUNCTION wa_evo_midia_fonte_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='UPDATE' THEN
  IF OLD.midia_fonte IS DISTINCT FROM NEW.midia_fonte THEN
   RAISE EXCEPTION 'Proveniencia imutavel';
  END IF;
 ELSIF NEW.midia_fonte='provider' AND (
  current_setting('mooduo.evo_midia_real',true) IS DISTINCT FROM '1'
  OR NOT wa_evo_midia_real_liberada(NEW.company_id,NEW.conta_id)) THEN
  RAISE EXCEPTION 'Reserva de midia real nao autorizada';
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER wa_evo_midia_fonte_guard BEFORE INSERT OR UPDATE OF midia_fonte
 ON wa_evo_item FOR EACH ROW EXECUTE FUNCTION wa_evo_midia_fonte_guard();

CREATE OR REPLACE FUNCTION wa_evo_midia_lab_transicao() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF ROW(OLD.midia_reserva_xid,OLD.midia_token,OLD.midia_claim_xid,OLD.midia_claim_em,
        OLD.midia_terminal_em,OLD.midia_ack_id) IS NOT DISTINCT FROM
    ROW(NEW.midia_reserva_xid,NEW.midia_token,NEW.midia_claim_xid,NEW.midia_claim_em,
        NEW.midia_terminal_em,NEW.midia_ack_id)
 THEN RETURN NEW; END IF;
 IF OLD.midia_fonte='laboratorio' THEN
  IF current_database() NOT LIKE 'mooduo_test%' OR
     current_setting('mooduo.evo_midia_claim_lab',true) IS DISTINCT FROM '1'
  THEN RAISE EXCEPTION 'Claim de midia restrito ao laboratorio'; END IF;
 ELSE
  IF current_setting('mooduo.evo_midia_real',true) IS DISTINCT FROM '1'
     OR OLD.company_id::text IS DISTINCT FROM current_setting('mooduo.evo_saida_empresa',true)
     OR (OLD.midia_token IS NULL AND NOT wa_evo_midia_real_liberada(OLD.company_id,OLD.conta_id))
  THEN RAISE EXCEPTION 'Claim de midia real nao autorizado'; END IF;
 END IF;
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

-- No legacy field or index changes. Laboratory ACK cannot become provider ACK.

-- A real ended call without ACK is not non-delivery. An explicit audited
-- abandonment allows subsequent sends, never retrying the prior item.
CREATE TABLE wa_evo_midia_resolucao (
 item_id uuid PRIMARY KEY, company_id uuid NOT NULL, conta_id uuid NOT NULL, conversa_id uuid NOT NULL,
 autor uuid NOT NULL REFERENCES core_user(id), nonce uuid NOT NULL CHECK(nonce=item_id),
 dispatch_token uuid NOT NULL, motivo text NOT NULL CHECK(motivo='encerrado_sem_confirmacao'),
 registrada_em timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(company_id,conta_id,conversa_id,item_id)
 REFERENCES wa_evo_item(company_id,conta_id,conversa_id,id)
);
ALTER TABLE wa_evo_midia_resolucao ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evo_midia_resolucao FORCE ROW LEVEL SECURITY;
CREATE POLICY wa_evo_midia_resolucao_empresa ON wa_evo_midia_resolucao
 USING(company_id=ANY(mooduo_allowed_companies()))
 WITH CHECK(company_id=ANY(mooduo_allowed_companies()));
CREATE FUNCTION wa_evo_midia_resolucao_verificar() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM wa_evo_item i WHERE i.company_id=NEW.company_id AND i.conta_id=NEW.conta_id
    AND i.conversa_id=NEW.conversa_id AND i.id=NEW.item_id AND i.midia_fonte='provider'
    AND i.midia_token=NEW.dispatch_token AND i.midia_terminal_em IS NOT NULL
    AND i.midia_ack_id IS NULL AND i.envio_estado='incerto') THEN
  RAISE EXCEPTION 'Tentativa de midia sem prova terminal';
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER wa_evo_midia_resolucao_prova BEFORE INSERT ON wa_evo_midia_resolucao
 FOR EACH ROW EXECUTE FUNCTION wa_evo_midia_resolucao_verificar();
CREATE TRIGGER wa_evo_midia_resolucao_imutavel BEFORE UPDATE OR DELETE OR TRUNCATE ON wa_evo_midia_resolucao
 FOR EACH STATEMENT EXECUTE FUNCTION wa_evo_resolucao_imutavel();
CREATE FUNCTION wa_evo_resolucao_efetiva() RETURNS TABLE(
 item_id uuid,company_id uuid,conta_id uuid,conversa_id uuid,autor uuid,nonce uuid,dispatch_token uuid,
 motivo text,registrada_em timestamptz) LANGUAGE sql STABLE AS $$
 SELECT r.item_id,r.company_id,r.conta_id,r.conversa_id,r.autor,r.nonce,r.dispatch_token,r.motivo,r.registrada_em
 FROM wa_evo_resolucao_manual r
 UNION ALL
 SELECT r.item_id,r.company_id,r.conta_id,r.conversa_id,r.autor,r.nonce,r.dispatch_token,r.motivo,r.registrada_em
 FROM wa_evo_midia_resolucao r
$$;
