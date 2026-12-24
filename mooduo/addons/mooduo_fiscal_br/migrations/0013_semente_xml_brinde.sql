-- Identidade da montagem, antes da assinatura, sem dados do destinatário.
-- A reserva de número permanece independente dos módulos opcionais.
CREATE TABLE fiscal_brinde_semente (
 company_id uuid NOT NULL,
 uso_id uuid NOT NULL,
 emissao timestamptz NOT NULL,
 fuso_minutos integer NOT NULL CHECK(fuso_minutos BETWEEN -720 AND 840),
 cnf integer NOT NULL CHECK(cnf BETWEEN 1 AND 99999999 AND cnf<>12345678),
 chave text NOT NULL CHECK(chave ~ '^[0-9]{44}$'),
 conteudo_sha256 text NOT NULL CHECK(conteudo_sha256 ~ '^[0-9a-f]{64}$'),
 certificado_sha256 text NOT NULL CHECK(certificado_sha256 ~ '^[0-9a-f]{64}$'),
 autor_id uuid NOT NULL REFERENCES core_user(id),
 PRIMARY KEY(company_id,uso_id),
 UNIQUE(company_id,chave),
 FOREIGN KEY(company_id,uso_id) REFERENCES fiscal_brinde_numero(company_id,uso_id)
);
ALTER TABLE fiscal_brinde_semente ENABLE ROW LEVEL SECURITY;
ALTER TABLE fiscal_brinde_semente FORCE ROW LEVEL SECURITY;
CREATE POLICY fiscal_brinde_semente_ler ON fiscal_brinde_semente FOR SELECT USING(
 company_id=ANY(mooduo_allowed_companies()) AND EXISTS(
 SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
 WHERE u.id::text=current_setting('mooduo.user_id',true) AND uc.company_id=fiscal_brinde_semente.company_id
 AND u.ativo AND u.is_admin));
CREATE POLICY fiscal_brinde_semente_criar ON fiscal_brinde_semente FOR INSERT WITH CHECK(
 company_id=ANY(mooduo_allowed_companies()) AND autor_id::text=current_setting('mooduo.user_id',true)
 AND EXISTS(SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
 WHERE u.id=autor_id AND uc.company_id=fiscal_brinde_semente.company_id AND u.ativo AND u.is_admin));
CREATE FUNCTION fiscal_brinde_semente_guard() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 IF TG_OP<>'INSERT' THEN
   RAISE EXCEPTION 'Semente de XML fiscal imutável.' USING ERRCODE='23514';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM fiscal_brinde_numero n
   WHERE n.company_id=NEW.company_id AND n.uso_id=NEW.uso_id
   AND substring(NEW.chave FROM 3 FOR 4)=to_char((NEW.emissao AT TIME ZONE 'UTC')+make_interval(mins=>NEW.fuso_minutos),'YYMM')
   AND substring(NEW.chave FROM 7 FOR 14)=n.emitente_cnpj
   AND substring(NEW.chave FROM 21 FOR 2)='55'
   AND substring(NEW.chave FROM 23 FOR 3)=lpad(n.serie::text,3,'0')
   AND substring(NEW.chave FROM 26 FOR 9)=lpad(n.numero::text,9,'0')
   AND substring(NEW.chave FROM 35 FOR 1)='1'
   AND substring(NEW.chave FROM 36 FOR 8)=lpad(NEW.cnf::text,8,'0')
   AND NEW.emissao>=date_trunc('second',n.criado_em)
   AND NEW.emissao<=clock_timestamp()) THEN
   RAISE EXCEPTION 'Identidade de montagem diverge da numeração reservada.' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER fiscal_brinde_semente_proteger BEFORE INSERT OR UPDATE OR DELETE ON fiscal_brinde_semente
 FOR EACH ROW EXECUTE FUNCTION fiscal_brinde_semente_guard();
