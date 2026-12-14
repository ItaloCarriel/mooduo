-- E1/E2 (parecer do Contador, §11.2 de a-pagar-a-receber.md): marca os rascunhos de fatura de comissão gerados
-- ANTES da regra nova do G2 (#244). A regra antiga somava o desconto ao ``pago`` do débito do vendedor já no rascunho
-- (antes do #236, sem fin_parcela_baixa); a nova só desconta no lançamento. Sem a marcação o código não distingue os dois.
--
-- Cada linha de desconto (fatura em rascunho, parcela do débito, valor) vai para fin_comissao_rascunho_antigo:
--   * situacao 'marcado': o pago sem baixa da parcela sustenta o desconto. Ao lançar, grava só a baixa (sem somar ao
--     pago); ao cancelar, devolve o pago pela regra antiga;
--   * situacao 'conferir': anterior à regra nova, mas o pago sem baixa não sustenta o desconto. Lançar e cancelar são
--     recusados ("rascunho anterior à regra nova; aguarde a conferência") até o Contador conferir.
-- Rascunho com baixa do próprio desconto (regra do #236) não entra: o código já o trata.
--
-- Corte: quando o código do #244 passou a valer neste banco. A 0036 entrou junto (aplicada na subida do #244 em
-- produção, 08/12/2026 16:13 UTC-4); nunca antes do merge do #244. Banco sem a 0036: tudo o que existe é anterior.
-- Esta migração NÃO altera lançamento, linha nem parcela. Reverso: migrations_reverso/0039_reverso.sql.
SELECT set_config('mooduo.allowed_company_ids',
                  coalesce((SELECT '{' || string_agg(id::text, ',') || '}' FROM core_company), '{}'), true);

CREATE TABLE IF NOT EXISTS fin_comissao_rascunho_antigo (
  company_id   uuid NOT NULL,
  movimento_id uuid NOT NULL,
  linha_id     uuid NOT NULL,
  parcela_id   uuid NOT NULL,
  valor        numeric NOT NULL,
  situacao     text NOT NULL CHECK (situacao IN ('marcado', 'conferir')),
  criado_em    timestamptz,
  marcado_em   timestamptz NOT NULL DEFAULT now(),
  resolvido_em timestamptz,
  resolucao    text,
  PRIMARY KEY (movimento_id, linha_id)
);
CREATE INDEX IF NOT EXISTS fin_comissao_rascunho_antigo_aberto ON fin_comissao_rascunho_antigo (company_id)
  WHERE resolvido_em IS NULL;

CREATE OR REPLACE FUNCTION fin_marcar_comissao_rascunhos_antigos(corte timestamptz) RETURNS integer
LANGUAGE sql AS $$
  WITH linhas AS (
    SELECT m.company_id, m.id AS movimento_id, l.id AS linha_id, l.parcela_id, l.credito AS valor,
           m.local_created_at AS criado_em,
           sum(l.credito) OVER (PARTITION BY l.parcela_id) AS total_na_parcela,
           p.pago - coalesce((SELECT sum(b.valor) FROM fin_parcela_baixa b
                               WHERE b.parcela_id = p.id AND NOT coalesce(b.estornada, false)), 0) AS pago_sem_baixa
      FROM fin_movimento m
      JOIN fin_movimento_linha l ON l.movimento_id = m.id
      JOIN fin_parcela p ON p.id = l.parcela_id
     WHERE m.origem = 'Comissão' AND m.estado = 'rascunho'
       AND l.tipo_linha = 'lancamento' AND l.parcela_id IS NOT NULL AND l.credito > 0
       AND coalesce(m.local_created_at, m.data::timestamptz) < corte
       AND NOT EXISTS (SELECT 1 FROM fin_parcela_baixa b WHERE b.parcela_id = l.parcela_id AND b.pagamento_id = m.id)
  ), novas AS (
    INSERT INTO fin_comissao_rascunho_antigo (company_id, movimento_id, linha_id, parcela_id, valor, situacao, criado_em)
    SELECT company_id, movimento_id, linha_id, parcela_id, valor,
           CASE WHEN total_na_parcela <= pago_sem_baixa THEN 'marcado' ELSE 'conferir' END, criado_em
      FROM linhas
    ON CONFLICT DO NOTHING
    RETURNING 1
  )
  SELECT count(*)::integer FROM novas
$$;

SELECT fin_marcar_comissao_rascunhos_antigos(
  coalesce((SELECT greatest(applied_at, timestamptz '2026-12-08 15:33:07-04') FROM mooduo_migration
             WHERE module = 'mooduo_fatura' AND filename = '0036_rastro_titulos_bkp_rls.sql'), now()));

ALTER TABLE fin_comissao_rascunho_antigo ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_comissao_rascunho_antigo FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fin_comissao_rascunho_antigo_empresa ON fin_comissao_rascunho_antigo;
CREATE POLICY fin_comissao_rascunho_antigo_empresa ON fin_comissao_rascunho_antigo
  USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
