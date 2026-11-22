-- Andamento da pesquisa de tributação por NCM (RO, AC e MT) feita em lotes pelo agendamento local tributacao-ncm-lote.
-- Só controle da fila e das fontes: o dado fiscal em si fica em fiscal_ncm / fiscal_cest / fiscal_tributacao.
CREATE TABLE IF NOT EXISTS fiscal_ncm_pesquisa (
  ncm_id        uuid PRIMARY KEY REFERENCES fiscal_ncm(id) ON DELETE CASCADE,
  situacao      text NOT NULL DEFAULT 'pendente' CHECK (situacao IN ('pendente','parcial','concluida','sem_dado')),
  federal       text, icms_ro text, icms_ac text, icms_mt text, cests text,
  fontes        jsonb NOT NULL DEFAULT '[]',
  observacao    text,
  tentativas    integer NOT NULL DEFAULT 0,
  pesquisado_em timestamptz NOT NULL DEFAULT now()
);
