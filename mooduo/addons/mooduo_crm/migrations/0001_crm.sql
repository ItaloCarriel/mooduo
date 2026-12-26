-- mooduo_crm 0.1.0: CRM mínimo da base central da Mooduo (leads e consentimentos).
-- Só cria tabelas novas (nenhum dado existente muda). Reverso em migrations_reverso/0001_reverso.sql.
--
-- O que o banco garante (além do ORM, que dá a mensagem amigável antes):
--   * lead não se apaga: o pedido de exclusão do titular é a anonimização da linha (nome, e-mail, telefone e
--     mensagem viram NULL, a linha e as datas ficam); depois de anonimizado, nada disso volta a ser preenchido;
--   * consentimento é só leitura: não muda nem se apaga, e é sempre da mesma empresa do lead.

CREATE TABLE crm_lead (
  id                uuid PRIMARY KEY,
  company_id        uuid NOT NULL REFERENCES core_company(id),
  nome              text,
  email             text,
  telefone          text,
  empresa           text,
  ramo              text,
  mensagem          text CHECK (mensagem IS NULL OR length(mensagem) <= 2000),
  origem            text NOT NULL DEFAULT 'indicacao' CHECK (origem IN ('site', 'indicacao', 'teste')),
  plano_interesse   text,                   -- código do plano (pln_plano.codigo); texto: o CRM não depende dos planos
  estado            text NOT NULL DEFAULT 'novo' CHECK (estado IN ('novo', 'demo', 'proposta', 'fechado', 'perdido')),
  responsavel_id    uuid REFERENCES core_user(id),
  parceiro_id       uuid REFERENCES core_parceiro(id),
  ativo             boolean NOT NULL DEFAULT true,
  criado_em         timestamptz NOT NULL DEFAULT now(),
  anonimizado_em    timestamptz,
  CHECK (anonimizado_em IS NOT NULL OR (nome IS NOT NULL AND btrim(nome) <> '')),
  CHECK (anonimizado_em IS NULL OR (nome IS NULL AND email IS NULL AND telefone IS NULL AND empresa IS NULL
                                    AND mensagem IS NULL))
);
CREATE INDEX crm_lead_estado ON crm_lead (company_id, estado) WHERE ativo;
CREATE INDEX crm_lead_email ON crm_lead (company_id, lower(email)) WHERE email IS NOT NULL;

CREATE TABLE crm_lead_consentimento (
  id                uuid PRIMARY KEY,
  company_id        uuid NOT NULL REFERENCES core_company(id),
  lead_id           uuid NOT NULL REFERENCES crm_lead(id),
  finalidade        text NOT NULL CHECK (btrim(finalidade) <> ''),
  versao_texto      text NOT NULL CHECK (btrim(versao_texto) <> ''),
  aceito_em         timestamptz NOT NULL DEFAULT now(),
  ip                text,
  navegador         text
);
CREATE INDEX crm_lead_consentimento_lead ON crm_lead_consentimento (lead_id);

-- Lead: não se apaga, a empresa não muda e a anonimização não se desfaz.
CREATE FUNCTION crm_lead_trava() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'Lead não se apaga: o pedido de exclusão é Anonimizar.' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.company_id <> OLD.company_id THEN
    RAISE EXCEPTION 'A empresa do lead não muda.' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.anonimizado_em IS NOT NULL AND (NEW.anonimizado_em IS DISTINCT FROM OLD.anonimizado_em
      OR NEW.nome IS NOT NULL OR NEW.email IS NOT NULL OR NEW.telefone IS NOT NULL OR NEW.empresa IS NOT NULL
      OR NEW.mensagem IS NOT NULL) THEN
    RAISE EXCEPTION 'Lead anonimizado não volta a ter dados pessoais.' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER crm_lead_trava BEFORE UPDATE OR DELETE ON crm_lead
  FOR EACH ROW EXECUTE FUNCTION crm_lead_trava();

-- Consentimento: só entra (na empresa do lead); não muda nem se apaga.
CREATE FUNCTION crm_consentimento_trava() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP <> 'INSERT' THEN
    RAISE EXCEPTION 'Consentimento registrado não muda nem se apaga.' USING ERRCODE = 'check_violation';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM crm_lead l WHERE l.id = NEW.lead_id AND l.company_id = NEW.company_id) THEN
    RAISE EXCEPTION 'O consentimento tem de ser da mesma empresa do lead.' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER crm_consentimento_trava BEFORE INSERT OR UPDATE OR DELETE ON crm_lead_consentimento
  FOR EACH ROW EXECUTE FUNCTION crm_consentimento_trava();

-- RLS por empresa (segunda barreira atrás da regra de registro do ORM): mesma política das tabelas transacionais.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['crm_lead', 'crm_lead_consentimento']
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
