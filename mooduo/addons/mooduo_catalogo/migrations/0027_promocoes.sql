-- Campanhas da empresa. O preço padrão do produto não é alterado.
CREATE TABLE IF NOT EXISTS catalogo_promocao (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  nome text NOT NULL,
  estado text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho','liberada','pausada','encerrada','cancelada')),
  inicio timestamptz NOT NULL,
  fim timestamptz NOT NULL CHECK (fim > inicio),
  tipo text NOT NULL CHECK (tipo IN ('percentual','valor','preco','progressivo','brinde')),
  valor numeric(16,2) NOT NULL DEFAULT 0 CHECK (valor >= 0),
  leve integer NOT NULL DEFAULT 0 CHECK (leve >= 0),
  pague integer NOT NULL DEFAULT 0 CHECK (pague >= 0),
  canal_pdv boolean NOT NULL DEFAULT true,
  canal_vendas boolean NOT NULL DEFAULT true,
  canal_ecommerce boolean NOT NULL DEFAULT true,
  prioridade integer NOT NULL DEFAULT 10,
  acumulavel boolean NOT NULL DEFAULT false,
  valor_minimo_pedido numeric(16,2) NOT NULL DEFAULT 0 CHECK (valor_minimo_pedido >= 0),
  grupo_cliente_id uuid REFERENCES clientes_grupo(id),
  forma_pagamento_id uuid REFERENCES pgto_forma(id),
  cupom text,
  observacao text,
  criado_em timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT catalogo_promocao_canais CHECK (canal_pdv OR canal_vendas OR canal_ecommerce),
  CONSTRAINT catalogo_promocao_beneficio CHECK (
      (tipo='percentual' AND valor>0 AND valor<100) OR
      (tipo IN ('valor','preco') AND valor>0) OR
      (tipo='progressivo' AND leve>pague AND pague>0) OR tipo='brinde'),
  UNIQUE(company_id,id)
);
CREATE INDEX IF NOT EXISTS catalogo_promocao_vigencia ON catalogo_promocao(company_id,estado,inicio,fim,prioridade);

CREATE TABLE IF NOT EXISTS catalogo_promocao_regra (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  promocao_id uuid NOT NULL,
  produto_id uuid REFERENCES core_produto(id),
  categoria_id uuid REFERENCES catalogo_categoria(id),
  quantidade_minima numeric(16,3) NOT NULL DEFAULT 1 CHECK (quantidade_minima>0),
  preco_minimo numeric(16,2) NOT NULL DEFAULT 0.01 CHECK (preco_minimo>0),
  margem_minima numeric(9,4) NOT NULL DEFAULT 0 CHECK (margem_minima>=0 AND margem_minima<100),
  limite_itens numeric(16,3) CHECK (limite_itens IS NULL OR limite_itens>0),
  produto_brinde_id uuid REFERENCES core_produto(id),
  quantidade_brinde numeric(16,3) CHECK (quantidade_brinde IS NULL OR quantidade_brinde>0),
  FOREIGN KEY(company_id,promocao_id) REFERENCES catalogo_promocao(company_id,id) ON DELETE RESTRICT,
  CHECK ((produto_id IS NULL) <> (categoria_id IS NULL))
);
CREATE INDEX IF NOT EXISTS catalogo_promocao_regra_campanha ON catalogo_promocao_regra(company_id,promocao_id);
CREATE UNIQUE INDEX IF NOT EXISTS catalogo_promocao_regra_prod ON catalogo_promocao_regra(promocao_id,produto_id)
  WHERE produto_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS catalogo_promocao_regra_cat ON catalogo_promocao_regra(promocao_id,categoria_id)
  WHERE categoria_id IS NOT NULL;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['catalogo_promocao','catalogo_promocao_regra'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies())) '
      'WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
