-- mooduo_frete: o CFOP do frete passa a ser escolhido na tabela de CFOP (select) em vez de digitado.
ALTER TABLE frete_conhecimento ADD COLUMN IF NOT EXISTS cfop_id uuid REFERENCES entrada_cfop(id);
UPDATE frete_conhecimento f SET cfop_id = (SELECT c.id FROM entrada_cfop c WHERE c.codigo = f.cfop ORDER BY c.company_id NULLS FIRST LIMIT 1)
 WHERE f.cfop_id IS NULL AND f.cfop IS NOT NULL AND f.cfop <> '';
