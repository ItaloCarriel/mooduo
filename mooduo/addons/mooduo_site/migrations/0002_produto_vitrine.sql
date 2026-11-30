-- Produto marcado para a vitrine do site (bloco Produtos). Só o que está marcado e ativo aparece no público.
ALTER TABLE core_produto ADD COLUMN IF NOT EXISTS site_vitrine boolean NOT NULL DEFAULT false;
