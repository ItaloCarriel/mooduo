-- MDF-e: o município de descarga do documento passa a ser escolhido numa lista de cidades (o código IBGE e o nome saem dela).
ALTER TABLE frete_viagem_doc ADD COLUMN IF NOT EXISTS cidade_id uuid REFERENCES clientes_cidade(id);
ALTER TABLE frete_viagem_doc ADD COLUMN IF NOT EXISTS uf text;
UPDATE frete_viagem_doc d
   SET cidade_id = (SELECT c.id FROM clientes_cidade c WHERE c.codigo_ibge = d.cod_municipio ORDER BY c.company_id NULLS FIRST LIMIT 1)
 WHERE d.cidade_id IS NULL AND d.cod_municipio IS NOT NULL AND d.cod_municipio <> '';
UPDATE frete_viagem_doc d SET uf = e.codigo FROM clientes_cidade c JOIN clientes_estado e ON e.id = c.estado_id
 WHERE d.cidade_id = c.id AND d.uf IS NULL;
