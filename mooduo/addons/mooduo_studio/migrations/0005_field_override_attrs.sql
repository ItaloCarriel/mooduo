-- mooduo_studio 0.3.0 — mais do que rótulo e ajuda nos campos de base:
-- obrigatório, somente leitura e lista de opções (um campo de texto vira "seleção").
-- NULL = como está no código.
ALTER TABLE studio_field_override
  ADD COLUMN required  boolean,
  ADD COLUMN readonly  boolean,
  ADD COLUMN selection jsonb;
