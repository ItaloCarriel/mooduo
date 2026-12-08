-- Incremento 12 do restaurante: tabela nutricional por porção (ANVISA) do prato.
-- Campos em branco significam "não informado": nunca calcular ou inventar valor.

ALTER TABLE rest_item
  ADD COLUMN carboidratos        numeric(7,1) CHECK (carboidratos IS NULL OR carboidratos >= 0),
  ADD COLUMN acucares_totais     numeric(7,1) CHECK (acucares_totais IS NULL OR acucares_totais >= 0),
  ADD COLUMN proteinas           numeric(7,1) CHECK (proteinas IS NULL OR proteinas >= 0),
  ADD COLUMN gorduras_totais     numeric(7,1) CHECK (gorduras_totais IS NULL OR gorduras_totais >= 0),
  ADD COLUMN gorduras_saturadas  numeric(7,1) CHECK (gorduras_saturadas IS NULL OR gorduras_saturadas >= 0),
  ADD COLUMN fibras              numeric(7,1) CHECK (fibras IS NULL OR fibras >= 0),
  ADD COLUMN sodio               integer CHECK (sodio IS NULL OR sodio >= 0);
