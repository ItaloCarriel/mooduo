-- O município é escolhido dentro do estado: o estado fica na linha.
ALTER TABLE fiscal_ibs_municipio ADD COLUMN IF NOT EXISTS uf text;
UPDATE fiscal_ibs_municipio m SET uf = e.codigo FROM clientes_cidade c JOIN clientes_estado e ON e.id = c.estado_id WHERE c.id = m.cidade_id AND m.uf IS NULL;
