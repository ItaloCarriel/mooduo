-- The manual Evolution inbox is isolated from Meta and from automatic service notifications.
CREATE UNIQUE INDEX IF NOT EXISTS wa_evo_parceiro_empresa ON core_parceiro(company_id,id);
CREATE TABLE wa_evo_conta (
 id uuid PRIMARY KEY,
 company_id uuid NOT NULL REFERENCES core_company(id),
 conta_ref text NOT NULL CHECK (conta_ref ~ '^[0-9a-f]{64}$'),
 origin text NOT NULL,
 instancia text NOT NULL CHECK (instancia ~ '^[A-Za-z0-9_-]{1,80}$'),
 provider_id text NOT NULL CHECK (length(provider_id) BETWEEN 1 AND 128),
 owner_ref text NOT NULL CHECK (owner_ref ~ '^[0-9a-f]{64}$'),
 ativo boolean NOT NULL DEFAULT true,
 vinculado_por uuid NOT NULL REFERENCES core_user(id),
 vinculado_em timestamptz NOT NULL DEFAULT now(),
 UNIQUE (company_id,id), UNIQUE (company_id,conta_ref)
);
CREATE UNIQUE INDEX wa_evo_conta_ativa_empresa ON wa_evo_conta(company_id) WHERE ativo;
CREATE UNIQUE INDEX wa_evo_conta_ativa_instancia ON wa_evo_conta(origin,instancia) WHERE ativo;
CREATE TABLE wa_evo_conversa (
 id uuid PRIMARY KEY,
 company_id uuid NOT NULL,
 conta_id uuid NOT NULL,
 contato text NOT NULL CHECK (contato ~ '^[1-9][0-9]{11,14}$'),
 parceiro_id uuid,
 consentido_por uuid REFERENCES core_user(id),
 consentido_em timestamptz,
 criada_em timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY (company_id,conta_id) REFERENCES wa_evo_conta(company_id,id),
 FOREIGN KEY (company_id,parceiro_id) REFERENCES core_parceiro(company_id,id),
 UNIQUE (company_id,id), UNIQUE (company_id,conta_id,contato), UNIQUE(company_id,conta_id,id),
 CHECK ((consentido_por IS NULL) = (consentido_em IS NULL)),
 CHECK (consentido_por IS NULL OR parceiro_id IS NOT NULL)
);
CREATE TABLE wa_evo_item (
 id uuid PRIMARY KEY,
 company_id uuid NOT NULL,
 conta_id uuid NOT NULL,
 conversa_id uuid NOT NULL,
 direcao text NOT NULL CHECK (direcao IN ('entrada','saida')),
 chave text NOT NULL CHECK (length(chave) BETWEEN 1 AND 256),
 corpo text NOT NULL CHECK (length(corpo) BETWEEN 1 AND 4096),
 autor uuid REFERENCES core_user(id),
 criada_em timestamptz NOT NULL DEFAULT now(),
 envio_estado text CHECK (envio_estado IN ('incerto','aceito','recusado','nao_enviado')),
 disparada_em timestamptz,
 id_externo text CHECK (id_externo IS NULL OR length(id_externo) BETWEEN 1 AND 256),
 FOREIGN KEY (company_id,conta_id,conversa_id) REFERENCES wa_evo_conversa(company_id,conta_id,id),
 UNIQUE (company_id,conta_id,direcao,chave),
 UNIQUE (company_id,conta_id,direcao,id_externo),
 CHECK (direcao <> 'entrada' OR (autor IS NULL AND envio_estado IS NULL AND disparada_em IS NULL AND id_externo IS NOT NULL)),
 CHECK (direcao <> 'saida' OR (autor IS NOT NULL AND envio_estado IS NOT NULL)),
 CHECK (envio_estado IS DISTINCT FROM 'aceito' OR (disparada_em IS NOT NULL AND id_externo IS NOT NULL))
);
CREATE INDEX wa_evo_item_conversa ON wa_evo_item(company_id,conversa_id,criada_em DESC,id DESC);
CREATE INDEX wa_evo_item_incerto ON wa_evo_item(company_id,conversa_id) WHERE envio_estado='incerto';
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['wa_evo_conta','wa_evo_conversa','wa_evo_item'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY %I ON %I USING (company_id = ANY(mooduo_allowed_companies())) WITH CHECK (company_id = ANY(mooduo_allowed_companies()))', t || '_empresa',t);
 END LOOP;
END $$;
