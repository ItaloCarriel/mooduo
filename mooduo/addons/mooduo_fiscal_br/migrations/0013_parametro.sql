-- Parâmetros fiscais com vigência (CPF-1 do plano ZFM/CPF/cashback). Uma só tabela para os valores que a lei muda:
-- o código nunca guarda o número, só pergunta "qual valor vale hoje para esta empresa?" (mooduo_fiscal_br/parametros.py).
-- company_id vazio = valor nacional (vale para todas as empresas); uma empresa pode ter linha própria (a dela vence).
-- Só vale linha com revisado_por_fiscal preenchido: valor que o Fiscal não assinou não é aplicado.
-- Numeração: 0013 (e não 0012) porque a branch agente/sistema/contabil-origem-nula já usa 0012 neste módulo.
CREATE TABLE IF NOT EXISTS fiscal_parametro (
  id                  uuid PRIMARY KEY,
  company_id          uuid REFERENCES core_company(id),
  chave               text NOT NULL,
  valor               numeric(18,4) NOT NULL,
  unidade             text NOT NULL CHECK (unidade IN ('reais', 'dias', 'percentual', 'quantidade')),
  vigencia_ini        date NOT NULL,
  vigencia_fim        date,
  fonte               text,
  ato                 text,
  observacao          text,
  revisado_por_fiscal date,
  criado_em           timestamptz NOT NULL DEFAULT now(),
  atualizado_em       timestamptz NOT NULL DEFAULT now(),
  CHECK (vigencia_fim IS NULL OR vigencia_fim >= vigencia_ini)
);
CREATE UNIQUE INDEX IF NOT EXISTS fiscal_parametro_vigencia
  ON fiscal_parametro (coalesce(company_id, '00000000-0000-0000-0000-000000000000'::uuid), chave, vigencia_ini);
CREATE INDEX IF NOT EXISTS fiscal_parametro_chave ON fiscal_parametro (chave, vigencia_ini);

-- Sementes nacionais (idempotentes), revisadas pelo Fiscal Mooduo em 15/12/2026 (parecer do PR #360). Já valem pelo ICMS:
-- Ajuste SINIEF 19/16 (efeitos desde 01/02/2017). Comparação "igual ou superior" (>=) nos dois limites; em AM o
-- Decreto 34.459/14 diz "superior" para a identificação, e vale o mais rigoroso.
INSERT INTO fiscal_parametro (id, company_id, chave, valor, unidade, vigencia_ini, fonte, ato, observacao, revisado_por_fiscal)
SELECT gen_random_uuid(), NULL, 'nfce_identificacao_valor', 10000, 'reais', DATE '2017-02-01',
       'Ajuste SINIEF 19/16 cl. 4ª VII ''a'' e § 4º; Ato Conjunto 12/2026 arts. 19 I ''a'' e 17 § 2º VI; AM Dec. 34.459/14 art. 1º §§ 6º e 8º',
       'Ajuste SINIEF 19/16; Ato Conjunto RFB/CGIBS 12/2026; AM Decreto 34.459/14',
       'Igual ou superior a este valor (>=) a NFC-e exige o CPF/CNPJ do adquirente (rejeição 750).', DATE '2026-12-15'
WHERE NOT EXISTS (SELECT 1 FROM fiscal_parametro WHERE company_id IS NULL AND chave = 'nfce_identificacao_valor');
INSERT INTO fiscal_parametro (id, company_id, chave, valor, unidade, vigencia_ini, fonte, ato, observacao, revisado_por_fiscal)
SELECT gen_random_uuid(), NULL, 'nfce_vedada_valor', 200000, 'reais', DATE '2017-02-01',
       'Ajuste SINIEF 19/16 cl. 4ª VII ''a'' e § 4º; Ato Conjunto 12/2026 arts. 19 I ''a'' e 17 § 2º VI; AM Dec. 34.459/14 art. 1º §§ 6º e 8º',
       'Ajuste SINIEF 19/16; Ato Conjunto RFB/CGIBS 12/2026; AM Decreto 34.459/14',
       'Igual ou superior a este valor (>=) a NFC-e não pode ser usada: só NF-e (modelo 55).', DATE '2026-12-15'
WHERE NOT EXISTS (SELECT 1 FROM fiscal_parametro WHERE company_id IS NULL AND chave = 'nfce_vedada_valor');

-- RLS FORCE (mesmo padrão do catálogo do mooduo_3d): lê o nacional (empresa vazia) e o das empresas permitidas;
-- grava, altera e apaga só nas empresas permitidas. O valor nacional só muda por migração, com revisão do Fiscal.
ALTER TABLE fiscal_parametro ENABLE ROW LEVEL SECURITY;
ALTER TABLE fiscal_parametro FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS fiscal_parametro_ler ON fiscal_parametro;
DROP POLICY IF EXISTS fiscal_parametro_criar ON fiscal_parametro;
DROP POLICY IF EXISTS fiscal_parametro_alterar ON fiscal_parametro;
DROP POLICY IF EXISTS fiscal_parametro_apagar ON fiscal_parametro;
CREATE POLICY fiscal_parametro_ler ON fiscal_parametro FOR SELECT
  USING (company_id IS NULL OR company_id = ANY (mooduo_allowed_companies()));
CREATE POLICY fiscal_parametro_criar ON fiscal_parametro FOR INSERT
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
CREATE POLICY fiscal_parametro_alterar ON fiscal_parametro FOR UPDATE
  USING (company_id = ANY (mooduo_allowed_companies())) WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
CREATE POLICY fiscal_parametro_apagar ON fiscal_parametro FOR DELETE
  USING (company_id = ANY (mooduo_allowed_companies()));
