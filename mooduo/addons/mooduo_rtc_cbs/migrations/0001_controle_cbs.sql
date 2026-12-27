-- Laboratório CBS: tabelas privadas, sem ORM, sync ou view. FORCE RLS igual ao modelo nativo.
-- A trava adicional de banco e ator impede ativação acidental fora de testes.
CREATE FUNCTION mooduo_rtc_cbs_acesso(empresa uuid) RETURNS boolean
LANGUAGE sql STABLE AS $$
  SELECT left(current_database(), 11) = 'mooduo_test'
    AND empresa = ANY(mooduo_allowed_companies())
    AND empresa::text = current_setting('mooduo.rtc_cbs_company', true)
    AND EXISTS (
      SELECT 1 FROM core_user u
      JOIN core_user_company uc ON uc.user_id = u.id AND uc.company_id = empresa
      JOIN core_company c ON c.id = uc.company_id
      WHERE u.id::text = current_setting('mooduo.user_id', true)
        AND u.ativo AND u.is_admin AND NOT u.portal AND c.ativo AND c.parent_id IS NULL
    )
$$;

CREATE TABLE rtc_cbs_credencial (
  id uuid PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  cnpj_base text NOT NULL CHECK (cnpj_base ~ '^[0-9]{8}$'),
  ambiente text NOT NULL CHECK (ambiente IN ('prr-apuracao-cbs','apuracao-cbs')),
  client_fingerprint text NOT NULL UNIQUE CHECK (client_fingerprint ~ '^[0-9a-f]{64}$'),
  segredo_enc bytea,
  ativa boolean NOT NULL,
  versao integer NOT NULL DEFAULT 1 CHECK (versao > 0),
  cadastrado_por uuid NOT NULL REFERENCES core_user(id),
  cadastrado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
  atualizado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (ativa = (segredo_enc IS NOT NULL)),
  UNIQUE (id, company_id, cnpj_base, ambiente)
);
CREATE UNIQUE INDEX rtc_cbs_credencial_ativa ON rtc_cbs_credencial (company_id, ambiente) WHERE ativa;

CREATE TABLE rtc_cbs_consulta (
  id uuid PRIMARY KEY,  -- intenção persistente; nunca reutilizar em uma nova abertura
  company_id uuid NOT NULL,
  cnpj_base text NOT NULL,
  ambiente text NOT NULL,
  credencial_id uuid NOT NULL,
  tipo text NOT NULL CHECK (tipo IN ('debitos','creditos','pagamentos','recolhimentos')),
  dia_cota date NOT NULL,
  reservada_em timestamptz NOT NULL DEFAULT clock_timestamp(),
  solicitada_por uuid NOT NULL REFERENCES core_user(id),
  estado text NOT NULL DEFAULT 'incerta'
    CHECK (estado IN ('incerta','rejeitada','pendente','processando','concluida','erro','expirada','baixada')),
  codigo_local text CHECK (codigo_local IS NULL OR codigo_local ~ '^[A-Z0-9_]{1,64}$'),
  tiquete_enc bytea,
  tiquete_fingerprint text UNIQUE CHECK (tiquete_fingerprint IS NULL OR tiquete_fingerprint ~ '^[0-9a-f]{64}$'),
  eta_segundos integer CHECK (eta_segundos >= -1),
  proxima_consulta_em timestamptz NOT NULL DEFAULT clock_timestamp(),
  lease_id uuid,
  lease_tipo text CHECK (lease_tipo IN ('poll','download')),
  lease_ate timestamptz,
  arquivo_enc bytea CHECK (arquivo_enc IS NULL OR octet_length(arquivo_enc) BETWEEN 1 AND 180000000),
  arquivo_sha256 text CHECK (arquivo_sha256 IS NULL OR arquivo_sha256 ~ '^[0-9a-f]{64}$'),
  arquivo_bytes integer CHECK (arquivo_bytes BETWEEN 1 AND 134217728),
  atualizado_em timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (credencial_id, company_id, cnpj_base, ambiente)
    REFERENCES rtc_cbs_credencial(id, company_id, cnpj_base, ambiente),
  CHECK ((estado IN ('incerta','rejeitada')) = (tiquete_enc IS NULL)),
  CHECK ((tiquete_enc IS NULL) = (tiquete_fingerprint IS NULL)),
  CHECK ((tiquete_enc IS NULL) = (eta_segundos IS NULL)),
  CHECK ((lease_id IS NULL) = (lease_ate IS NULL) AND (lease_id IS NULL) = (lease_tipo IS NULL)),
  CHECK ((estado = 'baixada') = (arquivo_enc IS NOT NULL)),
  CHECK ((arquivo_enc IS NULL) = (arquivo_sha256 IS NULL) AND (arquivo_enc IS NULL) = (arquivo_bytes IS NULL))
);
-- Uma solicitação incremental não consumida por tipo/escopo impede abrir outra.
-- Inclui conclusão sem download; não há botão de descartar retorno incerto.
CREATE UNIQUE INDEX rtc_cbs_consulta_aberta ON rtc_cbs_consulta(company_id, ambiente, tipo)
  WHERE estado IN ('incerta','pendente','processando','concluida');
CREATE INDEX rtc_cbs_consulta_cota ON rtc_cbs_consulta(credencial_id, tipo, dia_cota, reservada_em);

CREATE TABLE rtc_cbs_auditoria (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  company_id uuid NOT NULL REFERENCES core_company(id),
  alvo_id uuid NOT NULL,
  ator_id uuid NOT NULL REFERENCES core_user(id),
  acao text NOT NULL CHECK (acao IN (
    'credencial_cadastrada','credencial_alterada','credencial_revogada','reservada','confirmada',
    'rejeitada','poll','download','falha_consulta')),
  momento timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX rtc_cbs_auditoria_alvo ON rtc_cbs_auditoria (company_id, alvo_id, momento);

DO $$
DECLARE t text; ator text;
BEGIN
  FOREACH t IN ARRAY ARRAY['rtc_cbs_credencial','rtc_cbs_consulta','rtc_cbs_auditoria'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY %I ON %I FOR SELECT USING (mooduo_rtc_cbs_acesso(company_id))',
                   t || '_ler',t);
    ator := CASE t WHEN 'rtc_cbs_credencial' THEN 'cadastrado_por'
                   WHEN 'rtc_cbs_consulta' THEN 'solicitada_por' ELSE 'ator_id' END;
    EXECUTE format('CREATE POLICY %I ON %I FOR INSERT WITH CHECK (mooduo_rtc_cbs_acesso(company_id) '
                   'AND %I::text = current_setting(''mooduo.user_id'', true))', t || '_criar', t, ator);
    IF t <> 'rtc_cbs_auditoria' THEN
      EXECUTE format('CREATE POLICY %I ON %I FOR UPDATE USING (mooduo_rtc_cbs_acesso(company_id)) '
                     'WITH CHECK (mooduo_rtc_cbs_acesso(company_id))', t || '_alterar',t);
    END IF;
  END LOOP;
END $$;

CREATE FUNCTION mooduo_rtc_cbs_proteger_consulta() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF ROW(NEW.id,NEW.company_id,NEW.cnpj_base,NEW.ambiente,NEW.credencial_id,NEW.tipo,
         NEW.dia_cota,NEW.reservada_em,NEW.solicitada_por)
     IS DISTINCT FROM ROW(OLD.id,OLD.company_id,OLD.cnpj_base,OLD.ambiente,OLD.credencial_id,OLD.tipo,
                           OLD.dia_cota,OLD.reservada_em,OLD.solicitada_por)
     OR (OLD.tiquete_enc IS NOT NULL AND ROW(NEW.tiquete_enc,NEW.tiquete_fingerprint,NEW.eta_segundos)
          IS DISTINCT FROM ROW(OLD.tiquete_enc,OLD.tiquete_fingerprint,OLD.eta_segundos))
     OR (OLD.arquivo_enc IS NOT NULL AND ROW(NEW.arquivo_enc,NEW.arquivo_sha256,NEW.arquivo_bytes)
          IS DISTINCT FROM ROW(OLD.arquivo_enc,OLD.arquivo_sha256,OLD.arquivo_bytes))
     OR NOT (NEW.estado = OLD.estado
        OR (OLD.estado = 'incerta' AND NEW.estado IN ('rejeitada','pendente'))
        OR (OLD.estado = 'pendente' AND NEW.estado IN ('processando','concluida','erro','expirada'))
        OR (OLD.estado = 'processando' AND NEW.estado IN ('concluida','erro','expirada'))
        OR (OLD.estado = 'concluida' AND NEW.estado = 'baixada'))
  THEN RAISE EXCEPTION 'Mudanca invalida de identidade ou estado CBS'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER rtc_cbs_consulta_imutavel BEFORE UPDATE ON rtc_cbs_consulta
  FOR EACH ROW EXECUTE FUNCTION mooduo_rtc_cbs_proteger_consulta();

CREATE FUNCTION mooduo_rtc_cbs_nao_apagar() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'Historico CBS nao pode ser apagado por operacao ordinaria';
END $$;
CREATE TRIGGER rtc_cbs_consulta_proteger_apagar BEFORE DELETE OR TRUNCATE ON rtc_cbs_consulta
  FOR EACH STATEMENT EXECUTE FUNCTION mooduo_rtc_cbs_nao_apagar();
CREATE TRIGGER rtc_cbs_auditoria_proteger_apagar BEFORE DELETE OR TRUNCATE ON rtc_cbs_auditoria
  FOR EACH STATEMENT EXECUTE FUNCTION mooduo_rtc_cbs_nao_apagar();

