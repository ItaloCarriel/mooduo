-- Como o ICMS do item foi calculado (base, MVA, alíquotas, valor): alimenta a aba de cálculo.
ALTER TABLE entrada_item ADD COLUMN calculo jsonb;
