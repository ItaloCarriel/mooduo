-- Terminal evidence is prospective. Existing rows retain NULL token and terminal timestamp.
ALTER TABLE wa_evo_item
 ADD COLUMN dispatch_token uuid,
 ADD COLUMN dispatch_terminado_em timestamptz,
 ADD CONSTRAINT wa_evo_item_dispatch_token_unique UNIQUE (dispatch_token),
 ADD CONSTRAINT wa_evo_item_dispatch_proof CHECK (
   (dispatch_token IS NULL AND dispatch_terminado_em IS NULL)
   OR (direcao='saida' AND dispatch_token IS NOT NULL AND disparada_em IS NOT NULL
       AND (dispatch_terminado_em IS NULL OR dispatch_terminado_em >= disparada_em))
 ),
 ADD CONSTRAINT wa_evo_item_dispatch_scope_unique UNIQUE (company_id,conta_id,conversa_id,id,dispatch_token);

CREATE TABLE wa_evo_resolucao_manual (
 item_id uuid PRIMARY KEY,
 company_id uuid NOT NULL,
 conta_id uuid NOT NULL,
 conversa_id uuid NOT NULL,
 autor uuid NOT NULL REFERENCES core_user(id),
 nonce uuid NOT NULL CHECK (nonce=item_id),
 dispatch_token uuid NOT NULL,
 motivo text NOT NULL CHECK (motivo='destinatario_confirmou'),
 registrada_em timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(company_id,conta_id,conversa_id,item_id,dispatch_token)
   REFERENCES wa_evo_item(company_id,conta_id,conversa_id,id,dispatch_token),
 UNIQUE(company_id,conta_id,nonce)
);
ALTER TABLE wa_evo_resolucao_manual ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evo_resolucao_manual FORCE ROW LEVEL SECURITY;
CREATE POLICY wa_evo_resolucao_manual_empresa ON wa_evo_resolucao_manual
 USING(company_id=ANY(mooduo_allowed_companies()))
 WITH CHECK(company_id=ANY(mooduo_allowed_companies()));

-- Require terminal proof on insert as a second boundary, even if service code changes.
CREATE FUNCTION wa_evo_resolucao_verificar() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM wa_evo_item i
   WHERE i.company_id=NEW.company_id AND i.conta_id=NEW.conta_id AND i.conversa_id=NEW.conversa_id
     AND i.id=NEW.item_id AND i.dispatch_token=NEW.dispatch_token AND i.direcao='saida'
     AND i.envio_estado='incerto' AND i.id_externo IS NULL
     AND i.disparada_em IS NOT NULL AND i.dispatch_terminado_em IS NOT NULL)
 THEN RAISE EXCEPTION 'Tentativa sem prova terminal'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER wa_evo_resolucao_prova BEFORE INSERT ON wa_evo_resolucao_manual
 FOR EACH ROW EXECUTE FUNCTION wa_evo_resolucao_verificar();
CREATE FUNCTION wa_evo_resolucao_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'Registro de conferência imutável'; END; $$;
CREATE TRIGGER wa_evo_resolucao_imutavel BEFORE UPDATE OR DELETE OR TRUNCATE ON wa_evo_resolucao_manual
 FOR EACH STATEMENT EXECUTE FUNCTION wa_evo_resolucao_imutavel();
