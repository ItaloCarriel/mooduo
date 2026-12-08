-- mooduo_email 0.1.0 — serviço de e-mail: servidor SMTP por empresa, modelos, fila, anexos, log e descadastro (LGPD).
-- Estado local do nó: nada daqui é publicado na outbox. A senha do SMTP fica cifrada (Fernet, chave do MOODUO_SECRET_KEY).

CREATE TABLE email_servidor (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  nome             text NOT NULL,
  provedor         text NOT NULL DEFAULT 'outro',
  host             text NOT NULL,
  porta            integer NOT NULL DEFAULT 587,
  seguranca        text NOT NULL DEFAULT 'starttls' CHECK (seguranca IN ('starttls', 'ssl', 'nenhuma')),
  verificar_tls    boolean NOT NULL DEFAULT true,
  usuario          text,
  senha_enc        text,
  tem_senha        boolean NOT NULL DEFAULT false,
  remetente_email  text NOT NULL,
  remetente_nome   text,
  responder_para   text,
  limite_por_minuto integer NOT NULL DEFAULT 30,
  ativo            boolean NOT NULL DEFAULT true,
  ultimo_teste_em  timestamptz,
  ultimo_teste     text
);
-- uma configuração ativa por empresa
CREATE UNIQUE INDEX email_servidor_ativo ON email_servidor (company_id) WHERE ativo;

CREATE TABLE email_modelo (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  codigo       text NOT NULL,
  nome         text NOT NULL,
  categoria    text NOT NULL DEFAULT 'aviso',
  assunto      text NOT NULL,
  corpo_html   text,
  corpo_texto  text,
  marketing    boolean NOT NULL DEFAULT false,
  variaveis    text,
  ativo        boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX email_modelo_codigo ON email_modelo (company_id, codigo) WHERE ativo;

CREATE TABLE email_mensagem (
  id                 uuid PRIMARY KEY,
  company_id         uuid NOT NULL REFERENCES core_company(id),
  estado             text NOT NULL DEFAULT 'fila'
                     CHECK (estado IN ('rascunho', 'fila', 'enviando', 'enviado', 'erro', 'cancelado')),
  modelo_codigo      text,
  categoria          text NOT NULL DEFAULT 'aviso',
  marketing          boolean NOT NULL DEFAULT false,
  para               text NOT NULL,
  cc                 text,
  bcc                text,
  responder_para     text,
  assunto            text NOT NULL,
  corpo_html         text,
  corpo_texto        text,
  origem_modelo      text,
  origem_id          uuid,
  tentativas         integer NOT NULL DEFAULT 0,
  max_tentativas     integer NOT NULL DEFAULT 6,
  proxima_tentativa  timestamptz,
  ultimo_erro        text,
  servidor_usado     text,
  message_id         text,
  criado_em          timestamptz NOT NULL DEFAULT now(),
  enviado_em         timestamptz,
  usuario            text
);
CREATE INDEX email_mensagem_fila ON email_mensagem (estado, proxima_tentativa) WHERE estado = 'fila';
CREATE INDEX email_mensagem_empresa ON email_mensagem (company_id, criado_em DESC);
CREATE INDEX email_mensagem_origem ON email_mensagem (company_id, origem_modelo, origem_id);

CREATE TABLE email_anexo (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  mensagem_id  uuid NOT NULL REFERENCES email_mensagem(id) ON DELETE CASCADE,
  nome         text NOT NULL,
  mimetype     text NOT NULL DEFAULT 'application/octet-stream',
  tamanho      integer NOT NULL DEFAULT 0,
  conteudo     bytea NOT NULL
);
CREATE INDEX email_anexo_mensagem ON email_anexo (mensagem_id);

CREATE TABLE email_log (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  mensagem_id  uuid NOT NULL REFERENCES email_mensagem(id) ON DELETE CASCADE,
  momento      timestamptz NOT NULL DEFAULT now(),
  evento       text NOT NULL,
  detalhe      text
);
CREATE INDEX email_log_mensagem ON email_log (mensagem_id, momento);

CREATE TABLE email_descadastro (
  id           uuid PRIMARY KEY,
  company_id   uuid NOT NULL REFERENCES core_company(id),
  email        text NOT NULL,
  origem       text NOT NULL DEFAULT 'link',
  motivo       text,
  criado_em    timestamptz NOT NULL DEFAULT now(),
  ativo        boolean NOT NULL DEFAULT true
);
CREATE UNIQUE INDEX email_descadastro_email ON email_descadastro (company_id, lower(email)) WHERE ativo;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['email_servidor', 'email_modelo', 'email_mensagem', 'email_anexo', 'email_log',
                           'email_descadastro'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON %I', t || '_company', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY (mooduo_allowed_companies())) '
                   'WITH CHECK (company_id = ANY (mooduo_allowed_companies()))', t || '_company', t);
  END LOOP;
END $$;
