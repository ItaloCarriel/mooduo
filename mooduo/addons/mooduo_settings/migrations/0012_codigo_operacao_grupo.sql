-- Uma liberação operacional é um grupo nativo, não uma ACL paralela.
-- Não inclui usuários nem altera grupos existentes.
ALTER TABLE acesso_grupo ADD COLUMN codigo_operacao text UNIQUE;
ALTER TABLE acesso_grupo ADD CONSTRAINT acesso_grupo_operacao_nao_padrao
  CHECK (codigo_operacao IS NULL OR (sistema AND NOT padrao));
