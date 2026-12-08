-- Incremento 13 do restaurante: pizza com tamanhos (preço por tamanho) e meio a meio (dois sabores).
-- Um sabor é um item do cardápio marcado como pizza. O preço do tamanho pedido vem da tabela rest_item_tamanho;
-- sem tamanho cadastrado, vale o preço base do item.

ALTER TABLE rest_item
  ADD COLUMN pizza         boolean NOT NULL DEFAULT false,
  ADD COLUMN meio_a_meio   boolean NOT NULL DEFAULT false,
  ADD COLUMN regra_meio    text    NOT NULL DEFAULT 'maior' CHECK (regra_meio IN ('maior', 'media'));

CREATE TABLE rest_item_tamanho (
  id         uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  item_id    uuid NOT NULL REFERENCES rest_item(id) ON DELETE CASCADE,
  nome       text NOT NULL,
  preco      numeric(12,2) NOT NULL CHECK (preco >= 0),
  sequencia  integer NOT NULL DEFAULT 10,
  UNIQUE (item_id, nome)
);

-- RLS por empresa, igual às demais tabelas do cardápio (0011_rls_empresa.sql).
ALTER TABLE rest_item_tamanho ENABLE ROW LEVEL SECURITY;
ALTER TABLE rest_item_tamanho FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rest_item_tamanho_company ON rest_item_tamanho;
CREATE POLICY rest_item_tamanho_company ON rest_item_tamanho
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
