-- Alíquotas de ICMS do estado, como x_aliquotaInterestadual e x_aliquotaInterna no Odoo.
-- O número é o percentual: 7, 12, 17,5.
ALTER TABLE clientes_estado
  ADD COLUMN aliquota_interestadual numeric(5, 2),
  ADD COLUMN aliquota_interna numeric(5, 2),
  ADD CONSTRAINT clientes_estado_aliquota_interestadual_check
    CHECK (aliquota_interestadual IS NULL OR aliquota_interestadual BETWEEN 0 AND 100),
  ADD CONSTRAINT clientes_estado_aliquota_interna_check
    CHECK (aliquota_interna IS NULL OR aliquota_interna BETWEEN 0 AND 100);
