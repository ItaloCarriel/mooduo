-- Candidato imutável a adoção fiscal. Nenhum acesso ao autorizador, nenhum
-- documento em fiscal_emitido, nenhuma autorização, saída ou liberação.
-- O banco confere os vínculos e hashes, mas NÃO valida assinatura Ed25519.
-- Todo futuro adotador deverá revalidar as duas capturas originais e o XML.
CREATE TABLE estoque_brinde_adocao_preparada (
 company_id uuid NOT NULL,
 uso_id uuid NOT NULL,
 execucao_autorizacao_id uuid NOT NULL REFERENCES estoque_brinde_retorno_atestado(execucao_id),
 execucao_consulta_id uuid NOT NULL REFERENCES estoque_brinde_retorno_atestado(execucao_id),
 xml_sha256 text NOT NULL CHECK(xml_sha256 ~ '^[0-9a-f]{64}$'),
 certificado_sha256 text NOT NULL CHECK(certificado_sha256 ~ '^[0-9a-f]{64}$'),
 chave_atestado_sha256 text NOT NULL CHECK(chave_atestado_sha256 ~ '^[0-9a-f]{64}$'),
 resposta_autorizacao_sha256 text NOT NULL CHECK(resposta_autorizacao_sha256 ~ '^[0-9a-f]{64}$'),
 resposta_consulta_sha256 text NOT NULL CHECK(resposta_consulta_sha256 ~ '^[0-9a-f]{64}$'),
 protocolo_sha256 text NOT NULL CHECK(protocolo_sha256 ~ '^[0-9a-f]{64}$'),
 proc_sha256 text NOT NULL CHECK(proc_sha256 ~ '^[0-9a-f]{64}$'),
 xml_proc bytea NOT NULL CHECK(octet_length(xml_proc) BETWEEN 1 AND 16777216),
 protocolo text NOT NULL CHECK(protocolo ~ '^[0-9]{15}$'),
 cstat integer NOT NULL CHECK(cstat IN (100,150)),
 autorizado_em timestamptz NOT NULL,
 versao integer NOT NULL DEFAULT 1 CHECK(versao=1),
 autor_id uuid NOT NULL REFERENCES core_user(id),
 criado_em timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(company_id,uso_id),
 FOREIGN KEY(company_id,uso_id) REFERENCES estoque_brinde_intencao_emissao(company_id,uso_id),
 UNIQUE(execucao_autorizacao_id),
 UNIQUE(execucao_consulta_id),
 CHECK(execucao_autorizacao_id<>execucao_consulta_id),
 CHECK(proc_sha256=encode(sha256(xml_proc),'hex'))
);
ALTER TABLE estoque_brinde_adocao_preparada ENABLE ROW LEVEL SECURITY;
ALTER TABLE estoque_brinde_adocao_preparada FORCE ROW LEVEL SECURITY;
CREATE POLICY estoque_brinde_adocao_preparada_ler ON estoque_brinde_adocao_preparada FOR SELECT USING(
 company_id=ANY(mooduo_allowed_companies()) AND EXISTS(SELECT 1 FROM core_user u JOIN core_user_company uc
 ON uc.user_id=u.id WHERE u.id::text=current_setting('mooduo.user_id',true)
 AND uc.company_id=estoque_brinde_adocao_preparada.company_id AND u.ativo AND u.is_admin));
CREATE POLICY estoque_brinde_adocao_preparada_criar ON estoque_brinde_adocao_preparada FOR INSERT WITH CHECK(
 company_id=ANY(mooduo_allowed_companies()) AND autor_id::text=current_setting('mooduo.user_id',true)
 AND EXISTS(SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
 WHERE u.id=autor_id AND uc.company_id=estoque_brinde_adocao_preparada.company_id AND u.ativo AND u.is_admin));
CREATE TRIGGER estoque_brinde_adocao_preparada_imutavel BEFORE UPDATE OR DELETE ON estoque_brinde_adocao_preparada
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_intencao_imutavel();

CREATE FUNCTION estoque_brinde_adocao_preparada_guard() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 IF current_setting('transaction_isolation') NOT IN ('read committed','read uncommitted')
   OR NOT pg_try_advisory_xact_lock(hashtextextended('catalogo.promocao.uso:'||NEW.company_id::text,0)) THEN
   RAISE EXCEPTION 'Reserva de brinde concorrente.' USING ERRCODE='55P03';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM estoque_brinde_intencao_emissao i
     JOIN catalogo_promocao_uso u ON (u.company_id,u.id)=(i.company_id,i.uso_id)
     JOIN estoque_brinde_retorno_atestado a ON a.execucao_id=NEW.execucao_autorizacao_id
     JOIN estoque_brinde_retorno_atestado c ON c.execucao_id=NEW.execucao_consulta_id
     JOIN estoque_brinde_tentativa t ON t.id=c.tentativa_id
     WHERE i.company_id=NEW.company_id AND i.uso_id=NEW.uso_id AND i.ambiente=2
       AND u.estado='reservado'
       AND (a.company_id,a.uso_id)=(i.company_id,i.uso_id)
       AND (c.company_id,c.uso_id)=(i.company_id,i.uso_id)
       AND a.operacao='autorizacao' AND c.operacao='consulta'
       AND a.estado_transporte='resposta' AND c.estado_transporte='resposta'
       AND a.status_http=200 AND c.status_http=200
       AND a.xml_sha256=i.xml_sha256 AND c.xml_sha256=i.xml_sha256 AND NEW.xml_sha256=i.xml_sha256
       AND a.certificado_sha256=i.certificado_sha256 AND c.certificado_sha256=i.certificado_sha256
       AND NEW.certificado_sha256=i.certificado_sha256
       AND a.chave_atestado_sha256=NEW.chave_atestado_sha256 AND c.chave_atestado_sha256=NEW.chave_atestado_sha256
       AND a.resposta_sha256=NEW.resposta_autorizacao_sha256
       AND c.resposta_sha256=NEW.resposta_consulta_sha256
       AND NEW.autorizado_em>=date_trunc('second',a.execucao_criada_em)
       AND i.emissao<=NEW.autorizado_em AND NEW.autorizado_em<=a.recebido_em
       AND a.recebido_em<=t.criado_em AND t.criado_em<=c.execucao_criada_em
       AND c.recebido_em<=clock_timestamp())
    OR EXISTS(SELECT 1 FROM estoque_brinde_captura_sintetica s
          WHERE s.company_id=NEW.company_id AND s.uso_id=NEW.uso_id) THEN
    RAISE EXCEPTION 'Candidato a adoção sem par de capturas correspondente.' USING ERRCODE='23514';
 END IF;
 NEW.criado_em=clock_timestamp();
 RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_adocao_preparada_vinculo BEFORE INSERT ON estoque_brinde_adocao_preparada
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_adocao_preparada_guard();
