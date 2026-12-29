-- Cancel before the claim, or abandon after verifiable terminality.
-- Neither operation erases the attempt, and post-dispatch abandonment says nothing about delivery.
ALTER TABLE wa_evo_resolucao_manual DROP CONSTRAINT wa_evo_resolucao_manual_motivo_check;
ALTER TABLE wa_evo_resolucao_manual ADD CONSTRAINT wa_evo_resolucao_manual_motivo_check
 CHECK (motivo IN ('destinatario_confirmou','encerrado_sem_confirmacao'));

CREATE TABLE wa_evo_cancelamento (
 item_id uuid PRIMARY KEY,
 company_id uuid NOT NULL,
 conta_id uuid NOT NULL,
 conversa_id uuid NOT NULL,
 autor uuid NOT NULL REFERENCES core_user(id),
 nonce uuid NOT NULL CHECK(nonce=item_id),
 motivo text NOT NULL CHECK(motivo='antes_disparo'),
 registrada_em timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(company_id,conta_id,conversa_id,item_id)
   REFERENCES wa_evo_item(company_id,conta_id,conversa_id,id),
 UNIQUE(company_id,conta_id,nonce)
);
ALTER TABLE wa_evo_cancelamento ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evo_cancelamento FORCE ROW LEVEL SECURITY;
CREATE POLICY wa_evo_cancelamento_empresa ON wa_evo_cancelamento
 USING(company_id=ANY(mooduo_allowed_companies()))
 WITH CHECK(company_id=ANY(mooduo_allowed_companies()));

-- The transition and audit row commit atomically. The row UPDATE contends with
-- claim's UPDATE; if either side wins, the opposite predicate becomes false.
-- Only the pre-claim case can truthfully say not sent. Never write a terminal time.
CREATE FUNCTION wa_evo_cancelamento_verificar() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 UPDATE wa_evo_item SET envio_estado='nao_enviado'
   WHERE company_id=NEW.company_id AND conta_id=NEW.conta_id
     AND conversa_id=NEW.conversa_id AND id=NEW.item_id AND direcao='saida'
     AND envio_estado='incerto' AND id_externo IS NULL AND disparada_em IS NULL
     AND dispatch_token IS NULL AND dispatch_terminado_em IS NULL;
 IF NOT FOUND THEN RAISE EXCEPTION 'Tentativa ja disparada ou indisponivel'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER wa_evo_cancelamento_prova BEFORE INSERT ON wa_evo_cancelamento
 FOR EACH ROW EXECUTE FUNCTION wa_evo_cancelamento_verificar();
CREATE TRIGGER wa_evo_cancelamento_imutavel BEFORE UPDATE OR DELETE OR TRUNCATE ON wa_evo_cancelamento
 FOR EACH STATEMENT EXECUTE FUNCTION wa_evo_resolucao_imutavel();
