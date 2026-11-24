-- PDV base: caixa por terminal, sessão, venda, pagamento e permissão de cancelamento.
-- O caixa é o terminal da empresa. Quem entra opera o caixa aberto naquele terminal.
-- Crediário aponta para a fatura (fin.movimento) e a parcela em aberto (fin.parcela).
-- documento_fiscal_id fica pronto para a NFC-e; o comprovante desta etapa é não fiscal.

CREATE TABLE fin_caixa (
  id                  uuid PRIMARY KEY,
  company_id          uuid NOT NULL REFERENCES core_company(id),
  codigo              text NOT NULL,
  nome                text NOT NULL,
  ativo               boolean NOT NULL DEFAULT true,
  balanca_ativa       boolean NOT NULL DEFAULT false,
  balanca_protocolo   text NOT NULL DEFAULT 'manual'
                        CHECK (balanca_protocolo IN ('manual', 'toledo', 'filizola', 'urano', 'etiqueta')),
  balanca_porta       text,
  balanca_velocidade  integer NOT NULL DEFAULT 9600 CHECK (balanca_velocidade > 0),
  etiqueta_prefixo    text NOT NULL DEFAULT '2',
  origin_node_id      uuid,
  version             bigint NOT NULL DEFAULT 1,
  cloud_version       bigint,
  hlc                 text NOT NULL,
  sync_status         sync_status NOT NULL DEFAULT 'pending',
  local_created_at    timestamptz NOT NULL DEFAULT now(),
  local_updated_at    timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at     timestamptz,
  UNIQUE (company_id, codigo)
);

CREATE TABLE fin_sessao_caixa (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  caixa_id         uuid NOT NULL REFERENCES fin_caixa(id),
  estado           text NOT NULL DEFAULT 'aberta' CHECK (estado IN ('aberta', 'fechada')),
  fundo_troco      numeric(14,2) NOT NULL CHECK (fundo_troco >= 0),
  aberta_em        timestamptz NOT NULL DEFAULT now(),
  aberta_por       uuid REFERENCES core_user(id),
  fechada_em       timestamptz,
  fechada_por      uuid REFERENCES core_user(id),
  observacao       text,
  origin_node_id   uuid,
  version          bigint NOT NULL DEFAULT 1,
  cloud_version    bigint,
  hlc              text NOT NULL,
  sync_status      sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  CHECK (estado <> 'fechada' OR fechada_em IS NOT NULL)
);
-- um caixa aberto por terminal; o operador não é dono do caixa
CREATE UNIQUE INDEX fin_sessao_caixa_aberta ON fin_sessao_caixa (company_id, caixa_id) WHERE estado = 'aberta';

CREATE TABLE fin_movimento_caixa (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  sessao_id      uuid NOT NULL REFERENCES fin_sessao_caixa(id),
  tipo           text NOT NULL CHECK (tipo IN ('abertura', 'venda', 'suprimento', 'sangria', 'estorno', 'fechamento')),
  forma_id       uuid REFERENCES pgto_forma(id),
  valor          numeric(14,2) NOT NULL,
  usuario_id     uuid REFERENCES core_user(id),
  origem_modelo  text,
  origem_id      uuid,
  motivo         text,
  criado_em      timestamptz NOT NULL DEFAULT now(),
  origin_node_id uuid,
  version        bigint NOT NULL DEFAULT 1,
  cloud_version  bigint,
  hlc            text NOT NULL,
  sync_status    sync_status NOT NULL DEFAULT 'pending',
  local_created_at timestamptz NOT NULL DEFAULT now(),
  local_updated_at timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at  timestamptz,
  CHECK (
    (tipo = 'abertura' AND valor >= 0)
    OR tipo = 'fechamento'
    OR (tipo IN ('venda', 'suprimento', 'sangria', 'estorno') AND valor > 0)
  ),
  CHECK (tipo NOT IN ('sangria', 'suprimento') OR char_length(btrim(coalesce(motivo, ''))) >= 3)
);
CREATE INDEX fin_movimento_caixa_sessao ON fin_movimento_caixa (sessao_id, criado_em);

-- conferência do fechamento, uma linha por forma de pagamento
CREATE TABLE fin_sessao_forma (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  sessao_id      uuid NOT NULL REFERENCES fin_sessao_caixa(id) ON DELETE CASCADE,
  forma_id       uuid NOT NULL REFERENCES pgto_forma(id),
  valor_sistema  numeric(14,2) NOT NULL DEFAULT 0,
  valor_contado  numeric(14,2) NOT NULL DEFAULT 0,
  diferenca      numeric(14,2) GENERATED ALWAYS AS (valor_contado - valor_sistema) STORED,
  UNIQUE (sessao_id, forma_id)
);

CREATE TABLE pos_venda (
  id                  uuid PRIMARY KEY,
  company_id          uuid NOT NULL REFERENCES core_company(id),
  caixa_id            uuid NOT NULL REFERENCES fin_caixa(id),
  sessao_id           uuid REFERENCES fin_sessao_caixa(id),
  numero              text,
  estado              text NOT NULL DEFAULT 'rascunho'
                        CHECK (estado IN ('rascunho', 'suspensa', 'paga', 'cancelada', 'descartada')),
  modalidade          text NOT NULL DEFAULT 'balcao'
                        CHECK (modalidade IN ('balcao', 'salao', 'retirada', 'delivery')),
  cliente_id          uuid REFERENCES core_parceiro(id),
  cliente_documento   text,
  cliente_nome        text,
  usuario_id          uuid REFERENCES core_user(id),
  total_bruto         numeric(14,2) NOT NULL DEFAULT 0 CHECK (total_bruto >= 0),
  desconto_tipo       text NOT NULL DEFAULT 'nenhum' CHECK (desconto_tipo IN ('nenhum', 'percentual', 'valor')),
  desconto_percentual numeric(8,4) NOT NULL DEFAULT 0 CHECK (desconto_percentual >= 0 AND desconto_percentual <= 100),
  desconto_valor      numeric(14,2) NOT NULL DEFAULT 0 CHECK (desconto_valor >= 0),
  desconto            numeric(14,2) NOT NULL DEFAULT 0 CHECK (desconto >= 0),
  total_liquido       numeric(14,2) NOT NULL DEFAULT 0 CHECK (total_liquido >= 0),
  justificativa       text,
  suspensa_em         timestamptz,
  paga_em             timestamptz,
  cancelada_em        timestamptz,
  documento_fiscal_id uuid REFERENCES fiscal_emitido(id),
  origin_node_id      uuid,
  version             bigint NOT NULL DEFAULT 1,
  cloud_version       bigint,
  hlc                 text NOT NULL,
  sync_status         sync_status NOT NULL DEFAULT 'pending',
  local_created_at    timestamptz NOT NULL DEFAULT now(),
  local_updated_at    timestamptz NOT NULL DEFAULT now(),
  cloud_synced_at     timestamptz,
  CHECK (estado <> 'paga' OR (sessao_id IS NOT NULL AND paga_em IS NOT NULL)),
  CHECK (estado <> 'cancelada' OR (
    sessao_id IS NOT NULL
    AND char_length(btrim(coalesce(justificativa, ''))) BETWEEN 15 AND 255
  ))
);
CREATE UNIQUE INDEX pos_venda_numero ON pos_venda (company_id, numero) WHERE numero IS NOT NULL;
CREATE UNIQUE INDEX pos_venda_rascunho_terminal ON pos_venda (company_id, caixa_id) WHERE estado = 'rascunho';
CREATE INDEX pos_venda_sessao ON pos_venda (sessao_id, local_created_at);
CREATE INDEX pos_venda_suspensa ON pos_venda (company_id, caixa_id) WHERE estado = 'suspensa';

CREATE TABLE pos_venda_item (
  id                   uuid PRIMARY KEY,
  company_id           uuid NOT NULL REFERENCES core_company(id),
  venda_id             uuid NOT NULL REFERENCES pos_venda(id) ON DELETE CASCADE,
  sequencia            integer NOT NULL DEFAULT 10,
  produto_id           uuid NOT NULL REFERENCES core_produto(id),
  descricao            text NOT NULL,
  codigo               text,
  gtin                 text,
  uom                  text NOT NULL DEFAULT 'un',
  pesado               boolean NOT NULL DEFAULT false,
  quantidade           numeric(16,3) NOT NULL CHECK (quantidade > 0),
  origem_quantidade    text NOT NULL DEFAULT 'digitada'
                         CHECK (origem_quantidade IN ('digitada', 'balanca', 'etiqueta')),
  leitura_balanca      text,
  balanca_estavel      boolean NOT NULL DEFAULT false,
  preco_unitario       numeric(14,2) NOT NULL CHECK (preco_unitario >= 0),
  desconto_tipo        text NOT NULL DEFAULT 'nenhum' CHECK (desconto_tipo IN ('nenhum', 'percentual', 'valor')),
  desconto_percentual  numeric(8,4) NOT NULL DEFAULT 0 CHECK (desconto_percentual >= 0 AND desconto_percentual <= 100),
  desconto_valor       numeric(14,2) NOT NULL DEFAULT 0 CHECK (desconto_valor >= 0),
  desconto             numeric(14,2) NOT NULL DEFAULT 0 CHECK (desconto >= 0),
  subtotal             numeric(14,2) NOT NULL DEFAULT 0 CHECK (subtotal >= 0)
);
CREATE INDEX pos_venda_item_venda ON pos_venda_item (venda_id, sequencia);

CREATE TABLE pos_pagamento (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  venda_id        uuid NOT NULL REFERENCES pos_venda(id) ON DELETE CASCADE,
  forma_id        uuid NOT NULL REFERENCES pgto_forma(id),
  valor           numeric(14,2) NOT NULL CHECK (valor > 0),
  valor_recebido  numeric(14,2) NOT NULL,
  troco           numeric(14,2) NOT NULL DEFAULT 0,
  movimento_id    uuid REFERENCES fin_movimento(id),
  parcela_id      uuid REFERENCES fin_parcela(id),
  nsu             text,
  autorizacao     text,
  criado_em       timestamptz NOT NULL DEFAULT now(),
  CHECK (valor_recebido >= valor),
  CHECK (troco >= 0 AND troco = valor_recebido - valor)
);
CREATE INDEX pos_pagamento_venda ON pos_pagamento (venda_id);

-- o grupo de acesso define se a pessoa pode cancelar e se pode autorizar desconto acima do limite
CREATE TABLE pos_regra_grupo (
  id                      uuid PRIMARY KEY,
  grupo_id                uuid NOT NULL UNIQUE REFERENCES acesso_grupo(id) ON DELETE CASCADE,
  pode_cancelar           boolean NOT NULL DEFAULT false,
  pode_autorizar_desconto boolean NOT NULL DEFAULT false
);

CREATE TABLE pos_log (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  tipo          text NOT NULL CHECK (tipo IN (
                  'cancelamento', 'desconto', 'sangria', 'suprimento', 'abertura', 'fechamento')),
  venda_id      uuid REFERENCES pos_venda(id) ON DELETE SET NULL,
  sessao_id     uuid REFERENCES fin_sessao_caixa(id) ON DELETE SET NULL,
  usuario_id    uuid REFERENCES core_user(id),
  justificativa text,
  detalhe       jsonb NOT NULL DEFAULT '{}',
  criado_em     timestamptz NOT NULL DEFAULT now(),
  CHECK (tipo <> 'cancelamento' OR char_length(btrim(coalesce(justificativa, ''))) BETWEEN 15 AND 255)
);
CREATE INDEX pos_log_venda ON pos_log (company_id, criado_em);

CREATE OR REPLACE FUNCTION pos_venda_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.estado = 'paga' AND NEW.estado NOT IN ('paga', 'cancelada') THEN
    RAISE EXCEPTION 'Venda paga só pode ser cancelada, com justificativa.';
  END IF;
  IF OLD.estado IN ('paga', 'cancelada') AND (
       NEW.total_liquido IS DISTINCT FROM OLD.total_liquido
    OR NEW.total_bruto IS DISTINCT FROM OLD.total_bruto
    OR NEW.company_id IS DISTINCT FROM OLD.company_id
    OR NEW.caixa_id IS DISTINCT FROM OLD.caixa_id
  ) THEN
    RAISE EXCEPTION 'Venda % já foi encerrada. Os valores não podem mudar.', OLD.id;
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER trg_pos_venda_imutavel
  BEFORE UPDATE ON pos_venda
  FOR EACH ROW EXECUTE FUNCTION pos_venda_imutavel();

CREATE OR REPLACE FUNCTION pos_venda_nao_apaga() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.estado IN ('paga', 'cancelada') THEN
    RAISE EXCEPTION 'Venda encerrada não pode ser apagada. Cancele com justificativa.';
  END IF;
  RETURN OLD;
END $$;

CREATE TRIGGER trg_pos_venda_nao_apaga
  BEFORE DELETE ON pos_venda
  FOR EACH ROW EXECUTE FUNCTION pos_venda_nao_apaga();

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'fin_caixa', 'fin_sessao_caixa', 'fin_movimento_caixa', 'fin_sessao_forma',
    'pos_venda', 'pos_venda_item', 'pos_pagamento', 'pos_log'
  ] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format(
      'CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
       WITH CHECK (company_id = ANY (mooduo_allowed_companies()))',
      t || '_company', t);
  END LOOP;
END $$;
