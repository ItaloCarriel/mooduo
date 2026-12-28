-- Candidatos a atestado de transporte, não prova de autorização fiscal.
-- Nenhum writer real, worker, rota ou verificação SQL de assinatura.
-- Somente o verificador com chave pública externa pode reconhecer a prova.
CREATE TABLE estoque_brinde_retorno_atestado (
 execucao_id uuid PRIMARY KEY REFERENCES estoque_brinde_execucao(id),
 tentativa_id uuid NOT NULL UNIQUE REFERENCES estoque_brinde_tentativa(id),
 company_id uuid NOT NULL,
 uso_id uuid NOT NULL,
 operacao text NOT NULL CHECK(operacao IN ('autorizacao','consulta')),
 xml_sha256 text NOT NULL CHECK(xml_sha256 ~ '^[0-9a-f]{64}$'),
 requisicao_sha256 text NOT NULL CHECK(requisicao_sha256 ~ '^[0-9a-f]{64}$'),
 destino_sha256 text NOT NULL CHECK(destino_sha256 ~ '^[0-9a-f]{64}$'),
 certificado_sha256 text NOT NULL CHECK(certificado_sha256 ~ '^[0-9a-f]{64}$'),
 execucao_criada_em timestamptz NOT NULL,
 recebido_em timestamptz NOT NULL,
 origem text NOT NULL DEFAULT 'worker_mtls_v1' CHECK(origem='worker_mtls_v1'),
 chave_atestado_sha256 text NOT NULL CHECK(chave_atestado_sha256 ~ '^[0-9a-f]{64}$'),
 assinatura bytea NOT NULL CHECK(octet_length(assinatura)=64),
 status_http integer CHECK(status_http BETWEEN 100 AND 599),
 estado_transporte text NOT NULL CHECK(estado_transporte IN ('resposta','timeout','falha','excedeu_limite')),
 resposta bytea CHECK(octet_length(resposta)<=16777216),
 resposta_sha256 text CHECK(resposta_sha256 ~ '^[0-9a-f]{64}$'),
 autor_id uuid NOT NULL REFERENCES core_user(id),
 CHECK(execucao_criada_em<=recebido_em),
 CHECK((estado_transporte='resposta')=(resposta IS NOT NULL)),
 CHECK((resposta IS NULL)=(resposta_sha256 IS NULL)),
 CHECK(resposta IS NULL OR resposta_sha256=encode(sha256(resposta),'hex')),
 CHECK((estado_transporte IN ('resposta','excedeu_limite'))=(status_http IS NOT NULL))
);
ALTER TABLE estoque_brinde_retorno_atestado ENABLE ROW LEVEL SECURITY;
ALTER TABLE estoque_brinde_retorno_atestado FORCE ROW LEVEL SECURITY;
CREATE POLICY estoque_brinde_retorno_atestado_ler ON estoque_brinde_retorno_atestado FOR SELECT USING(
 company_id=ANY(mooduo_allowed_companies()) AND EXISTS(SELECT 1 FROM core_user u JOIN core_user_company uc
 ON uc.user_id=u.id WHERE u.id::text=current_setting('mooduo.user_id',true)
 AND uc.company_id=estoque_brinde_retorno_atestado.company_id AND u.ativo AND u.is_admin));
CREATE POLICY estoque_brinde_retorno_atestado_criar ON estoque_brinde_retorno_atestado FOR INSERT WITH CHECK(
 company_id=ANY(mooduo_allowed_companies()) AND autor_id::text=current_setting('mooduo.user_id',true)
 AND EXISTS(SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
 WHERE u.id=autor_id AND uc.company_id=estoque_brinde_retorno_atestado.company_id AND u.ativo AND u.is_admin));
CREATE TRIGGER estoque_brinde_retorno_atestado_imutavel BEFORE UPDATE OR DELETE ON estoque_brinde_retorno_atestado
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_intencao_imutavel();
CREATE FUNCTION estoque_brinde_retorno_atestado_guard() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM estoque_brinde_execucao x
     WHERE x.id=NEW.execucao_id AND x.tentativa_id=NEW.tentativa_id
     AND x.company_id=NEW.company_id AND x.uso_id=NEW.uso_id AND x.operacao=NEW.operacao
     AND x.xml_sha256=NEW.xml_sha256 AND x.requisicao_sha256=NEW.requisicao_sha256
     AND x.destino_sha256=NEW.destino_sha256 AND x.certificado_sha256=NEW.certificado_sha256
     AND x.criado_em=NEW.execucao_criada_em)
    OR NEW.recebido_em>clock_timestamp()
    OR EXISTS(SELECT 1 FROM estoque_brinde_captura_sintetica s
          WHERE s.company_id=NEW.company_id AND s.uso_id=NEW.uso_id) THEN
    RAISE EXCEPTION 'Candidato a atestado diverge da execução registrada.' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_retorno_atestado_vinculo BEFORE INSERT ON estoque_brinde_retorno_atestado
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_retorno_atestado_guard();
