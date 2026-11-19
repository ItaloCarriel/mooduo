-- Bancos e contas bancárias; o diário de banco aponta para uma conta bancária.
CREATE TABLE fin_banco (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  codigo      text NOT NULL,
  nome        text NOT NULL,
  ativo       boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, codigo)
);
ALTER TABLE fin_banco ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_banco FORCE ROW LEVEL SECURITY;
CREATE POLICY fin_banco_empresa ON fin_banco USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

CREATE TABLE fin_conta_bancaria (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  nome          text NOT NULL,
  banco_id      uuid REFERENCES fin_banco(id),
  agencia       text,
  numero_conta  text,
  digito        text,
  tipo_conta    text NOT NULL DEFAULT 'corrente' CHECK (tipo_conta IN ('corrente', 'poupanca', 'pagamento', 'caixa')),
  titular       text,
  conta_id      uuid REFERENCES fin_conta(id),
  ativo         boolean NOT NULL DEFAULT true
);
CREATE INDEX fin_conta_bancaria_banco ON fin_conta_bancaria (banco_id);
ALTER TABLE fin_conta_bancaria ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin_conta_bancaria FORCE ROW LEVEL SECURITY;
CREATE POLICY fin_conta_bancaria_empresa ON fin_conta_bancaria USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));

ALTER TABLE fin_diario ADD COLUMN conta_bancaria_id uuid REFERENCES fin_conta_bancaria(id);
