-- mooduo_institucional 0.1.0: site da Mooduo (base central). Dados públicos (um por empresa), ramos do site, documentos
-- legais (imutáveis depois de publicados) e o registro das publicações do snapshot. Só cria tabelas novas. Reverso em
-- migrations_reverso/0001_reverso.sql.
--
-- O que o banco garante (além do ORM, que dá a mensagem amigável antes):
--   * um registro de dados públicos por empresa;
--   * documento publicado não muda nem é apagado (nova versão = novo número);
--   * publicação não é apagada e só muda a situação.

CREATE TABLE inst_dados (
  id                uuid PRIMARY KEY,
  company_id        uuid NOT NULL REFERENCES core_company(id),
  whatsapp          text,
  email_publico     text CHECK (email_publico IS NULL OR email_publico ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$'),
  telefone_publico  text,
  mostrar_endereco  boolean NOT NULL DEFAULT false,
  encarregado_nome  text,
  encarregado_email text CHECK (encarregado_email IS NULL OR encarregado_email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$'),
  encarregado_canal text,
  link_demo         text,
  link_entrar       text,
  redes             text,
  atualizado_em     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id)
);

CREATE TABLE inst_ramo (
  id          uuid PRIMARY KEY,
  company_id  uuid NOT NULL REFERENCES core_company(id),
  ramo        text NOT NULL CHECK (ramo ~ '^[a-z0-9._-]+$'),
  rotulo      text NOT NULL CHECK (btrim(rotulo) <> ''),
  ja_vem      text,
  ordem       integer NOT NULL DEFAULT 10,
  visivel     boolean NOT NULL DEFAULT false,
  UNIQUE (company_id, ramo)
);

CREATE TABLE inst_documento (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  tipo          text NOT NULL CHECK (tipo IN ('privacidade', 'termos')),
  numero        integer NOT NULL CHECK (numero > 0),
  texto         text NOT NULL CHECK (btrim(texto) <> ''),
  vigente_de    date,
  publicado_em  timestamptz,
  sha256        text,
  criado_em     timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, tipo, numero)
);

CREATE TABLE inst_publicacao (
  id               uuid PRIMARY KEY,
  company_id       uuid NOT NULL REFERENCES core_company(id),
  numero           integer NOT NULL CHECK (numero > 0),
  criado_em        timestamptz NOT NULL DEFAULT now(),
  criado_por       text,
  situacao         text NOT NULL DEFAULT 'publicada' CHECK (situacao IN ('publicada', 'revertida')),
  manifesto_sha256 text NOT NULL,
  diretorio        text NOT NULL,
  UNIQUE (company_id, numero)
);

-- Documento publicado: não muda nem é apagado. Enquanto rascunho, pode mudar e ser apagado.
CREATE OR REPLACE FUNCTION inst_documento_trava() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.publicado_em IS NOT NULL THEN
      RAISE EXCEPTION 'documento publicado não pode ser apagado (publique uma versão nova)';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.publicado_em IS NOT NULL THEN
    RAISE EXCEPTION 'documento publicado não pode ser alterado (publique uma versão nova)';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER inst_documento_trava BEFORE UPDATE OR DELETE ON inst_documento
  FOR EACH ROW EXECUTE FUNCTION inst_documento_trava();

-- Publicação: não se apaga e só a situação muda (revertida).
CREATE OR REPLACE FUNCTION inst_publicacao_trava() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'publicação do site não pode ser apagada';
  END IF;
  IF (NEW.company_id, NEW.numero, NEW.criado_em, NEW.criado_por, NEW.manifesto_sha256, NEW.diretorio)
     IS DISTINCT FROM (OLD.company_id, OLD.numero, OLD.criado_em, OLD.criado_por, OLD.manifesto_sha256, OLD.diretorio) THEN
    RAISE EXCEPTION 'só a situação de uma publicação pode mudar';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE TRIGGER inst_publicacao_trava BEFORE UPDATE OR DELETE ON inst_publicacao
  FOR EACH ROW EXECUTE FUNCTION inst_publicacao_trava();

-- RLS por empresa (segunda barreira atrás da regra de registro do ORM): mesma política das tabelas transacionais.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['inst_dados', 'inst_ramo', 'inst_documento', 'inst_publicacao']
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
