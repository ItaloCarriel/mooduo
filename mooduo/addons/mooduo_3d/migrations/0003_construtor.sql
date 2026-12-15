-- E5a, Q1: o trabalho em andamento fica na versão ainda não publicada (m3d_modelo_versao com publicado_em nulo).
-- Esta migração só adiciona a coluna `rascunho jsonb` e o índice único parcial (no máximo uma versão em preparo
-- por modelo). `receita` continua sendo a última receita válida; o rascunho pode estar inválido até Validar/Publicar.
-- O CHECK da coluna recusa o que não é objeto, o que passa de 512 KB e o rascunho numa versão já publicada: o gatilho
-- da 0001 não lista esta coluna, e a 0001 não se edita. O RLS é o de m3d_modelo_versao. Nada aqui publica modelo.
ALTER TABLE m3d_modelo_versao
  ADD COLUMN rascunho jsonb,
  ADD CONSTRAINT m3d_modelo_versao_rascunho_chk
    CHECK (rascunho IS NULL OR (jsonb_typeof(rascunho) = 'object'
                                AND pg_column_size(rascunho) <= 524288
                                AND publicado_em IS NULL));

CREATE UNIQUE INDEX m3d_modelo_versao_uma_em_preparo ON m3d_modelo_versao (modelo_id) WHERE publicado_em IS NULL;
