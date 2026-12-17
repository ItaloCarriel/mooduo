-- A marcação legada continua imutável e sem tipo inferido.
ALTER TABLE ponto_marcacao
  ADD COLUMN tipo text CHECK (tipo IN ('entrada', 'saida')),
  ADD COLUMN operacao_id uuid;
CREATE UNIQUE INDEX ponto_marcacao_operacao_uniq
  ON ponto_marcacao (company_id, parceiro_id, operacao_id) WHERE operacao_id IS NOT NULL;
CREATE INDEX ponto_marcacao_consulta_idx ON ponto_marcacao (company_id, momento DESC, nsr DESC);

ALTER TABLE ponto_vinculo
  ADD COLUMN gestor_id uuid REFERENCES core_user(id),
  ADD COLUMN filial text,
  ADD COLUMN centro_custo text,
  ADD COLUMN departamento text;
CREATE INDEX ponto_vinculo_gestor_idx ON ponto_vinculo (company_id, gestor_id, parceiro_id) WHERE ativo;
