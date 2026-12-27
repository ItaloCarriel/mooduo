-- Mesma proteção da migration 0011; resolver a sessão comum uma vez por
-- comando SQL, sem autorizar empresa alheia ou global para avaliação.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'clientes_classe_fiscal', 'clientes_grupo', 'clientes_classe',
    'clientes_pais', 'clientes_estado', 'clientes_cidade', 'clientes_avulso'
  ] LOOP
    EXECUTE format(
      'ALTER POLICY %I ON %I '
      'USING (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true '
      'ELSE core_trial_catalogo_empresa_permitida(company_id) END) '
      'WITH CHECK (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true '
      'ELSE core_trial_catalogo_empresa_permitida(company_id) END)',
      t || '_trial_empresa', t
    );
  END LOOP;
END $$;
ALTER POLICY clientes_classe_item_trial_empresa ON clientes_classe_item
  USING (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
              ELSE EXISTS (SELECT 1 FROM core_produto p WHERE p.id = clientes_classe_item.produto_id) END)
  WITH CHECK (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
                   ELSE EXISTS (SELECT 1 FROM core_produto p WHERE p.id = clientes_classe_item.produto_id) END);
ALTER POLICY clientes_ref_colab_trial_empresa ON clientes_referencia_colaborador
  USING (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
              ELSE EXISTS (SELECT 1 FROM core_parceiro p
                           WHERE p.id = clientes_referencia_colaborador.colaborador_id) END)
  WITH CHECK (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
                   ELSE EXISTS (SELECT 1 FROM core_parceiro p
                                WHERE p.id = clientes_referencia_colaborador.colaborador_id) END);
