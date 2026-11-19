-- Baixa parcial: a parcela guarda quanto já foi pago; o saldo é o valor menos o pago.
ALTER TABLE fin_parcela ADD COLUMN pago numeric(16,2) NOT NULL DEFAULT 0;
