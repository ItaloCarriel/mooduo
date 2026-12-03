-- Balanças (Configurações › Balanças): cadastro por empresa e log de testes e envios.
-- Fase de teste: o cadastro guarda IP e porta; nada é enviado a balança real sem protocolo confirmado.
CREATE TABLE settings_balanca (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  nome             text NOT NULL,
  marca            text NOT NULL DEFAULT 'generico' CHECK (marca IN ('generico', 'toledo', 'filizola')),
  modelo           text NOT NULL DEFAULT '',
  adaptador        text NOT NULL DEFAULT 'tcp' CHECK (adaptador IN ('tcp', 'toledo', 'filizola')),
  ip               text NOT NULL,
  porta            integer NOT NULL CHECK (porta BETWEEN 1 AND 65535),
  tempo_limite     integer NOT NULL DEFAULT 5 CHECK (tempo_limite BETWEEN 1 AND 60),
  ativo            boolean NOT NULL DEFAULT true,
  ultimo_teste_em  timestamptz,
  ultimo_resultado text CHECK (ultimo_resultado IN ('ok', 'erro')),
  ultima_mensagem  text,
  UNIQUE (company_id, nome)
);

CREATE TABLE settings_balanca_log (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  balanca_id   uuid NOT NULL REFERENCES settings_balanca(id) ON DELETE CASCADE,
  operacao     text NOT NULL CHECK (operacao IN ('teste_conexao', 'leitura_peso', 'envio_plu')),
  resultado    text NOT NULL CHECK (resultado IN ('ok', 'erro')),
  mensagem     text NOT NULL DEFAULT '',
  criado_em    timestamptz NOT NULL,
  usuario_id   uuid
);
CREATE INDEX settings_balanca_log_balanca ON settings_balanca_log (balanca_id, criado_em);

ALTER TABLE settings_balanca ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_balanca FORCE ROW LEVEL SECURITY;
CREATE POLICY settings_balanca_empresa ON settings_balanca USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
ALTER TABLE settings_balanca_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_balanca_log FORCE ROW LEVEL SECURITY;
CREATE POLICY settings_balanca_log_empresa ON settings_balanca_log USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
