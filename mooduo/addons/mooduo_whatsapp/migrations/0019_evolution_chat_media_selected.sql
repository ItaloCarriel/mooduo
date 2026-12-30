-- Original authenticated proof only. No migration/backfill of old placeholders.
-- A user may explicitly request one item after the initial recovery window.
CREATE TABLE wa_evo_media_selected (
 item_id uuid PRIMARY KEY,
 company_id uuid NOT NULL,
 conta_id uuid NOT NULL,
 conversa_id uuid NOT NULL,
 nonce uuid NOT NULL UNIQUE,
 estado text NOT NULL DEFAULT 'evidencia'
   CHECK(estado IN ('evidencia','pendente','reservado','recuperado','recusado')),
 capturado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
 expira_em timestamptz NOT NULL,
 sha256 bytea,
 tamanho integer,
 mime text,
 vinculo_sha256 bytea,
 solicitado_por uuid REFERENCES core_user(id),
 solicitado_em timestamptz,
 reservado_em timestamptz,
 lease_ate timestamptz,
 token uuid,
 finalizado_em timestamptz,
 FOREIGN KEY(company_id,conta_id,conversa_id,item_id)
   REFERENCES wa_evo_item(company_id,conta_id,conversa_id,id) ON DELETE CASCADE,
 CHECK(expira_em>capturado_em AND expira_em<=capturado_em+interval '48 hours'),
 CHECK((estado IN ('recuperado','recusado') AND sha256 IS NULL AND tamanho IS NULL
          AND mime IS NULL AND vinculo_sha256 IS NULL AND finalizado_em IS NOT NULL)
       OR (estado NOT IN ('recuperado','recusado') AND sha256 IS NOT NULL AND octet_length(sha256)=32
          AND tamanho IS NOT NULL AND tamanho BETWEEN 1 AND 4194304 AND mime IS NOT NULL
          AND mime IN ('image/png','image/jpeg','image/webp','audio/ogg','audio/mpeg','audio/mp4','audio/webm')
          AND vinculo_sha256 IS NOT NULL AND octet_length(vinculo_sha256)=32 AND finalizado_em IS NULL)),
 CHECK((estado='evidencia' AND solicitado_por IS NULL AND solicitado_em IS NULL)
       OR (estado<>'evidencia' AND solicitado_por IS NOT NULL AND solicitado_em IS NOT NULL
          AND solicitado_em>=capturado_em)),
 CHECK((estado='reservado' AND reservado_em IS NOT NULL AND token IS NOT NULL AND lease_ate IS NOT NULL
          AND reservado_em>=solicitado_em AND lease_ate>reservado_em AND lease_ate<=expira_em)
       OR (estado IN ('evidencia','pendente') AND reservado_em IS NULL AND token IS NULL AND lease_ate IS NULL)
       OR (estado IN ('recuperado','recusado') AND token IS NULL AND lease_ate IS NULL))
);
CREATE INDEX wa_evo_media_selected_conta ON wa_evo_media_selected(company_id,conta_id,estado,expira_em);
CREATE INDEX wa_evo_media_selected_rate ON wa_evo_media_selected(company_id,conta_id,solicitado_em);
ALTER TABLE wa_evo_media_selected ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evo_media_selected FORCE ROW LEVEL SECURITY;
CREATE POLICY wa_evo_media_selected_escopo ON wa_evo_media_selected
 USING(company_id=ANY(mooduo_allowed_companies()) AND company_id::text=current_setting('mooduo.evo_midia_sel_empresa',true)
   AND (current_setting('mooduo.user_id',true)='' OR EXISTS(
     SELECT 1 FROM core_user u WHERE u.id::text=current_setting('mooduo.user_id',true) AND u.ativo AND u.is_admin
     AND (u.company_id=wa_evo_media_selected.company_id OR EXISTS(
       SELECT 1 FROM core_user_company c WHERE c.user_id=u.id AND c.company_id=wa_evo_media_selected.company_id)))))
 WITH CHECK(company_id=ANY(mooduo_allowed_companies()) AND company_id::text=current_setting('mooduo.evo_midia_sel_empresa',true)
   AND (current_setting('mooduo.user_id',true)='' OR EXISTS(
     SELECT 1 FROM core_user u WHERE u.id::text=current_setting('mooduo.user_id',true) AND u.ativo AND u.is_admin
     AND (u.company_id=wa_evo_media_selected.company_id OR EXISTS(
       SELECT 1 FROM core_user_company c WHERE c.user_id=u.id AND c.company_id=wa_evo_media_selected.company_id)))));
-- Preserve the independent evidence and the request/attempt audit. Only clear proof
-- at terminal completion. Unrequested expired evidence may be deleted by retention.
CREATE FUNCTION wa_evo_media_selected_transicao() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (NEW.item_id,NEW.company_id,NEW.conta_id,NEW.conversa_id,NEW.nonce,NEW.capturado_em,NEW.expira_em)
    IS DISTINCT FROM (OLD.item_id,OLD.company_id,OLD.conta_id,OLD.conversa_id,OLD.nonce,OLD.capturado_em,OLD.expira_em)
 OR NOT ((OLD.estado='evidencia' AND NEW.estado='pendente')
         OR (OLD.estado='pendente' AND NEW.estado IN ('reservado','recusado'))
         OR (OLD.estado='reservado' AND NEW.estado IN ('recuperado','recusado')))
 OR (OLD.estado<>'evidencia' AND (NEW.solicitado_por,NEW.solicitado_em) IS DISTINCT FROM (OLD.solicitado_por,OLD.solicitado_em))
 OR (NEW.estado NOT IN ('recuperado','recusado') AND
     (NEW.sha256,NEW.tamanho,NEW.mime,NEW.vinculo_sha256) IS DISTINCT FROM (OLD.sha256,OLD.tamanho,OLD.mime,OLD.vinculo_sha256))
 OR (OLD.reservado_em IS NOT NULL AND NEW.reservado_em IS DISTINCT FROM OLD.reservado_em)
 THEN RAISE EXCEPTION 'Transição de recuperação inválida'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER wa_evo_media_selected_transicao BEFORE UPDATE ON wa_evo_media_selected
 FOR EACH ROW EXECUTE FUNCTION wa_evo_media_selected_transicao();
