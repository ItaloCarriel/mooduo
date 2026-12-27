-- Mesma política restritiva da migration 0027, sem consulta por linha para
-- a sessão comum. CASE preserva curto-circuito, inclusive nas grades.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'fiscal_ncm', 'fiscal_cest', 'fiscal_grupo_tributacao',
    'catalogo_fabricante', 'catalogo_marca', 'catalogo_linha',
    'catalogo_sublinha', 'catalogo_categoria', 'catalogo_tipo_produto'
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
ALTER POLICY catalogo_preco_filial_trial_empresa ON catalogo_produto_preco_filial
  USING (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
              ELSE core_trial_catalogo_empresa_permitida(filial_id) END)
  WITH CHECK (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
                   ELSE core_trial_catalogo_empresa_permitida(filial_id) END);
ALTER POLICY catalogo_ref_fornecedor_trial_empresa ON catalogo_produto_referencia_fornecedor
  USING (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
              ELSE EXISTS (SELECT 1 FROM core_parceiro p
                WHERE p.id = catalogo_produto_referencia_fornecedor.fornecedor_id) END)
  WITH CHECK (CASE WHEN (SELECT core_trial_catalogo_empresa_permitida(NULL::uuid)) THEN true
                   ELSE EXISTS (SELECT 1 FROM core_parceiro p
                     WHERE p.id = catalogo_produto_referencia_fornecedor.fornecedor_id) END);
