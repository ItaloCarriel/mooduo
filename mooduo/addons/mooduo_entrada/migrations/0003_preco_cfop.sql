-- Margem editável na formação de preço do item, e a tabela que traduz o CFOP do fornecedor.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

ALTER TABLE entrada_item
  ADD COLUMN margem_varejo numeric(9, 2),
  ADD COLUMN margem_atacado numeric(9, 2);

CREATE TABLE entrada_cfop_regra (
  id           uuid PRIMARY KEY,
  company_id   uuid REFERENCES core_company(id),
  shared       boolean GENERATED ALWAYS AS (company_id IS NULL) STORED,
  ativo        boolean NOT NULL DEFAULT true,
  cfop_saida   text NOT NULL,
  cfop_entrada text NOT NULL,
  nome         text
);
CREATE INDEX entrada_cfop_regra_company ON entrada_cfop_regra (company_id);
CREATE UNIQUE INDEX entrada_cfop_regra_par
  ON entrada_cfop_regra (company_id, cfop_saida) NULLS NOT DISTINCT
  WHERE ativo;
ALTER TABLE entrada_cfop_regra ENABLE ROW LEVEL SECURITY;
ALTER TABLE entrada_cfop_regra FORCE ROW LEVEL SECURITY;
CREATE POLICY entrada_cfop_regra_visibilidade ON entrada_cfop_regra
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies())
         OR EXISTS (SELECT 1 FROM core_compartilhamento c WHERE c.model = 'entrada.cfop_regra'
                    AND c.record_id = entrada_cfop_regra.id AND c.company_id = ANY (mooduo_allowed_companies())))
  WITH CHECK (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));

-- pares em que o primeiro dígito não basta (substituição tributária) e os de compra mais comuns
INSERT INTO entrada_cfop_regra (id, cfop_saida, cfop_entrada, nome) VALUES
  (gen_random_uuid(), '5101', '1101', 'Compra para industrialização'),
  (gen_random_uuid(), '5102', '1102', 'Compra para comercialização'),
  (gen_random_uuid(), '5401', '1401', 'Compra com substituição tributária'),
  (gen_random_uuid(), '5403', '1403', 'Compra com substituição tributária'),
  (gen_random_uuid(), '5405', '1403', 'Mercadoria com ST já retida'),
  (gen_random_uuid(), '6101', '2101', 'Compra interestadual para industrialização'),
  (gen_random_uuid(), '6102', '2102', 'Compra interestadual para comercialização'),
  (gen_random_uuid(), '6401', '2401', 'Compra interestadual com substituição tributária'),
  (gen_random_uuid(), '6403', '2403', 'Compra interestadual com substituição tributária'),
  (gen_random_uuid(), '6404', '2403', 'Mercadoria interestadual com ST já retida');
