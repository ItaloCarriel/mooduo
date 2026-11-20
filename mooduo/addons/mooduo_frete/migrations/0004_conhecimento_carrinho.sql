-- mooduo_frete 0.4.0 — a ficha de frete (CT-e) também nasce do carrinho (pedido de frete) do pedido.
ALTER TABLE frete_conhecimento ADD COLUMN IF NOT EXISTS carrinho_id uuid REFERENCES ped_carrinho(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS frete_conhecimento_carrinho ON frete_conhecimento (carrinho_id);
