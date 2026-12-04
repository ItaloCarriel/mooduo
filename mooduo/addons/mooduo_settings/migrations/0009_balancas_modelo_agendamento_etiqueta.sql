-- Balanças: modelo em lista, modelo de etiqueta e agendamento de envio.
-- O envio agendado fica gravado. Nada é transmitido à balança enquanto o protocolo do fabricante não estiver confirmado.

-- Modelo digitado vira chave da lista quando o texto já é um dos modelos citados no projeto.
UPDATE settings_balanca
   SET modelo = 'prix_3_fit'
 WHERE lower(btrim(modelo)) IN ('prix 3 fit', 'prix3fit');

UPDATE settings_balanca
   SET modelo = 'prix_iii'
 WHERE lower(btrim(modelo)) IN ('prix iii', 'prix 3');

UPDATE settings_balanca
   SET modelo = 'toledo_9091'
 WHERE lower(btrim(modelo)) IN ('9091', 'toledo 9091');

-- A lista tem a opção vazia ("—"). O ORM grava essa escolha como nulo.
ALTER TABLE settings_balanca
  ALTER COLUMN modelo DROP NOT NULL;

ALTER TABLE settings_balanca
  ADD COLUMN modelo_etiqueta text;

ALTER TABLE settings_balanca
  ADD CONSTRAINT settings_balanca_modelo_etiqueta_check
  CHECK (modelo_etiqueta IS NULL OR modelo_etiqueta IN ('', 'padrao', 'validade', 'codigo_barras'));

ALTER TABLE settings_balanca_log DROP CONSTRAINT IF EXISTS settings_balanca_log_operacao_check;
ALTER TABLE settings_balanca_log
  ADD CONSTRAINT settings_balanca_log_operacao_check
  CHECK (operacao IN ('teste_conexao', 'leitura_peso', 'envio_plu', 'agendamento_envio'));

CREATE TABLE settings_balanca_agendamento (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  balanca_id   uuid NOT NULL REFERENCES settings_balanca(id) ON DELETE CASCADE,
  enviar_em    timestamptz NOT NULL,
  recorrencia  text NOT NULL DEFAULT 'unica' CHECK (recorrencia IN ('unica', 'diaria', 'semanal')),
  conteudo     text NOT NULL DEFAULT 'carga_produtos' CHECK (conteudo IN ('carga_produtos')),
  situacao     text NOT NULL DEFAULT 'agendado' CHECK (situacao IN ('agendado', 'cancelado')),
  observacao   text NOT NULL DEFAULT '',
  criado_em    timestamptz NOT NULL
);
CREATE INDEX settings_balanca_agendamento_balanca ON settings_balanca_agendamento (balanca_id, enviar_em);

ALTER TABLE settings_balanca_agendamento ENABLE ROW LEVEL SECURITY;
ALTER TABLE settings_balanca_agendamento FORCE ROW LEVEL SECURITY;
CREATE POLICY settings_balanca_agendamento_empresa ON settings_balanca_agendamento
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));