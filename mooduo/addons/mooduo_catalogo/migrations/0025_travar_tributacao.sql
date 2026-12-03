-- Trava por produto contra a reaplicação em massa da tributação (NCM, CEST, estado ou grupo de tributação).
ALTER TABLE core_produto ADD COLUMN IF NOT EXISTS travar_tributacao boolean NOT NULL DEFAULT false;
