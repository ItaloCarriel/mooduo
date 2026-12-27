-- A autorização SEM empresa de linha é constante para o comando SQL.
-- NULL é aceito exclusivamente para os contextos nativos já contemplados
-- pela função; trial/identidade inválida continuam no ramo restritivo.
-- Subselect não correlacionado + CASE evita nova consulta por cada linha
-- para o usuário normal sem relaxar a função que valida o grant.
ALTER POLICY core_produto_trial_empresa ON core_produto
  USING (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
              ELSE core_trial_catalogo_empresa_permitida(company_id) END)
  WITH CHECK (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
                   ELSE core_trial_catalogo_empresa_permitida(company_id) END);
ALTER POLICY core_parceiro_trial_empresa ON core_parceiro
  USING (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
              ELSE core_trial_catalogo_empresa_permitida(company_id) END)
  WITH CHECK (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
                   ELSE core_trial_catalogo_empresa_permitida(company_id) END);
