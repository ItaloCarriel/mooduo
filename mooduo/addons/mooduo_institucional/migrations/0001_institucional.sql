-- mooduo_institucional 0.1.0: dados do site da Mooduo na base central.
-- Só cria tabelas novas. Reverso em migrations_reverso/0001_reverso.sql.
--
-- O banco garante: documento publicado não muda nem se apaga; publicação não se apaga;
-- um cadastro de dados públicos e um rodapé por empresa.

CREATE TABLE inst_dados (
  id                      uuid PRIMARY KEY,
  company_id              uuid NOT NULL UNIQUE REFERENCES core_company(id),
  whatsapp                text,
  email_publico           text,
  telefone_publico        text,
  mostrar_endereco        boolean NOT NULL DEFAULT false,
  encarregado_nome        text,
  encarregado_email       text,
  encarregado_canal       text,
  encarregado_designado   date,
  demo_url                text,
  mostrar_entrar          boolean NOT NULL DEFAULT true,
  teste_ativo             boolean NOT NULL DEFAULT true,
  teste_dias              integer NOT NULL DEFAULT 3 CHECK (teste_dias >= 0 AND teste_dias <= 90),
  rede_instagram          text,
  rede_linkedin           text,
  rede_youtube            text
);

CREATE TABLE inst_ramo (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  atividade     text NOT NULL,
  rotulo        text NOT NULL,
  linha_1       text,
  linha_2       text,
  linha_3       text,
  ordem         integer NOT NULL DEFAULT 10,
  visivel       boolean NOT NULL DEFAULT true,
  card          boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX inst_ramo_atividade ON inst_ramo (company_id, atividade);

CREATE TABLE inst_documento (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  tipo          text NOT NULL CHECK (tipo IN ('privacidade', 'termos')),
  numero        integer NOT NULL CHECK (numero > 0),
  texto         text NOT NULL,
  vigente_de    date NOT NULL,
  publicado_em  timestamptz,
  sha256        text,
  UNIQUE (company_id, tipo, numero)
);
CREATE INDEX inst_documento_tipo ON inst_documento (company_id, tipo, vigente_de DESC);

CREATE TABLE inst_rodape (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL UNIQUE REFERENCES core_company(id),
  texto_legal   text
);

CREATE TABLE inst_rodape_link (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  rodape_id     uuid NOT NULL REFERENCES inst_rodape(id) ON DELETE CASCADE,
  rotulo        text NOT NULL,
  url           text NOT NULL,
  ordem         integer NOT NULL DEFAULT 10
);

CREATE TABLE inst_publicacao (
  id            uuid PRIMARY KEY,
  company_id    uuid NOT NULL REFERENCES core_company(id),
  numero        integer NOT NULL CHECK (numero > 0),
  criado_em     timestamptz NOT NULL DEFAULT now(),
  criado_por    uuid REFERENCES core_user(id),
  vigente       boolean NOT NULL DEFAULT false,
  purge         text NOT NULL DEFAULT 'ok' CHECK (purge IN ('pendente', 'ok', 'falhou')),
  sha256        text NOT NULL,
  conteudo      jsonb NOT NULL,
  UNIQUE (company_id, numero)
);
CREATE INDEX inst_publicacao_vigente ON inst_publicacao (company_id) WHERE vigente;

-- Documento publicado: não muda o texto nem a vigência, e não se apaga.
CREATE FUNCTION inst_documento_trava() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.publicado_em IS NOT NULL THEN
      RAISE EXCEPTION 'Documento publicado não se apaga.' USING ERRCODE = 'check_violation';
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.publicado_em IS NOT NULL AND (
       NEW.texto IS DISTINCT FROM OLD.texto
    OR NEW.numero IS DISTINCT FROM OLD.numero
    OR NEW.tipo IS DISTINCT FROM OLD.tipo
    OR NEW.vigente_de IS DISTINCT FROM OLD.vigente_de
    OR NEW.sha256 IS DISTINCT FROM OLD.sha256
    OR NEW.publicado_em IS DISTINCT FROM OLD.publicado_em
    OR NEW.company_id IS DISTINCT FROM OLD.company_id) THEN
    RAISE EXCEPTION 'Documento publicado não muda.' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER inst_documento_trava BEFORE UPDATE OR DELETE ON inst_documento
  FOR EACH ROW EXECUTE FUNCTION inst_documento_trava();

-- Publicação: não se apaga (reverter aponta outra como vigente).
CREATE FUNCTION inst_publicacao_trava() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Publicação não se apaga: use Reverter.' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.company_id IS DISTINCT FROM OLD.company_id
     OR NEW.numero IS DISTINCT FROM OLD.numero
     OR NEW.conteudo IS DISTINCT FROM OLD.conteudo
     OR NEW.sha256 IS DISTINCT FROM OLD.sha256
     OR NEW.criado_em IS DISTINCT FROM OLD.criado_em THEN
    RAISE EXCEPTION 'Publicação gravada não muda o conteúdo.' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER inst_publicacao_trava BEFORE UPDATE OR DELETE ON inst_publicacao
  FOR EACH ROW EXECUTE FUNCTION inst_publicacao_trava();

-- O papel mooduo_site (INSERT só em lead e consentimento) é criado pelo operador do banco,
-- fora desta migração: o usuário da aplicação não tem CREATEROLE.
--   CREATE ROLE mooduo_site NOLOGIN;
--   GRANT INSERT ON crm_lead, crm_lead_consentimento TO mooduo_site;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['inst_dados', 'inst_ramo', 'inst_documento', 'inst_rodape',
                           'inst_rodape_link', 'inst_publicacao']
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
