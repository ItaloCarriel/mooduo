-- Sequências de numeração por empresa (Configurações › Sequências).
CREATE TABLE settings_sequencia (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  codigo         text NOT NULL,
  nome           text NOT NULL,
  prefixo        text,
  sufixo         text,
  digitos        integer NOT NULL DEFAULT 5 CHECK (digitos BETWEEN 1 AND 12),
  proximo        integer NOT NULL DEFAULT 1 CHECK (proximo >= 1),
  incremento     integer NOT NULL DEFAULT 1 CHECK (incremento >= 1),
  reiniciar      text NOT NULL DEFAULT 'ano' CHECK (reiniciar IN ('nunca', 'ano', 'mes')),
  periodo_atual  text,
  ativo          boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, codigo)
);
ALTER TABLE settings_sequencia ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_sequencia FORCE ROW LEVEL SECURITY;
CREATE POLICY settings_sequencia_empresa ON settings_sequencia
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
