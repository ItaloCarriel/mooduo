-- Sites sem a estética Claude: a paleta "barro" (terracota e creme) e a fonte Georgia saíram do editor.
-- Só troca a configuração visual do tema gravado e do publicado; nenhum site, página ou versão é apagado.
-- Paleta "barro" -> "mata": as cores que eram o padrão da barro viram as da mata; cor personalizada fica.
-- Fonte "Georgia" -> "Inter".
DO $$
DECLARE
  col text;
BEGIN
  FOREACH col IN ARRAY ARRAY['tema', 'publicado_tema'] LOOP
    EXECUTE format($f$
      UPDATE site_site SET %1$I = %1$I
        || jsonb_build_object('paleta', 'mata')
        || CASE WHEN lower(%1$I->>'primaria')   = '#8c4a2f' THEN '{"primaria": "#0b6b57"}'::jsonb   ELSE '{}'::jsonb END
        || CASE WHEN lower(%1$I->>'secundaria') = '#c48a2c' THEN '{"secundaria": "#245c9a"}'::jsonb ELSE '{}'::jsonb END
        || CASE WHEN lower(%1$I->>'superficie') = '#f8f3ee' THEN '{"superficie": "#f3f7f5"}'::jsonb ELSE '{}'::jsonb END
        || CASE WHEN lower(%1$I->>'texto')      = '#2a211c' THEN '{"texto": "#1c2421"}'::jsonb      ELSE '{}'::jsonb END
        || CASE WHEN lower(%1$I->>'fundo')      = '#fffcf8' THEN '{"fundo": "#ffffff"}'::jsonb      ELSE '{}'::jsonb END
      WHERE %1$I->>'paleta' = 'barro'$f$, col);
    EXECUTE format($f$
      UPDATE site_site SET %1$I = %1$I || '{"fonte": "Inter"}'::jsonb WHERE %1$I->>'fonte' = 'Georgia'$f$, col);
  END LOOP;
END $$;
