-- mooduo_frete 0.2.0 — ficha de frete (CT-e) ligada à fatura de cliente.

CREATE TABLE IF NOT EXISTS frete_conhecimento (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  nome            text,
  estado          text NOT NULL DEFAULT 'rascunho' CHECK (estado IN ('rascunho','emitido','cancelado')),
  movimento_id    uuid REFERENCES fin_movimento(id),
  remetente_id    uuid REFERENCES core_parceiro(id),
  destinatario_id uuid REFERENCES core_parceiro(id),
  tomador         text NOT NULL DEFAULT '0' CHECK (tomador IN ('0','3')),
  cfop            text,
  natureza        text,
  valor_frete     numeric(16,2),
  pedagio         numeric(16,2),
  icms_cst        text NOT NULL DEFAULT '00' CHECK (icms_cst IN ('00','40','41','51')),
  icms_aliquota   numeric(8,4),
  rntrc           text,
  produto         text,
  carga_valor     numeric(16,2),
  carga_peso      numeric(16,4),
  unidade         text NOT NULL DEFAULT '01' CHECK (unidade IN ('01','02')),
  observacao      text,
  cte_chave       text,
  cte_protocolo   text,
  cte_situacao    text,
  cte_motivo      text
);
CREATE INDEX IF NOT EXISTS frete_conhecimento_mov ON frete_conhecimento (movimento_id);

CREATE TABLE IF NOT EXISTS frete_conhecimento_doc (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  conhecimento_id  uuid NOT NULL REFERENCES frete_conhecimento(id) ON DELETE CASCADE,
  sequencia        integer NOT NULL DEFAULT 10,
  emitido_id       uuid REFERENCES fiscal_emitido(id),
  tipo             text NOT NULL DEFAULT 'nfe',
  chave            text,
  valor            numeric(16,2),
  peso             numeric(16,4)
);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['frete_conhecimento','frete_conhecimento_doc'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
                    WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
