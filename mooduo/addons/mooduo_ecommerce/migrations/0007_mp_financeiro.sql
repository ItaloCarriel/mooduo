-- A baixa Mercado Pago só ocorre com diário explícito e fatura lançada correspondente.
ALTER TABLE ecommerce_mp_config ADD COLUMN diario_id uuid REFERENCES fin_diario(id),
    ADD COLUMN baixa_automatica boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT ecommerce_mp_conta_com_diario CHECK (NOT baixa_automatica OR diario_id IS NOT NULL);
ALTER TABLE ecommerce_mp_checkout ADD COLUMN diario_id uuid REFERENCES fin_diario(id),
    ADD COLUMN baixa_automatica boolean NOT NULL DEFAULT false,
    ADD COLUMN financeiro text NOT NULL DEFAULT 'pendente' CHECK (financeiro IN ('pendente','baixada','divergencia')),
    ADD COLUMN baixa_ids jsonb,
    ADD COLUMN financeiro_tentado_em timestamptz;
