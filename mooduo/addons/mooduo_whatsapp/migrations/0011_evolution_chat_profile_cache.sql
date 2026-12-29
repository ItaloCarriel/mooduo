-- Cache exclusivamente dos perfis das conversas já pertencentes à conta vinculada.
-- Nunca persiste URLs assinadas, credenciais, agenda ou histórico externo.
ALTER TABLE wa_evo_conversa ADD CONSTRAINT wa_evo_conversa_exact_profile_scope
 UNIQUE(company_id,conta_id,id,contato);

CREATE TABLE wa_evo_perfil_cache (
 company_id uuid NOT NULL,
 conta_id uuid NOT NULL,
 conversa_id uuid NOT NULL,
 contato text NOT NULL CHECK(contato ~ '^[1-9][0-9]{6,14}$'),
 estado text NOT NULL CHECK(estado IN ('consultando','disponivel','indisponivel')),
 token uuid NOT NULL UNIQUE,
 consultado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
 expira_em timestamptz NOT NULL,
 nome text CHECK(nome IS NULL OR char_length(nome) BETWEEN 1 AND 80),
 foto_png bytea CHECK(foto_png IS NULL OR octet_length(foto_png) BETWEEN 1 AND 131072),
 PRIMARY KEY(company_id,conta_id,conversa_id),
 FOREIGN KEY(company_id,conta_id,conversa_id,contato)
  REFERENCES wa_evo_conversa(company_id,conta_id,id,contato) ON DELETE CASCADE,
 CHECK(expira_em > consultado_em),
 CHECK((estado='consultando' AND nome IS NULL AND foto_png IS NULL
        AND expira_em <= consultado_em + interval '30 seconds')
    OR (estado='indisponivel' AND nome IS NULL AND foto_png IS NULL
        AND expira_em <= consultado_em + interval '10 minutes')
    OR (estado='disponivel' AND (nome IS NOT NULL OR foto_png IS NOT NULL)
        AND expira_em <= consultado_em + interval '1 hour'))
);
-- No máximo um claim por conta; o serviço precisa serializar aquisição pela conta,
-- expirar claims e revalidar token/conta/conversa em transação nova antes de publicar.
CREATE UNIQUE INDEX wa_evo_perfil_claim_conta
 ON wa_evo_perfil_cache(company_id,conta_id) WHERE estado='consultando';
CREATE INDEX wa_evo_perfil_conta_expira ON wa_evo_perfil_cache(company_id,conta_id,expira_em);
CREATE INDEX wa_evo_perfil_conta_rate ON wa_evo_perfil_cache(company_id,conta_id,consultado_em);
ALTER TABLE wa_evo_perfil_cache ENABLE ROW LEVEL SECURITY;
ALTER TABLE wa_evo_perfil_cache FORCE ROW LEVEL SECURITY;
CREATE POLICY wa_evo_perfil_empresa ON wa_evo_perfil_cache
 USING(company_id=ANY(mooduo_allowed_companies()))
 WITH CHECK(company_id=ANY(mooduo_allowed_companies()));
