CREATE TABLE infinitepay_config (
 id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
 nome text NOT NULL, handle text NOT NULL, segredo_ref text NOT NULL,
 diario_id uuid NOT NULL REFERENCES fin_diario(id), url_publica text NOT NULL,
 ativo boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX infinitepay_config_ativa ON infinitepay_config(company_id) WHERE ativo;
CREATE TABLE infinitepay_cobranca (
 id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
 referencia text NOT NULL UNIQUE, linha_id uuid NOT NULL REFERENCES fin_movimento_linha(id),
 config_id uuid NOT NULL REFERENCES infinitepay_config(id),
 handle text NOT NULL, segredo_ref text NOT NULL, diario_id uuid NOT NULL REFERENCES fin_diario(id),
 valor_centavos integer NOT NULL CHECK(valor_centavos >= 100),
 estado text NOT NULL DEFAULT 'fila' CHECK(estado IN ('fila','enviando','incerta','aberta','baixada','divergencia')),
 url text, corpo jsonb NOT NULL, expira_em timestamptz NOT NULL,
 criado_em timestamptz NOT NULL DEFAULT now(),
 pagamento_id uuid REFERENCES fin_movimento(id), detalhe text
);
CREATE UNIQUE INDEX infinitepay_titulo_ativo ON infinitepay_cobranca(company_id, linha_id)
 WHERE estado IN ('fila','enviando','incerta','aberta','divergencia');
CREATE TABLE infinitepay_evento (
 id uuid PRIMARY KEY, company_id uuid NOT NULL REFERENCES core_company(id),
 cobranca_id uuid NOT NULL REFERENCES infinitepay_cobranca(id),
 transaction_nsu text NOT NULL, slug text NOT NULL,
 estado text NOT NULL DEFAULT 'fila' CHECK(estado IN ('fila','concluido','divergencia')),
 tentativas integer NOT NULL DEFAULT 0, proxima_em timestamptz NOT NULL DEFAULT now(),
 confirmado jsonb, pagamento_id uuid REFERENCES fin_movimento(id), detalhe text,
 UNIQUE(company_id, cobranca_id, transaction_nsu, slug)
);
CREATE UNIQUE INDEX infinitepay_transacao_baixada ON infinitepay_evento(company_id, transaction_nsu)
 WHERE pagamento_id IS NOT NULL;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['infinitepay_config','infinitepay_cobranca','infinitepay_evento'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
  EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY(mooduo_allowed_companies())) '
   'WITH CHECK (company_id = ANY(mooduo_allowed_companies()))', t || '_company', t);
 END LOOP;
END $$;
