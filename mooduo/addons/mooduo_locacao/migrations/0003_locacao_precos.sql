-- mooduo_locacao 0.2.0 (0003): tabela de preços por bem (ou tipo de bem), e na linha do bem do contrato: quantidade, valor
-- unitário, periodicidade e total. Total do contrato no cabeçalho. Só acrescenta colunas e uma tabela: nenhum dado
-- existente muda (as colunas novas têm padrão). Reverso em migrations_reverso/0003_reverso.sql.

CREATE TABLE loc_preco (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  bem_id           uuid REFERENCES loc_bem(id),
  tipo             text CHECK (tipo IN ('impressora', 'veiculo', 'equipamento')),
  periodicidade    text NOT NULL CHECK (periodicidade IN ('impressao', 'diaria', 'semanal', 'mensal', 'anual', 'fixo')),
  valor            numeric(16,2) NOT NULL CHECK (valor >= 0),
  franquia         integer CHECK (franquia IS NULL OR franquia >= 0),
  valor_excedente  numeric(16,2) CHECK (valor_excedente IS NULL OR valor_excedente >= 0),
  ativo            boolean NOT NULL DEFAULT true,
  CHECK (bem_id IS NOT NULL OR tipo IS NOT NULL)
);
CREATE INDEX loc_preco_bem ON loc_preco (company_id, bem_id);

ALTER TABLE loc_contrato ADD COLUMN total numeric(16,2) NOT NULL DEFAULT 0 CHECK (total >= 0);

ALTER TABLE loc_contrato_item
  ADD COLUMN quantidade      numeric(16,4) NOT NULL DEFAULT 1 CHECK (quantidade > 0),
  ADD COLUMN valor_unitario  numeric(16,2) CHECK (valor_unitario IS NULL OR valor_unitario >= 0),
  ADD COLUMN periodicidade   text CHECK (periodicidade IS NULL OR periodicidade IN ('impressao', 'diaria', 'semanal', 'mensal', 'anual', 'fixo')),
  ADD COLUMN total           numeric(16,2) CHECK (total IS NULL OR total >= 0);

-- Bem reservado (contrato assinado): quantidade, valor e periodicidade são o que o cliente assinou. Não mudam.
CREATE OR REPLACE FUNCTION loc_item_valor_travado() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.travado AND (NEW.quantidade IS DISTINCT FROM OLD.quantidade
                      OR NEW.valor_unitario IS DISTINCT FROM OLD.valor_unitario
                      OR NEW.periodicidade IS DISTINCT FROM OLD.periodicidade) THEN
    RAISE EXCEPTION 'Bem reservado por contrato assinado: quantidade e valor não mudam. Cancele o contrato e faça outro.'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER loc_item_valor_travado BEFORE UPDATE OF quantidade, valor_unitario, periodicidade ON loc_contrato_item
  FOR EACH ROW EXECUTE FUNCTION loc_item_valor_travado();

-- RLS por empresa: mesma política das tabelas transacionais.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['loc_preco']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
       WITH CHECK (company_id = ANY (mooduo_allowed_companies()))',
      t || '_company', t);
  END LOOP;
END $$;
