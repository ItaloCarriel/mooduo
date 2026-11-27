-- Dados da máquina do caixa, lidos pelo programa local (agente_impressao) no próprio computador.
ALTER TABLE pos_terminal ADD COLUMN IF NOT EXISTS computador text;
ALTER TABLE pos_terminal ADD COLUMN IF NOT EXISTS mac text;
ALTER TABLE pos_terminal ADD COLUMN IF NOT EXISTS ip_local text;
ALTER TABLE pos_terminal ADD COLUMN IF NOT EXISTS dispositivo text;
ALTER TABLE pos_terminal ADD COLUMN IF NOT EXISTS maquina_em timestamptz;
