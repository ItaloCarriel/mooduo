-- As tabelas de apoio editáveis também podem conter dados de clientes.
-- NULL não comprova origem pública, mesmo para NCM/CEST.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'fiscal_ncm', 'fiscal_cest', 'fiscal_grupo_tributacao',
    'catalogo_fabricante', 'catalogo_marca', 'catalogo_linha',
    'catalogo_sublinha', 'catalogo_categoria', 'catalogo_tipo_produto'
  ] LOOP
    EXECUTE format(
      'CREATE POLICY %I ON %I AS RESTRICTIVE FOR ALL '
      'USING (core_trial_catalogo_empresa_permitida(company_id)) '
      'WITH CHECK (core_trial_catalogo_empresa_permitida(company_id))',
      t || '_trial_empresa', t
    );
  END LOOP;
END $$;

-- Grades com duas origens: a política nativa verifica apenas a primeira.
-- Não mostrar/gravar vínculos com fornecedor/filial de outro cliente.
-- Para usuário normal ou tarefa nativa sem ator, preservar a regra anterior.
CREATE POLICY catalogo_preco_filial_trial_empresa ON catalogo_produto_preco_filial AS RESTRICTIVE
  FOR ALL USING (core_trial_catalogo_empresa_permitida(NULL) OR core_trial_catalogo_empresa_permitida(filial_id))
  WITH CHECK (core_trial_catalogo_empresa_permitida(NULL) OR core_trial_catalogo_empresa_permitida(filial_id));
CREATE POLICY catalogo_ref_fornecedor_trial_empresa ON catalogo_produto_referencia_fornecedor AS RESTRICTIVE
  FOR ALL USING (core_trial_catalogo_empresa_permitida(NULL) OR EXISTS (
    SELECT 1 FROM core_parceiro p WHERE p.id = catalogo_produto_referencia_fornecedor.fornecedor_id
  ))
  WITH CHECK (core_trial_catalogo_empresa_permitida(NULL) OR EXISTS (
    SELECT 1 FROM core_parceiro p WHERE p.id = catalogo_produto_referencia_fornecedor.fornecedor_id
  ));
