-- Texto do relatório da geração, para a tela ler sem abrir o JSON.
ALTER TABLE escrituracao_geracao ADD COLUMN IF NOT EXISTS resumo text;

UPDATE escrituracao_geracao g
   SET resumo = NULLIF(concat_ws(E'\n\n',
         CASE WHEN jsonb_array_length(COALESCE(g.relatorio->'erros', '[]'::jsonb)) > 0
              THEN 'Impedem o arquivo:' || E'\n' || (SELECT string_agg('- ' || e, E'\n') FROM jsonb_array_elements_text(g.relatorio->'erros') e) END,
         CASE WHEN jsonb_array_length(COALESCE(g.relatorio->'avisos', '[]'::jsonb)) > 0
              THEN 'Para conferir:' || E'\n' || (SELECT string_agg('- ' || a, E'\n') FROM jsonb_array_elements_text(g.relatorio->'avisos') a) END), '')
 WHERE g.resumo IS NULL AND g.relatorio IS NOT NULL;
