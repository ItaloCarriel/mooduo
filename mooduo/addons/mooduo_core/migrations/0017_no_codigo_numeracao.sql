-- Plano contábil, Etapa 11a (risco 20): código de numeração do nó, para o número do lançamento ser único
-- entre nós (LCT/{no}/{ano}/00001). O ``tag`` não serve: é 'n1' em toda instalação e entra no HLC.
-- O código nasce dos últimos 20 bits do id do nó (uuid7: parte aleatória), em base32 (A-Z, 2-7), igual a
-- mooduo.db.codigo_do_id. Redefinir: python -m mooduo no codigo --definir XXXX.
-- Reverso: migrations_reverso/0017_reverso.sql.
ALTER TABLE core_node ADD COLUMN IF NOT EXISTS codigo_numeracao text
  CHECK (codigo_numeracao ~ '^[A-Z2-7]{4}$');

UPDATE core_node n SET codigo_numeracao = (
  SELECT string_agg(substr('ABCDEFGHIJKLMNOPQRSTUVWXYZ234567', ((v >> s) & 31) + 1, 1), '' ORDER BY s DESC)
    FROM (SELECT ('x' || lpad(right(replace(n.id::text, '-', ''), 5), 8, '0'))::bit(32)::int AS v) b,
         unnest(ARRAY[15, 10, 5, 0]) AS s)
 WHERE codigo_numeracao IS NULL;
