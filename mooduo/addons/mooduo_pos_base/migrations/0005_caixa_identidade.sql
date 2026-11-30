-- Identidade do terminal do caixa: nome da máquina, IP local, MAC e identificadores.
-- Capturados na criação do caixa a partir da máquina em uso; editáveis depois.
-- identificador_terminal é único por empresa (um código por caixa); os demais podem repetir.
ALTER TABLE fin_caixa ADD COLUMN IF NOT EXISTS nome_computador text;
ALTER TABLE fin_caixa ADD COLUMN IF NOT EXISTS ip_local text;
ALTER TABLE fin_caixa ADD COLUMN IF NOT EXISTS mac text;
ALTER TABLE fin_caixa ADD COLUMN IF NOT EXISTS identificador_dispositivo text;
ALTER TABLE fin_caixa ADD COLUMN IF NOT EXISTS identificador_terminal text;
CREATE UNIQUE INDEX IF NOT EXISTS fin_caixa_identificador_terminal ON fin_caixa (company_id, identificador_terminal)
  WHERE identificador_terminal IS NOT NULL;
