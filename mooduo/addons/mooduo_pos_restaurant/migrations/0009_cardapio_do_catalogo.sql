-- O cardápio usa as categorias do catálogo (nome, ordem e foto): a categoria do cardápio guarda de qual categoria veio.
ALTER TABLE rest_categoria ADD COLUMN categoria_catalogo_id uuid REFERENCES catalogo_categoria(id) ON DELETE SET NULL;
CREATE UNIQUE INDEX rest_categoria_catalogo ON rest_categoria (company_id, categoria_catalogo_id)
  WHERE categoria_catalogo_id IS NOT NULL;
