ALTER TABLE ecommerce_publicacao ADD COLUMN imagem_id uuid REFERENCES site_midia(id) ON DELETE SET NULL;
