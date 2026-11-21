-- Incremento 5 do restaurante: posição da mesa no mapa, código do QR e origem do item (equipe ou cliente).

ALTER TABLE rest_mesa
  ADD COLUMN coluna integer NOT NULL DEFAULT 0 CHECK (coluna >= 0),
  ADD COLUMN linha  integer NOT NULL DEFAULT 0 CHECK (linha >= 0),
  ADD COLUMN token  text;

UPDATE rest_mesa SET token = replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '') WHERE token IS NULL;

CREATE UNIQUE INDEX rest_mesa_token ON rest_mesa (token) WHERE token IS NOT NULL;

ALTER TABLE rest_comanda_item
  ADD COLUMN origem text NOT NULL DEFAULT 'equipe' CHECK (origem IN ('equipe', 'cliente'));
