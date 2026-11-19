-- mooduo_fiscal_br 0.1.0 — a empresa só emite o documento que estiver habilitado no cadastro dela
ALTER TABLE core_company
  ADD COLUMN fiscal_emite_nfe   boolean NOT NULL DEFAULT false,
  ADD COLUMN fiscal_emite_nfce  boolean NOT NULL DEFAULT false,
  ADD COLUMN fiscal_emite_cte   boolean NOT NULL DEFAULT false,
  ADD COLUMN fiscal_emite_mdfe  boolean NOT NULL DEFAULT false,
  ADD COLUMN fiscal_emite_nfse  boolean NOT NULL DEFAULT false;
