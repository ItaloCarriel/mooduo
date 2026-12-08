-- Fiscal, revisão do PR #205 (B2): a NFC-e normal (tpEmis 1) cujo envio foi interrompido (rede, 108/109) e cuja chave
-- não pôde ser consultada fica "retorno desconhecido" (antes era marcada "rejeitada" sem consulta). A fila da
-- contingência gerada em seguida guarda essa normal e, quando a rede volta, consulta as duas chaves. Se as duas
-- estiverem autorizadas, vai para a conciliação do gerente (substituição 110112 em até 168 h).
ALTER TABLE fiscal_emitido DROP CONSTRAINT IF EXISTS fiscal_emitido_situacao_check;
ALTER TABLE fiscal_emitido ADD CONSTRAINT fiscal_emitido_situacao_check
  CHECK (situacao IN ('rascunho','assinada','autorizada','denegada','rejeitada','cancelada','inutilizada','contingencia',
                      'retorno_desconhecido'));

ALTER TABLE fiscal_fila_nfce ADD COLUMN IF NOT EXISTS normal_emitido_id uuid REFERENCES fiscal_emitido(id);
ALTER TABLE fiscal_fila_nfce ADD COLUMN IF NOT EXISTS normal_conferencia text
  CHECK (normal_conferencia IN ('pendente', 'so_contingencia', 'so_normal', 'nenhuma', 'conciliacao'));
ALTER TABLE fiscal_fila_nfce ADD COLUMN IF NOT EXISTS normal_conferida_em timestamptz;
CREATE INDEX IF NOT EXISTS fiscal_fila_nfce_normal_pendente ON fiscal_fila_nfce (company_id)
  WHERE normal_conferencia = 'pendente';
