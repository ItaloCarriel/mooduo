-- Laboratório: capturas sintéticas nunca são prova fiscal ou autorização.
-- A futura captura mTLS autenticada terá armazenamento separado.
CREATE TABLE estoque_brinde_captura_sintetica (
 tentativa_id uuid PRIMARY KEY REFERENCES estoque_brinde_tentativa(id),
 company_id uuid NOT NULL,
 uso_id uuid NOT NULL,
 origem text NOT NULL DEFAULT 'fixture_sintetica' CHECK(origem='fixture_sintetica'),
 evidencia_autenticada boolean NOT NULL DEFAULT false CHECK(NOT evidencia_autenticada),
 requisicao_sha256 text NOT NULL CHECK(requisicao_sha256 ~ '^[0-9a-f]{64}$'),
 destino_sha256 text NOT NULL CHECK(destino_sha256 ~ '^[0-9a-f]{64}$'),
 recebido_em timestamptz NOT NULL,
 status_http integer CHECK(status_http BETWEEN 100 AND 599),
 estado_transporte text NOT NULL CHECK(estado_transporte IN ('resposta','timeout','falha','excedeu_limite')),
 resposta bytea CHECK(octet_length(resposta)<=16777216),
 resposta_sha256 text CHECK(resposta_sha256 ~ '^[0-9a-f]{64}$'),
 autor_id uuid NOT NULL REFERENCES core_user(id),
 CHECK((estado_transporte='resposta')=(resposta IS NOT NULL)),
 CHECK((resposta IS NULL)=(resposta_sha256 IS NULL)),
 CHECK(resposta IS NULL OR resposta_sha256=encode(sha256(resposta),'hex')),
 CHECK((estado_transporte IN ('resposta','excedeu_limite'))=(status_http IS NOT NULL))
);
ALTER TABLE estoque_brinde_captura_sintetica ENABLE ROW LEVEL SECURITY;
ALTER TABLE estoque_brinde_captura_sintetica FORCE ROW LEVEL SECURITY;
CREATE POLICY estoque_brinde_captura_sintetica_ler ON estoque_brinde_captura_sintetica FOR SELECT USING(
 company_id=ANY(mooduo_allowed_companies()) AND EXISTS(SELECT 1 FROM core_user u JOIN core_user_company uc
 ON uc.user_id=u.id WHERE u.id::text=current_setting('mooduo.user_id',true)
 AND uc.company_id=estoque_brinde_captura_sintetica.company_id AND u.ativo AND u.is_admin));
CREATE POLICY estoque_brinde_captura_sintetica_criar ON estoque_brinde_captura_sintetica FOR INSERT WITH CHECK(
 company_id=ANY(mooduo_allowed_companies()) AND autor_id::text=current_setting('mooduo.user_id',true)
 AND EXISTS(SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
 WHERE u.id=autor_id AND uc.company_id=estoque_brinde_captura_sintetica.company_id AND u.ativo AND u.is_admin));
CREATE TRIGGER estoque_brinde_captura_sintetica_imutavel BEFORE UPDATE OR DELETE ON estoque_brinde_captura_sintetica
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_intencao_imutavel();
CREATE FUNCTION estoque_brinde_captura_sintetica_guard() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM estoque_brinde_tentativa t
 WHERE t.id=NEW.tentativa_id AND t.company_id=NEW.company_id AND t.uso_id=NEW.uso_id
 AND t.requisicao_sha256=NEW.requisicao_sha256 AND t.destino_sha256=NEW.destino_sha256
 AND t.criado_em<=NEW.recebido_em AND NEW.recebido_em<=clock_timestamp()) THEN
   RAISE EXCEPTION 'Captura sintética diverge da tentativa.' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_captura_sintetica_vinculo BEFORE INSERT ON estoque_brinde_captura_sintetica
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_captura_sintetica_guard();
