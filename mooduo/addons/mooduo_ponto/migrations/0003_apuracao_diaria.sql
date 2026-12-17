-- Resultado tratado separado do registro original. Corrigir gera uma nova revisão.
ALTER TABLE ponto_vinculo ADD CONSTRAINT ponto_vinculo_empresa_parceiro_uk
  UNIQUE (company_id, parceiro_id, id);

CREATE TABLE ponto_apuracao_dia (
  company_id uuid NOT NULL REFERENCES core_company(id),
  parceiro_id uuid NOT NULL,
  vinculo_id uuid NOT NULL,
  dia date NOT NULL,
  revisao integer NOT NULL CHECK (revisao > 0),
  inicio timestamptz NOT NULL,
  fim timestamptz NOT NULL CHECK (fim > inicio),
  estado text NOT NULL CHECK (estado IN ('sem_escala', 'folga', 'ausencia_justificada',
                                        'sem_marcacoes', 'inconsistente', 'completo')),
  segundos_previstos bigint CHECK (segundos_previstos >= 0),
  segundos_trabalhados bigint CHECK (segundos_trabalhados >= 0),
  dados jsonb NOT NULL,
  autor_id uuid NOT NULL REFERENCES core_user(id),
  criado_em timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (company_id, parceiro_id, dia, revisao),
  FOREIGN KEY (company_id, parceiro_id, vinculo_id)
    REFERENCES ponto_vinculo (company_id, parceiro_id, id)
);

ALTER TABLE ponto_apuracao_dia ENABLE ROW LEVEL SECURITY;
ALTER TABLE ponto_apuracao_dia FORCE ROW LEVEL SECURITY;
CREATE POLICY ponto_apuracao_dia_company ON ponto_apuracao_dia
  USING (company_id = ANY(mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY(mooduo_allowed_companies()));

CREATE FUNCTION ponto_apuracao_preservar_revisao() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'A apuração existente não pode ser regravada; crie uma revisão';
END $$;

CREATE TRIGGER ponto_apuracao_preservar_revisao
  BEFORE UPDATE OR DELETE ON ponto_apuracao_dia
  FOR EACH ROW EXECUTE FUNCTION ponto_apuracao_preservar_revisao();
