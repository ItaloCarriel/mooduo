-- Laboratory only: bounded single-item recovery leases, no live worker or
-- implicit backfill. Do not retain media keys, URLs, or provider message bodies.
CREATE TABLE wa_evo_media_recovery_job (
 item_id uuid PRIMARY KEY,
 company_id uuid NOT NULL,
 conta_id uuid NOT NULL,
 conversa_id uuid NOT NULL,
 estado text NOT NULL DEFAULT 'pendente' CHECK(estado IN ('pendente','reservado','encerrado')),
 criado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
 expira_em timestamptz NOT NULL,
 reservado_em timestamptz,
 lease_ate timestamptz,
 token uuid,
 sha256 bytea,
 tamanho integer,
 mime text,
 FOREIGN KEY(company_id,conta_id,conversa_id,item_id)
  REFERENCES wa_evo_item(company_id,conta_id,conversa_id,id) ON DELETE CASCADE,
 CHECK(expira_em>criado_em AND expira_em<=criado_em+interval '15 minutes'),
 CHECK(
   (estado='pendente' AND reservado_em IS NULL AND lease_ate IS NULL AND token IS NULL)
   OR (estado='reservado' AND reservado_em IS NOT NULL AND lease_ate IS NOT NULL AND token IS NOT NULL
       AND lease_ate>reservado_em AND lease_ate<=expira_em)
   OR (estado='encerrado' AND token IS NULL AND lease_ate IS NULL)
 ),
 CHECK(
   (estado='encerrado' AND sha256 IS NULL AND tamanho IS NULL AND mime IS NULL)
   OR (estado<>'encerrado' AND sha256 IS NOT NULL AND octet_length(sha256)=32
       AND tamanho IS NOT NULL AND tamanho BETWEEN 1 AND 4194304 AND mime IS NOT NULL
       AND mime IN ('image/png','image/jpeg','image/webp','audio/ogg','audio/mpeg','audio/mp4','audio/webm'))
 )
);
CREATE INDEX wa_evo_media_recovery_conta ON wa_evo_media_recovery_job(company_id,conta_id,criado_em);
ALTER TABLE wa_evo_media_recovery_job ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evo_media_recovery_job FORCE ROW LEVEL SECURITY;
CREATE POLICY wa_evo_media_recovery_escopo ON wa_evo_media_recovery_job
 USING(company_id=ANY(mooduo_allowed_companies()) AND company_id::text=current_setting('mooduo.evo_recuperacao_empresa',true)
       AND current_setting('mooduo.user_id',true)='')
 WITH CHECK(company_id=ANY(mooduo_allowed_companies()) AND company_id::text=current_setting('mooduo.evo_recuperacao_empresa',true)
       AND current_setting('mooduo.user_id',true)='');
