-- Metadados não secretos da API: URLs e versão são específicos da aplicação/provedor.
ALTER TABLE fin_conexao_bancaria ADD COLUMN versao_api text;
ALTER TABLE fin_conexao_bancaria ADD COLUMN base_url text;
ALTER TABLE fin_conexao_bancaria ADD COLUMN token_url text;
ALTER TABLE fin_conexao_bancaria ADD COLUMN documentacao_url text;
