-- NFS-e do Portal Nacional: até onde o Mooduo já leu a distribuição do ADN (NSU), por empresa e ambiente.
CREATE TABLE IF NOT EXISTS fiscal_nfse_nsu (
  company_id    uuid NOT NULL REFERENCES core_company(id),
  ambiente      integer NOT NULL CHECK (ambiente IN (1, 2)),
  ultimo_nsu    bigint NOT NULL DEFAULT 0,
  atualizado_em timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (company_id, ambiente)
);
ALTER TABLE fiscal_nfse_nsu ENABLE ROW LEVEL SECURITY;
ALTER TABLE fiscal_nfse_nsu FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fiscal_nfse_nsu_company ON fiscal_nfse_nsu;
CREATE POLICY fiscal_nfse_nsu_company ON fiscal_nfse_nsu USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
