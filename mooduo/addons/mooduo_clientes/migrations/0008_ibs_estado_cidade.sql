-- IBS: a alíquota é de cada estado (parte estadual) e de cada município (parte municipal).
ALTER TABLE clientes_estado ADD COLUMN IF NOT EXISTS ibs_aliquota numeric(9,4);
ALTER TABLE clientes_cidade ADD COLUMN IF NOT EXISTS ibs_aliquota numeric(9,4);
