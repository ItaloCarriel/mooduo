-- Tema do site (vindo do modelo aplicado, editável): cores de destaque, fundo e texto, fonte, cantos e fundo do topo.
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS tema text NOT NULL DEFAULT '';
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS cor_destaque text NOT NULL DEFAULT '#0062CC';
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS cor_fundo text NOT NULL DEFAULT '#FFFFFF';
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS cor_texto text NOT NULL DEFAULT '#1D1D1F';
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS fonte text NOT NULL DEFAULT 'sistema'
  CHECK (fonte IN ('sistema', 'serifada', 'condensada', 'caps'));
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS cantos text NOT NULL DEFAULT 'arredondado'
  CHECK (cantos IN ('arredondado', 'reto'));
ALTER TABLE site_site ADD COLUMN IF NOT EXISTS hero text NOT NULL DEFAULT 'solido'
  CHECK (hero IN ('solido', 'gradiente'));
