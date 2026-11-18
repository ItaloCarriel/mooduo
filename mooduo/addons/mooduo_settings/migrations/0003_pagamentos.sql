-- Formas e condições de pagamento por empresa (Configurações › Pagamentos).
CREATE TABLE pgto_forma (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  nome        text NOT NULL,
  tipo        text NOT NULL DEFAULT 'outros',
  ativo       boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, nome)
);
CREATE TABLE pgto_condicao (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  nome        text NOT NULL,
  ativo       boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, nome)
);
CREATE TABLE pgto_condicao_linha (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  condicao_id  uuid NOT NULL REFERENCES pgto_condicao(id) ON DELETE CASCADE,
  ordem        integer NOT NULL DEFAULT 1,
  dias         integer NOT NULL DEFAULT 0 CHECK (dias >= 0),
  percentual   numeric(8,4) NOT NULL DEFAULT 0 CHECK (percentual >= 0 AND percentual <= 100)
);
CREATE INDEX pgto_condicao_linha_condicao ON pgto_condicao_linha (condicao_id);

ALTER TABLE pgto_forma ENABLE ROW LEVEL SECURITY;
ALTER TABLE pgto_forma FORCE ROW LEVEL SECURITY;
CREATE POLICY pgto_forma_empresa ON pgto_forma USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
ALTER TABLE pgto_condicao ENABLE ROW LEVEL SECURITY;
ALTER TABLE pgto_condicao FORCE ROW LEVEL SECURITY;
CREATE POLICY pgto_condicao_empresa ON pgto_condicao USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
ALTER TABLE pgto_condicao_linha ENABLE ROW LEVEL SECURITY;
ALTER TABLE pgto_condicao_linha FORCE ROW LEVEL SECURITY;
CREATE POLICY pgto_condicao_linha_empresa ON pgto_condicao_linha USING (company_id = ANY (mooduo_allowed_companies()))
  WITH CHECK (company_id = ANY (mooduo_allowed_companies()));
