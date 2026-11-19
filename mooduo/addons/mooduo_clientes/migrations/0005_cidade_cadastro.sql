-- A cidade do cliente e da empresa aponta para o município cadastrado.
-- O nome em texto continua, para a nota e para o caixa, e acompanha a cidade escolhida.
ALTER TABLE core_parceiro
  ADD COLUMN cidade_id uuid REFERENCES clientes_cidade(id) ON DELETE SET NULL;
ALTER TABLE core_company
  ADD COLUMN cidade_id uuid REFERENCES clientes_cidade(id) ON DELETE SET NULL;
CREATE INDEX core_parceiro_cidade ON core_parceiro (cidade_id);
CREATE INDEX core_company_cidade ON core_company (cidade_id);
