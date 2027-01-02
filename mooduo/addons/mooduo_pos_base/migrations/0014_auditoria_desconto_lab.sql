-- Desconto manual: evidência da concessão, separada do log financeiro.
CREATE TABLE pos_auditoria_desconto (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  venda_id uuid NOT NULL,
  usuario_id uuid NOT NULL,
  antes jsonb NOT NULL CHECK (jsonb_typeof(antes) = 'object'),
  depois jsonb NOT NULL CHECK (jsonb_typeof(depois) = 'object'),
  motivo text CHECK (motivo IS NULL OR char_length(btrim(motivo)) BETWEEN 3 AND 255),
  criado_em timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX pos_auditoria_desconto_venda ON pos_auditoria_desconto(company_id, venda_id, criado_em);
ALTER TABLE pos_auditoria_desconto ENABLE ROW LEVEL SECURITY;
ALTER TABLE pos_auditoria_desconto FORCE ROW LEVEL SECURITY;
CREATE POLICY pos_auditoria_desconto_empresa ON pos_auditoria_desconto
  USING (company_id = ANY(mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
CREATE TRIGGER trg_pos_auditoria_desconto_proteger
  BEFORE INSERT OR UPDATE OR DELETE ON pos_auditoria_desconto
  FOR EACH ROW EXECUTE FUNCTION pos_auditoria_item_proteger();
CREATE TRIGGER trg_pos_auditoria_desconto_truncate
  BEFORE TRUNCATE ON pos_auditoria_desconto
  FOR EACH STATEMENT EXECUTE FUNCTION pos_auditoria_item_proteger();
