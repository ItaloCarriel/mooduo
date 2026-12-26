-- Camada adicional para o catálogo de homologação compartilhada. Não altera
-- a política permissiva nativa para sessões normais ou tarefas sem usuário.
-- O GUC de trial sozinho nunca concede acesso: o marcador e o grant persistidos
-- são obrigatórios, com vínculo exclusivo e prazo verificado pelo PostgreSQL.
CREATE FUNCTION core_trial_catalogo_empresa_permitida(empresa uuid) RETURNS boolean
LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
  SELECT CASE
    WHEN NULLIF(current_setting('mooduo.user_id', true), '') IS NULL
      THEN NULLIF(current_setting('mooduo.trial_company_id', true), '') IS NULL
    ELSE EXISTS (
      SELECT 1 FROM public.core_user u
      LEFT JOIN public.core_trial_grant g ON g.user_id = u.id
      WHERE u.id = CASE WHEN current_setting('mooduo.user_id', true)
                     ~ '^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$'
                    THEN current_setting('mooduo.user_id', true)::uuid ELSE NULL END
        AND (
          (NOT u.trial_controlado AND g.user_id IS NULL
           AND NULLIF(current_setting('mooduo.trial_company_id', true), '') IS NULL)
          OR (
            u.trial_controlado AND u.ativo AND NOT u.is_admin
            AND NOT u.is_developer AND NOT u.developer_mode
            AND g.estado = 'ativo' AND g.company_id = u.company_id
            AND g.company_id = empresa
            AND g.company_id::text = current_setting('mooduo.trial_company_id', true)
            AND public.mooduo_allowed_companies() = ARRAY[g.company_id]
            AND g.inicio <= statement_timestamp() AND statement_timestamp() < g.expira
            AND g.expira = g.inicio + interval '72 hours'
            AND EXISTS (SELECT 1 FROM public.core_company c WHERE c.id=g.company_id AND c.ativo)
            AND EXISTS (SELECT 1 FROM public.core_user_company v
                        WHERE v.user_id=u.id AND v.company_id=g.company_id)
            AND NOT EXISTS (SELECT 1 FROM public.core_user_company v
                            WHERE v.user_id=u.id AND v.company_id<>g.company_id)
          )
        )
    )
  END
$$;

-- RESTRICTIVE cruza (AND) a política existente; compartilhamento explícito
-- e company_id NULL não podem abrir registros de outro titular a um trial.
CREATE POLICY core_produto_trial_empresa ON core_produto AS RESTRICTIVE
  FOR ALL USING (core_trial_catalogo_empresa_permitida(company_id))
  WITH CHECK (core_trial_catalogo_empresa_permitida(company_id));
CREATE POLICY core_parceiro_trial_empresa ON core_parceiro AS RESTRICTIVE
  FOR ALL USING (core_trial_catalogo_empresa_permitida(company_id))
  WITH CHECK (core_trial_catalogo_empresa_permitida(company_id));
