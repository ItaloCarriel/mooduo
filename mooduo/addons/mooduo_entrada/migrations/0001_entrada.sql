-- mooduo_entrada 0.1.0 — entrada de mercadoria por NF-e: estoque mínimo, nota de entrada, itens, parcelas e conferência.
-- Tudo por empresa (RLS FORCE), como o resto dos dados transacionais do nó.

CREATE TABLE estoque_ponto (
  id         uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  nome       text NOT NULL,
  padrao     boolean NOT NULL DEFAULT false,
  ativo      boolean NOT NULL DEFAULT true,
  UNIQUE (company_id, nome)
);

-- Movimento de estoque: só se acrescenta (corrigir = lançar o contrário, ligado ao original).
CREATE TABLE estoque_movimento (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  ponto_id       uuid NOT NULL REFERENCES estoque_ponto(id),
  produto_id     uuid NOT NULL REFERENCES core_produto(id),
  tipo           text NOT NULL CHECK (tipo IN ('entrada', 'saida', 'estorno')),
  quantidade     numeric(16,4) NOT NULL CHECK (quantidade <> 0),   -- entrada +, saída/estorno de entrada −
  custo_unitario numeric(16,6),
  lote           text,
  fabricacao     date,
  validade       date,
  origem         text NOT NULL,
  origem_id      uuid,
  chave          text,
  estornado_de   uuid REFERENCES estoque_movimento(id),
  criado_em      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX estoque_movimento_produto ON estoque_movimento (company_id, produto_id, ponto_id);
CREATE UNIQUE INDEX estoque_movimento_estorno ON estoque_movimento (estornado_de) WHERE estornado_de IS NOT NULL;

CREATE TABLE entrada_nota (
  id                 uuid PRIMARY KEY,
  company_id         uuid NOT NULL REFERENCES core_company(id),
  documento_id       uuid REFERENCES dfe_documento(id),
  chave              text NOT NULL,
  numero             text,
  serie              text,
  emissao            timestamptz,
  natureza_xml       text,
  cfop_xml           text,
  emit_cnpj          text,
  emit_nome          text,
  emit_fantasia      text,
  emit_ie            text,
  emit_endereco      text,
  emit_fone          text,
  fornecedor_id      uuid REFERENCES core_parceiro(id),
  totais             jsonb NOT NULL DEFAULT '{}',
  duplicatas         jsonb NOT NULL DEFAULT '[]',
  pagamentos         jsonb NOT NULL DEFAULT '[]',
  transporte         jsonb NOT NULL DEFAULT '{}',
  xml                text,
  -- como a empresa lança a entrada (o CFOP do XML é só consulta)
  cfop_entrada       text,
  natureza_entrada   text,
  tipo_nota          text,
  forma_pgto_sped    text,
  data_entrega       date,
  responsavel        text,
  tipo_conta         text,
  grupo_despesa      text,
  subgrupo_despesa   text,
  ponto_id           uuid REFERENCES estoque_ponto(id),
  rateio_frete_modo  text NOT NULL DEFAULT 'valor' CHECK (rateio_frete_modo IN ('valor', 'percentual')),
  rateio_frete       numeric(14,4) NOT NULL DEFAULT 0,
  rateio_outras_modo text NOT NULL DEFAULT 'valor' CHECK (rateio_outras_modo IN ('valor', 'percentual')),
  rateio_outras      numeric(14,4) NOT NULL DEFAULT 0,
  atualizar_cadastro boolean NOT NULL DEFAULT false,
  atualizar_ncm      boolean NOT NULL DEFAULT false,
  atualizar_cest     boolean NOT NULL DEFAULT false,
  atualizar_precos   boolean NOT NULL DEFAULT false,
  fatura_adiada      boolean NOT NULL DEFAULT false,
  estado             text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho', 'confirmada', 'estornada', 'cancelada')),
  criado_em          timestamptz NOT NULL DEFAULT now(),
  confirmado_em      timestamptz
);
-- a mesma chave não entra duas vezes (só volta a poder entrar se a anterior foi estornada ou cancelada)
CREATE UNIQUE INDEX entrada_nota_chave ON entrada_nota (company_id, chave) WHERE estado IN ('rascunho', 'confirmada');
CREATE INDEX entrada_nota_busca ON entrada_nota (company_id, emissao DESC);

CREATE TABLE entrada_item (
  id                   uuid PRIMARY KEY,
  company_id           uuid NOT NULL REFERENCES core_company(id),
  nota_id              uuid NOT NULL REFERENCES entrada_nota(id) ON DELETE CASCADE,
  n                    integer NOT NULL,
  codigo_fornecedor    text,
  gtin                 text,
  descricao            text,
  ncm                  text,
  cest                 text,
  cfop_xml             text,
  cfop_entrada         text,
  origem               text,
  unidade              text,
  qtd_comprada         numeric(16,4) NOT NULL DEFAULT 0,
  valor_unitario       numeric(18,6) NOT NULL DEFAULT 0,
  valor_total          numeric(14,2) NOT NULL DEFAULT 0,
  desconto             numeric(14,2) NOT NULL DEFAULT 0,
  produto_id           uuid REFERENCES core_produto(id),
  conversao            text NOT NULL DEFAULT 'nenhuma' CHECK (conversao IN ('nenhuma', 'multiplicar')),
  qtd_embalagem        numeric(16,4) NOT NULL DEFAULT 1,
  qtd_estoque          numeric(16,4) NOT NULL DEFAULT 0,
  preco_recalculado    boolean NOT NULL DEFAULT false,
  custo_unitario       numeric(18,6),
  varejo_atual         numeric(14,2),
  varejo_sugerido      numeric(14,2),
  atacado_atual        numeric(14,2),
  atacado_sugerido     numeric(14,2),
  frete_rateado        numeric(14,2) NOT NULL DEFAULT 0,
  outras_rateado       numeric(14,2) NOT NULL DEFAULT 0,
  impostos             jsonb NOT NULL DEFAULT '{}',
  adicionais           jsonb NOT NULL DEFAULT '{}',
  UNIQUE (nota_id, n)
);

CREATE TABLE entrada_parcela (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  nota_id          uuid REFERENCES entrada_nota(id),
  chave            text NOT NULL,
  numero           text NOT NULL,
  vencimento       date,
  valor            numeric(14,2) NOT NULL,
  fornecedor_id    uuid REFERENCES core_parceiro(id),
  grupo_despesa    text,
  subgrupo_despesa text,
  tipo_conta       text,
  situacao         text NOT NULL DEFAULT 'aberta' CHECK (situacao IN ('aberta', 'paga', 'cancelada')),
  criado_em        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, chave, numero)
);

CREATE TABLE entrada_conferencia (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  nota_id          uuid NOT NULL UNIQUE REFERENCES entrada_nota(id),
  chave            text NOT NULL,
  numero           text,
  fornecedor_nome  text,
  estado           text NOT NULL DEFAULT 'aberta' CHECK (estado IN ('aberta', 'conferida', 'devolvida', 'estornada', 'cancelada')),
  responsavel      text,
  criado_em        timestamptz NOT NULL DEFAULT now(),
  conferida_em     timestamptz
);

CREATE TABLE entrada_conferencia_item (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  conferencia_id uuid NOT NULL REFERENCES entrada_conferencia(id) ON DELETE CASCADE,
  item_id        uuid NOT NULL REFERENCES entrada_item(id),
  codigo         text,
  descricao      text,
  unidade        text,
  qtd_nota       numeric(16,4) NOT NULL,
  qtd_contada    numeric(16,4)
);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['estoque_ponto', 'estoque_movimento', 'entrada_nota', 'entrada_item', 'entrada_parcela',
                           'entrada_conferencia', 'entrada_conferencia_item'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
                    WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
