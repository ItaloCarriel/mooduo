-- Cadastro de contatos e localidades editáveis. Nenhum registro global
-- é automaticamente considerado referência pública para avaliação.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'clientes_classe_fiscal', 'clientes_grupo', 'clientes_classe',
    'clientes_pais', 'clientes_estado', 'clientes_cidade', 'clientes_avulso'
  ] LOOP
    EXECUTE format(
      'CREATE POLICY %I ON %I AS RESTRICTIVE FOR ALL '
      'USING (core_trial_catalogo_empresa_permitida(company_id)) '
      'WITH CHECK (core_trial_catalogo_empresa_permitida(company_id))',
      t || '_trial_empresa', t
    );
  END LOOP;
END $$;

-- Grades que apontam para outra ficha além do pai visível.
CREATE POLICY clientes_classe_item_trial_empresa ON clientes_classe_item AS RESTRICTIVE
  FOR ALL USING (core_trial_catalogo_empresa_permitida(NULL) OR EXISTS (
    SELECT 1 FROM core_produto p WHERE p.id = clientes_classe_item.produto_id
  ))
  WITH CHECK (core_trial_catalogo_empresa_permitida(NULL) OR EXISTS (
    SELECT 1 FROM core_produto p WHERE p.id = clientes_classe_item.produto_id
  ));
CREATE POLICY clientes_ref_colab_trial_empresa ON clientes_referencia_colaborador AS RESTRICTIVE
  FOR ALL USING (core_trial_catalogo_empresa_permitida(NULL) OR EXISTS (
    SELECT 1 FROM core_parceiro p WHERE p.id = clientes_referencia_colaborador.colaborador_id
  ))
  WITH CHECK (core_trial_catalogo_empresa_permitida(NULL) OR EXISTS (
    SELECT 1 FROM core_parceiro p WHERE p.id = clientes_referencia_colaborador.colaborador_id
  ));
