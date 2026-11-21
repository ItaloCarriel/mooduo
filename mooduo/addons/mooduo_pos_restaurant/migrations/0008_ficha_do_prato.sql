-- Incremento 9 do restaurante: ficha do prato (fotos, ingredientes, preparo, alérgenos) e chamado do cliente pelo QR.

ALTER TABLE rest_item
  ADD COLUMN ingredientes      text,
  ADD COLUMN porcao            text,
  ADD COLUMN calorias          integer CHECK (calorias IS NULL OR calorias >= 0),
  ADD COLUMN tempo_preparo     integer CHECK (tempo_preparo IS NULL OR tempo_preparo >= 0),
  ADD COLUMN preparo_pre       text,
  ADD COLUMN preparo           text,
  ADD COLUMN preparo_montagem  text,
  ADD COLUMN contem_gluten     boolean NOT NULL DEFAULT false,
  ADD COLUMN contem_lactose    boolean NOT NULL DEFAULT false,
  ADD COLUMN contem_ovo        boolean NOT NULL DEFAULT false,
  ADD COLUMN contem_amendoim   boolean NOT NULL DEFAULT false,
  ADD COLUMN contem_castanhas  boolean NOT NULL DEFAULT false,
  ADD COLUMN contem_soja       boolean NOT NULL DEFAULT false,
  ADD COLUMN contem_peixe      boolean NOT NULL DEFAULT false,
  ADD COLUMN contem_frutos_mar boolean NOT NULL DEFAULT false,
  ADD COLUMN vegetariano       boolean NOT NULL DEFAULT false,
  ADD COLUMN vegano            boolean NOT NULL DEFAULT false,
  ADD COLUMN sem_gluten        boolean NOT NULL DEFAULT false,
  ADD COLUMN sem_lactose       boolean NOT NULL DEFAULT false,
  ADD COLUMN picante           boolean NOT NULL DEFAULT false,
  ADD COLUMN alcool            boolean NOT NULL DEFAULT false,
  ADD COLUMN tem_foto          boolean NOT NULL DEFAULT false,
  ADD COLUMN tem_foto_preparo  boolean NOT NULL DEFAULT false,
  ADD COLUMN n_fotos           integer NOT NULL DEFAULT 0;

CREATE TABLE rest_item_midia (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  item_id       uuid NOT NULL REFERENCES rest_item(id) ON DELETE CASCADE,
  imagem        bytea,
  imagem2       bytea,
  imagem3       bytea,
  preparo       bytea,
  miniatura     bytea,
  atualizado_em timestamptz,
  UNIQUE (item_id)
);

ALTER TABLE rest_mesa
  ADD COLUMN chamado_em     timestamptz,
  ADD COLUMN chamado_motivo text;
