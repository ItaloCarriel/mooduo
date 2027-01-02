-- Evidência de mutações operacionais no laboratório, distinta do log financeiro.
-- Identificadores são snapshots: excluir um item não apaga seu histórico.
CREATE TABLE pos_auditoria_item (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  venda_id uuid NOT NULL,
  item_id uuid NOT NULL,
  produto_id uuid NOT NULL,
  usuario_id uuid NOT NULL,
  operacao text NOT NULL CHECK (operacao IN ('pdv.retirar_item','pdv.reduzir_quantidade')),
  quantidade_anterior numeric(16,3) NOT NULL CHECK (quantidade_anterior > 0),
  quantidade_nova numeric(16,3) NOT NULL CHECK (quantidade_nova >= 0),
  subtotal_anterior numeric(14,2) NOT NULL CHECK (subtotal_anterior >= 0),
  subtotal_novo numeric(14,2) NOT NULL CHECK (subtotal_novo >= 0),
  motivo text CHECK (motivo IS NULL OR char_length(btrim(motivo)) BETWEEN 3 AND 255),
  criado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (quantidade_nova < quantidade_anterior),
  CHECK ((operacao = 'pdv.retirar_item' AND quantidade_nova = 0 AND subtotal_novo = 0)
      OR (operacao = 'pdv.reduzir_quantidade' AND quantidade_nova > 0))
);
CREATE INDEX pos_auditoria_item_venda ON pos_auditoria_item(company_id, venda_id, criado_em);
ALTER TABLE pos_auditoria_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE pos_auditoria_item FORCE ROW LEVEL SECURITY;
CREATE POLICY pos_auditoria_item_empresa ON pos_auditoria_item
  USING (company_id = ANY(mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY(mooduo_allowed_companies()));
CREATE FUNCTION pos_auditoria_item_proteger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION 'Histórico operacional somente para inclusão.';
  END IF;
  IF current_database() !~ '^mooduo_test[a-zA-Z0-9_]*$' THEN
    RAISE EXCEPTION 'Histórico operacional ainda exclusivo do laboratório.';
  END IF;
  IF NEW.usuario_id::text IS DISTINCT FROM nullif(current_setting('mooduo.user_id', true), '') THEN
    RAISE EXCEPTION 'Ator do histórico difere do contexto de execução.';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trg_pos_auditoria_item_proteger
  BEFORE INSERT OR UPDATE OR DELETE ON pos_auditoria_item
  FOR EACH ROW EXECUTE FUNCTION pos_auditoria_item_proteger();
CREATE TRIGGER trg_pos_auditoria_item_truncate
  BEFORE TRUNCATE ON pos_auditoria_item
  FOR EACH STATEMENT EXECUTE FUNCTION pos_auditoria_item_proteger();
