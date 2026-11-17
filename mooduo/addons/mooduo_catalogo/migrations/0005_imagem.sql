-- mooduo_catalogo — foto do produto no topo da ficha (bytea; fica fora do pacote de sincronização).
ALTER TABLE core_produto ADD COLUMN IF NOT EXISTS imagem bytea;
