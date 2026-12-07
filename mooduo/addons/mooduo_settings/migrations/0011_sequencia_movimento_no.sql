-- Plano contábil, Etapa 11a (risco 20): sequências dos lançamentos com o código do nó ({no}).
-- PREFIXO/{ano}/ vira PREFIXO/{no}/{ano}/ e a série recomeça em 1 no formato novo (o _livre pula número
-- já gravado). Prefixo personalizado sem /{ano}/: só NOTICE, o administrador ajusta à mão.
-- Os nomes já gravados não mudam. Reverso: migrations_reverso/0011_reverso.sql.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

CREATE TABLE IF NOT EXISTS settings_mig_0011_bkp (
  tabela       text NOT NULL,
  id           uuid NOT NULL,
  coluna       text NOT NULL,
  valor_antigo text,
  valor_novo   text,
  motivo       text,
  usuario_id   uuid,
  migrado_em   timestamptz NOT NULL DEFAULT now()
);

DO $$
DECLARE
  r record;
BEGIN
  FOR r IN SELECT id, codigo, prefixo, sufixo, proximo FROM settings_sequencia
            WHERE codigo LIKE 'fin.movimento.%'
              AND coalesce(prefixo, '') || coalesce(sufixo, '') NOT LIKE '%{no}%'
  LOOP
    IF coalesce(r.prefixo, '') NOT LIKE '%/{ano}/%' THEN
      RAISE NOTICE 'sequência % (%) com prefixo personalizado %: ajuste à mão com {no}', r.codigo, r.id, r.prefixo;
      CONTINUE;
    END IF;
    INSERT INTO settings_mig_0011_bkp (tabela, id, coluna, valor_antigo, valor_novo, motivo) VALUES
      ('settings_sequencia', r.id, 'prefixo', r.prefixo, replace(r.prefixo, '/{ano}/', '/{no}/{ano}/'), 'Etapa 11a'),
      ('settings_sequencia', r.id, 'proximo', r.proximo::text, '1', 'Etapa 11a: série nova por nó');
    UPDATE settings_sequencia SET prefixo = replace(prefixo, '/{ano}/', '/{no}/{ano}/'), proximo = 1 WHERE id = r.id;
  END LOOP;
END $$;
