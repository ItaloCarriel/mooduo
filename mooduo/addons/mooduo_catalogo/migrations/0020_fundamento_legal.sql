-- Fundamento legal de cada definição de tributação pesquisada, e o vínculo CEST x NCM por UF.
ALTER TABLE fiscal_tributacao
  ADD COLUMN IF NOT EXISTS fundamento_legal text,
  ADD COLUMN IF NOT EXISTS fonte_url text;
ALTER TABLE fiscal_ncm
  ADD COLUMN IF NOT EXISTS fundamento_federal text,
  ADD COLUMN IF NOT EXISTS fonte_federal text;
ALTER TABLE fiscal_cest
  ADD COLUMN IF NOT EXISTS fundamento_federal text,
  ADD COLUMN IF NOT EXISTS fonte_federal text,
  ADD COLUMN IF NOT EXISTS fundamento_legal text,
  ADD COLUMN IF NOT EXISTS fonte_url text;

-- O CEST de um NCM pode mudar de um estado para outro (cada UF tem os seus anexos de ST): o vínculo guarda a UF e a norma.
CREATE TABLE IF NOT EXISTS fiscal_cest_ncm_uf (
  cest_id         uuid NOT NULL REFERENCES fiscal_cest(id) ON DELETE CASCADE,
  ncm_id          uuid NOT NULL REFERENCES fiscal_ncm(id) ON DELETE CASCADE,
  uf              text NOT NULL CHECK (char_length(uf) = 2),
  fundamento_legal text NOT NULL,
  fonte_url       text NOT NULL,
  pesquisado_em   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (cest_id, ncm_id, uf)
);
CREATE INDEX IF NOT EXISTS fiscal_cest_ncm_uf_ncm ON fiscal_cest_ncm_uf (ncm_id, uf);
