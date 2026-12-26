-- Snapshot de venda descartada SEM apagar seus itens.
CREATE TABLE pos_auditoria_descarte (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  venda_id uuid NOT NULL UNIQUE,
  usuario_id uuid NOT NULL,
  estado_anterior text NOT NULL CHECK (estado_anterior IN ('rascunho','suspensa')),
  linhas integer NOT NULL CHECK (linhas > 0),
  subtotal_itens numeric(20,2) NOT NULL CHECK (subtotal_itens >= 0),
  motivo text CHECK (motivo IS NULL OR char_length(btrim(motivo)) BETWEEN 3 AND 255),
  criado_em timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE pos_auditoria_descarte ENABLE ROW LEVEL SECURITY;
ALTER TABLE pos_auditoria_descarte FORCE ROW LEVEL SECURITY;
CREATE POLICY pos_auditoria_descarte_empresa ON pos_auditoria_descarte
  USING (company_id = ANY(mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
CREATE TRIGGER trg_pos_auditoria_descarte_proteger
  BEFORE INSERT OR UPDATE OR DELETE ON pos_auditoria_descarte
  FOR EACH ROW EXECUTE FUNCTION pos_auditoria_item_proteger();
CREATE TRIGGER trg_pos_auditoria_descarte_truncate
  BEFORE TRUNCATE ON pos_auditoria_descarte
  FOR EACH STATEMENT EXECUTE FUNCTION pos_auditoria_item_proteger();
