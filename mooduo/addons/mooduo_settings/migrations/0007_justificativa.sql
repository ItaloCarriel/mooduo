-- Texto exigido ao cancelar ou estornar, quando a configuração do módulo está ligada.
-- Fica no nó e também entra no histórico da ficha do registro.

CREATE TABLE settings_justificativa (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  modelo       text NOT NULL,
  registro_id  uuid NOT NULL,
  acao         text NOT NULL CHECK (acao IN ('cancelar', 'estornar')),
  texto        text NOT NULL,
  usuario_id   uuid,
  criado_em    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX settings_justificativa_registro ON settings_justificativa (company_id, modelo, registro_id, criado_em);

ALTER TABLE settings_justificativa ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_justificativa FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS settings_justificativa_company ON settings_justificativa;
CREATE POLICY settings_justificativa_company ON settings_justificativa
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
