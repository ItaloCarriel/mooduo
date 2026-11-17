-- mooduo_dfe 0.1.0 — distribuição de DF-e (NF-e e CT-e recebidas)
-- Estado local do nó: nada daqui é publicado na outbox.

CREATE TABLE dfe_ponteiro (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  servico          text NOT NULL CHECK (servico IN ('nfe','cte')),
  ult_nsu          text NOT NULL DEFAULT '000000000000000',
  max_nsu          text NOT NULL DEFAULT '000000000000000',
  ultima_consulta  timestamptz,
  proxima_consulta timestamptz,
  ultimo_cstat     integer,
  ultimo_motivo    text,
  UNIQUE (company_id, servico)
);

CREATE TABLE dfe_documento (
  id             uuid PRIMARY KEY,
  company_id     uuid NOT NULL REFERENCES core_company(id),
  servico        text NOT NULL CHECK (servico IN ('nfe','cte')),
  nsu            text NOT NULL,
  schema         text,
  tipo           text NOT NULL,
  chave          text NOT NULL DEFAULT '',
  cnpj_emitente  text,
  nome_emitente  text,
  numero         text,
  serie          text,
  valor          numeric(14,2),
  data_documento timestamptz,
  tp_evento      text NOT NULL DEFAULT '',
  n_seq_evento   text NOT NULL DEFAULT '',
  situacao       text,
  xml            text NOT NULL,
  sha256         text NOT NULL,
  baixado_em     timestamptz NOT NULL DEFAULT now(),
  manifestado_em timestamptz,
  manifestacao   text,
  UNIQUE (company_id, servico, nsu)
);
-- o mesmo documento pode chegar por NSU diferentes (eventos redistribuídos)
CREATE UNIQUE INDEX dfe_documento_chave ON dfe_documento (company_id, chave, tipo, tp_evento, n_seq_evento)
  WHERE chave <> '';
CREATE INDEX dfe_documento_data ON dfe_documento (company_id, data_documento DESC);
CREATE INDEX dfe_documento_tipo ON dfe_documento (company_id, tipo, manifestado_em);

CREATE TABLE dfe_erro (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  momento     timestamptz NOT NULL DEFAULT now(),
  etapa       text NOT NULL,   -- consulta | documento | gravacao | manifestacao | recuperacao
  nsu         text,
  chave       text,
  mensagem    text NOT NULL,
  detalhe     text,
  conteudo    text,            -- docZip ilegível, guardado para reprocessar sem falar de novo com a SEFAZ
  resolvido   boolean NOT NULL DEFAULT false
);
CREATE INDEX dfe_erro_pendentes ON dfe_erro (company_id, resolvido, momento DESC);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['dfe_ponteiro','dfe_documento','dfe_erro'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
                    WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
