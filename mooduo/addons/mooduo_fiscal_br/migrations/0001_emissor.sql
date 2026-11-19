-- mooduo_fiscal_br 0.1.0 (idempotente: criada antes sob o nome mooduo_fiscal_emissor, já aplicada em bancos de desenvolvimento) — documentos fiscais EMITIDOS, eventos e tentativas.
-- Estado local do nó: nada daqui é publicado na outbox. XML autorizado nunca é apagado.

CREATE TABLE IF NOT EXISTS fiscal_emitido (
  id              uuid PRIMARY KEY,
  company_id      uuid NOT NULL REFERENCES core_company(id),
  documento       text NOT NULL CHECK (documento IN ('nfe','nfce','cte','mdfe','nfse_nacional')),
  chave           text NOT NULL,                -- chave de acesso (ou id da NFS-e)
  modelo          integer,
  ambiente        integer NOT NULL CHECK (ambiente IN (1,2)),
  serie           integer,
  numero          bigint,
  situacao        text NOT NULL DEFAULT 'rascunho'
                  CHECK (situacao IN ('rascunho','assinada','autorizada','denegada','rejeitada','cancelada','inutilizada')),
  cstat           integer,
  motivo          text,
  protocolo       text,
  tp_emis         integer DEFAULT 1,
  pacote_xsd      text,                         -- pacote/versão do leiaute usado (rastreabilidade)
  xml_assinado    text,
  xml_autorizado  text,                         -- procNFe/procCTe/... (o que vale como documento)
  origem_modelo   text,                         -- ex.: fatura.venda
  origem_id       uuid,
  criado_em       timestamptz NOT NULL DEFAULT now(),
  atualizado_em   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, documento, chave)         -- idempotência: a mesma chave nunca vira dois registros
);
CREATE INDEX IF NOT EXISTS fiscal_emitido_situacao ON fiscal_emitido (company_id, situacao, criado_em DESC);
CREATE INDEX IF NOT EXISTS fiscal_emitido_origem ON fiscal_emitido (origem_modelo, origem_id);

CREATE TABLE IF NOT EXISTS fiscal_evento (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  documento    text NOT NULL,
  chave        text NOT NULL,
  tp_evento    text NOT NULL,                   -- 110111 cancelamento, 110110 CC-e, 'inutilizacao'...
  n_seq        integer NOT NULL DEFAULT 1,
  cstat        integer,
  motivo       text,
  protocolo    text,
  xml          text,
  momento      timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, documento, chave, tp_evento, n_seq)
);

CREATE TABLE IF NOT EXISTS fiscal_tentativa (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  documento   text NOT NULL,
  chave       text NOT NULL,
  etapa       text NOT NULL,                    -- autorizacao | consulta | evento | inutilizacao ...
  cstat       integer,
  motivo      text,
  http        integer,                          -- quantas chamadas HTTP (retentativas incluídas)
  momento     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS fiscal_tentativa_chave ON fiscal_tentativa (company_id, chave, momento DESC);

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['fiscal_emitido','fiscal_evento','fiscal_tentativa'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies()))
                    WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
