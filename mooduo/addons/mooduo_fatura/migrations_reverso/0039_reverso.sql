-- Reverso da 0039_comissao_rascunhos_antigos.sql. Rodar só à mão, numa cópia primeiro.
-- Não apaga a marcação: a tabela é arquivada com outro nome (o rascunho já lançado ou cancelado fica rastreável).
DROP FUNCTION IF EXISTS fin_marcar_comissao_rascunhos_antigos(timestamptz);
DROP POLICY IF EXISTS fin_comissao_rascunho_antigo_empresa ON fin_comissao_rascunho_antigo;
ALTER INDEX IF EXISTS fin_comissao_rascunho_antigo_aberto RENAME TO fin_comissao_rascunho_antigo_rev_aberto;
ALTER INDEX IF EXISTS fin_comissao_rascunho_antigo_pkey RENAME TO fin_comissao_rascunho_antigo_rev_pkey;
ALTER TABLE IF EXISTS fin_comissao_rascunho_antigo RENAME TO fin_comissao_rascunho_antigo_rev;
CREATE POLICY fin_comissao_rascunho_antigo_rev_empresa ON fin_comissao_rascunho_antigo_rev
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
DELETE FROM mooduo_migration WHERE module = 'mooduo_fatura' AND filename = '0039_comissao_rascunhos_antigos.sql';
