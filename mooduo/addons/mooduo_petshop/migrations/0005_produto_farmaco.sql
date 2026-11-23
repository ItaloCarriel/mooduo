-- Produto: tipo na clínica (medicamento, vacina). Vacina aplicada numa OS de pet vai para a ficha de vacinas.
ALTER TABLE core_produto ADD COLUMN IF NOT EXISTS farmaco text NOT NULL DEFAULT 'nenhum' CHECK (farmaco IN ('nenhum', 'medicamento', 'vacina'));
