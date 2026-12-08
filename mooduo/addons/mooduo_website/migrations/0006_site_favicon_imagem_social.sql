-- Definições do site: ícone da aba (favicon) e imagem ao compartilhar (og:image padrão).
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS favicon_midia_id uuid REFERENCES site_midia(id) ON DELETE SET NULL;
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS imagem_social_midia_id uuid REFERENCES site_midia(id) ON DELETE SET NULL;
