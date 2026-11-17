-- mooduo_dfe 0.1.0 — situação fiscal em texto (Autorizada, Cancelada, Denegada) para a lista e a busca.
UPDATE dfe_documento SET situacao = CASE situacao WHEN '1' THEN 'Autorizada' WHEN '2' THEN 'Denegada'
                                    WHEN '3' THEN 'Cancelada' ELSE situacao END WHERE tipo = 'resumo_nfe';
UPDATE dfe_documento SET situacao = 'Autorizada' WHERE tipo IN ('nfe', 'cte') AND (situacao IS NULL OR situacao = '');
