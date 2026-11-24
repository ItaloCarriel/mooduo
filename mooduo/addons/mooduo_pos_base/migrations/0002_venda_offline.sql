-- Venda feita offline no navegador: o uuid do navegador identifica a venda e evita duplicar no envio.
ALTER TABLE pos_venda ADD COLUMN IF NOT EXISTS uuid_local uuid;
CREATE UNIQUE INDEX IF NOT EXISTS pos_venda_uuid_local ON pos_venda (company_id, uuid_local)
  WHERE uuid_local IS NOT NULL;
