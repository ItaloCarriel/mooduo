-- O carrinho também é o pedido de frete do pedido: quem leva, por conta de quem, quanto custa e quando chega.
ALTER TABLE ped_carrinho ADD COLUMN IF NOT EXISTS frete_modalidade text NOT NULL DEFAULT '9'
  CHECK (frete_modalidade IN ('0','1','2','3','4','9'));
ALTER TABLE ped_carrinho ADD COLUMN IF NOT EXISTS transportadora_id uuid REFERENCES core_parceiro(id) ON DELETE SET NULL;
ALTER TABLE ped_carrinho ADD COLUMN IF NOT EXISTS frete_valor numeric(16,2);
ALTER TABLE ped_carrinho ADD COLUMN IF NOT EXISTS frete_previsao date;
ALTER TABLE ped_carrinho ADD COLUMN IF NOT EXISTS frete_rastreio text;
