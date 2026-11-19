-- Um CEST vale para vários NCMs (e um NCM tem vários CESTs): relação N:N. fiscal_cest.ncm_id fica como NCM principal.
CREATE TABLE fiscal_cest_ncm (
  cest_id uuid NOT NULL REFERENCES fiscal_cest(id) ON DELETE CASCADE,
  ncm_id uuid NOT NULL REFERENCES fiscal_ncm(id) ON DELETE CASCADE,
  PRIMARY KEY (cest_id, ncm_id)
);
CREATE INDEX fiscal_cest_ncm_ncm ON fiscal_cest_ncm (ncm_id);
INSERT INTO fiscal_cest_ncm (cest_id, ncm_id) SELECT id, ncm_id FROM fiscal_cest WHERE ncm_id IS NOT NULL;
