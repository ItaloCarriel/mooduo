-- Núcleo financeiro (plano A Pagar/A Receber, etapas 1 e 2): tabela de backup da correção dos títulos antigos.
-- A correção em si NÃO roda aqui: é `python -m mooduo contabil titulos --empresa <id> [--aplicar --por <quem>]`,
-- pelo ORM (para o sync levar as baixas novas), uma empresa por vez. Ela:
--   * grava em fin_parcela_baixa o abatimento das devoluções antigas (só havia fin_parcela.pago);
--   * devolve ao valor original a parcela de crediário do PDV que teve o valor reduzido pelo que foi pago no caixa,
--     e grava a baixa desse recebimento;
--   * liga a duplicata da Entrada (entrada_parcela) ao título do Financeiro (fin_parcela).
-- Cada mudança fica aqui (valor antigo e novo). O reverso é `contabil titulos-reverter`: restaura os valores e marca as
-- baixas criadas como estornadas (nada é apagado). Sem dado mudado nesta migração.
CREATE TABLE IF NOT EXISTS fin_mig_0034_bkp (
  company_id   uuid,
  tabela       text NOT NULL,
  id           uuid NOT NULL,
  coluna       text NOT NULL,
  valor_antigo text,
  valor_novo   text,
  motivo       text,
  migrado_em   timestamptz NOT NULL DEFAULT now(),
  revertido_em timestamptz
);
CREATE INDEX IF NOT EXISTS fin_mig_0034_bkp_empresa ON fin_mig_0034_bkp (company_id) WHERE revertido_em IS NULL;
