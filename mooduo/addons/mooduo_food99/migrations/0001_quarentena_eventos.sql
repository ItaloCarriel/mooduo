-- mooduo_food99 0001 — quarentena dos eventos da 99Food.
-- Os eventos que chegam em /integracoes/99food/webhook ficam guardados aqui, sem processamento, até o formato e a
-- assinatura serem confirmados. Só o webhook acessa a tabela (marca de sessão mooduo.food99_sistema = '1').
-- Não tem company_id: a quarentena existe antes de a loja ser identificada.

CREATE TABLE IF NOT EXISTS food99_evento_quarentena (
  id            uuid PRIMARY KEY,
  recebido_em   timestamptz NOT NULL DEFAULT now(),
  cabecalhos    jsonb NOT NULL DEFAULT '{}'::jsonb,   -- só cabeçalhos úteis (nunca cookie nem authorization)
  corpo         text NOT NULL,                        -- corpo bruto, como chegou
  tamanho       integer NOT NULL
);
CREATE INDEX IF NOT EXISTS food99_evento_quarentena_recebido ON food99_evento_quarentena (recebido_em DESC);

ALTER TABLE food99_evento_quarentena ENABLE ROW LEVEL SECURITY;
ALTER TABLE food99_evento_quarentena FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS food99_evento_quarentena_sistema ON food99_evento_quarentena;
CREATE POLICY food99_evento_quarentena_sistema ON food99_evento_quarentena
  USING (current_setting('mooduo.food99_sistema', true) = '1')
  WITH CHECK (current_setting('mooduo.food99_sistema', true) = '1');
