-- Escolhas feitas no assistente do modelo: logo ou só o nome, e o que o site oferece.
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS marca text NOT NULL DEFAULT 'logo'
  CHECK (marca IN ('logo', 'nome'));
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS vende_pelo_site boolean NOT NULL DEFAULT false;
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS agendamento boolean NOT NULL DEFAULT false;
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS orcamento boolean NOT NULL DEFAULT false;
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS mostrar_whatsapp boolean NOT NULL DEFAULT false;
