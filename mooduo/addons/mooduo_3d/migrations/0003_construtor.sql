-- E5a, construtor de modelos (design-e5.md e revisão do Arquiteto, Q1): o trabalho em andamento fica na versão ainda
-- não publicada do modelo (m3d_modelo_versao com publicado_em nulo), no máximo uma por modelo. `receita` guarda sempre a
-- última receita válida; `rascunho` guarda o que a pessoa está editando, que pode estar inválido (validação completa só
-- ao Validar e ao Publicar). Publicar copia o rascunho validado para a receita e o limpa, numa transação.
-- O RLS é o de m3d_modelo_versao (FORCE; o global segue só leitura nas empresas). Nada aqui publica modelo.
ALTER TABLE m3d_modelo_versao
  ADD COLUMN rascunho             jsonb CHECK (rascunho IS NULL OR (jsonb_typeof(rascunho) = 'object'
                                                                  AND pg_column_size(rascunho) <= 524288)),
  ADD COLUMN rascunho_alterado_em timestamptz,
  ADD COLUMN rascunho_por         uuid REFERENCES core_user(id),
  ADD CONSTRAINT m3d_modelo_versao_rascunho_so_em_preparo CHECK (publicado_em IS NULL OR rascunho IS NULL);

CREATE UNIQUE INDEX m3d_modelo_versao_uma_em_preparo ON m3d_modelo_versao (modelo_id) WHERE publicado_em IS NULL;
