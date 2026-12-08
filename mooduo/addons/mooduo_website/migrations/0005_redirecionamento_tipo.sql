-- Redirecionamentos: tipo 301 (permanente) ou 302 (temporário) por registro, criação manual e ativo.
-- Os automáticos (troca de endereço da página) continuam 302, como hoje.
ALTER TABLE site_redirecionamento ADD COLUMN IF NOT EXISTS tipo text NOT NULL DEFAULT '302';
ALTER TABLE site_redirecionamento ADD COLUMN IF NOT EXISTS manual boolean NOT NULL DEFAULT false;
ALTER TABLE site_redirecionamento ADD COLUMN IF NOT EXISTS ativo boolean NOT NULL DEFAULT true;
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'site_redirecionamento_tipo_check') THEN
    ALTER TABLE site_redirecionamento
      ADD CONSTRAINT site_redirecionamento_tipo_check CHECK (tipo IN ('301', '302'));
  END IF;
END $$;
