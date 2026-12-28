-- Uma intenção de comunicação por operação. Não é recibo, envio nem autorização.
CREATE TABLE estoque_brinde_tentativa (
 id uuid PRIMARY KEY,
 company_id uuid NOT NULL,
 uso_id uuid NOT NULL,
 operacao text NOT NULL CHECK(operacao IN ('autorizacao','consulta')),
 evento text NOT NULL CHECK((operacao='autorizacao' AND evento='envio_iniciado')
                            OR (operacao='consulta' AND evento='retorno_desconhecido')),
 xml_sha256 text NOT NULL,
 requisicao_sha256 text NOT NULL CHECK(requisicao_sha256 ~ '^[0-9a-f]{64}$'),
 destino_sha256 text NOT NULL CHECK(destino_sha256 ~ '^[0-9a-f]{64}$'),
 autorizador text NOT NULL CHECK(length(btrim(autorizador)) BETWEEN 1 AND 80),
 pacote_xsd text NOT NULL CHECK(length(btrim(pacote_xsd)) BETWEEN 1 AND 120),
 lote text CHECK(lote ~ '^[0-9]{15}$'),
 autor_id uuid NOT NULL REFERENCES core_user(id),
 criado_em timestamptz NOT NULL DEFAULT now(),
 UNIQUE(company_id,uso_id,operacao),
 FOREIGN KEY(company_id,uso_id,xml_sha256)
  REFERENCES estoque_brinde_intencao_emissao(company_id,uso_id,xml_sha256),
 FOREIGN KEY(company_id,uso_id) REFERENCES estoque_brinde_xml_preparado(company_id,uso_id),
 FOREIGN KEY(company_id,uso_id,evento) REFERENCES estoque_brinde_intencao_evento(company_id,uso_id,acao),
 CHECK((operacao='autorizacao')=(lote IS NOT NULL))
);
ALTER TABLE estoque_brinde_tentativa ENABLE ROW LEVEL SECURITY;
ALTER TABLE estoque_brinde_tentativa FORCE ROW LEVEL SECURITY;
CREATE POLICY estoque_brinde_tentativa_ler ON estoque_brinde_tentativa FOR SELECT USING(
 company_id=ANY(mooduo_allowed_companies()) AND EXISTS(SELECT 1 FROM core_user u
 WHERE u.id::text=current_setting('mooduo.user_id',true) AND u.ativo AND u.is_admin));
CREATE POLICY estoque_brinde_tentativa_criar ON estoque_brinde_tentativa FOR INSERT WITH CHECK(
 company_id=ANY(mooduo_allowed_companies()) AND autor_id::text=current_setting('mooduo.user_id',true)
 AND EXISTS(SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
 WHERE u.id=autor_id AND uc.company_id=estoque_brinde_tentativa.company_id AND u.ativo AND u.is_admin));
CREATE TRIGGER estoque_brinde_tentativa_imutavel BEFORE UPDATE OR DELETE ON estoque_brinde_tentativa
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_intencao_imutavel();

CREATE FUNCTION estoque_brinde_tentativa_guard() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 IF current_setting('transaction_isolation') NOT IN ('read committed','read uncommitted')
     OR NOT pg_try_advisory_xact_lock(hashtextextended('catalogo.promocao.uso:'||NEW.company_id::text,0)) THEN
    RAISE EXCEPTION 'Reserva de brinde em atualização; repita a operação' USING ERRCODE='55P03';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM catalogo_promocao_uso u WHERE u.company_id=NEW.company_id
               AND u.id=NEW.uso_id AND u.estado='reservado')
    OR NOT EXISTS(SELECT 1 FROM estoque_brinde_intencao_emissao i WHERE i.company_id=NEW.company_id
       AND i.uso_id=NEW.uso_id AND i.ambiente=2 AND i.pacote_xsd=NEW.pacote_xsd)
    OR (NEW.operacao='autorizacao' AND EXISTS(SELECT 1 FROM estoque_brinde_intencao_evento e
         WHERE e.company_id=NEW.company_id AND e.uso_id=NEW.uso_id AND e.acao='retorno_desconhecido'))
    OR (NEW.operacao='consulta' AND NOT EXISTS(SELECT 1 FROM estoque_brinde_tentativa t
         WHERE t.company_id=NEW.company_id AND t.uso_id=NEW.uso_id AND t.operacao='autorizacao')) THEN
    RAISE EXCEPTION 'Tentativa de brinde fora da sequência de preparação' USING ERRCODE='23514';
 END IF;
 NEW.criado_em=clock_timestamp();
 RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_tentativa_sequencia BEFORE INSERT ON estoque_brinde_tentativa
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_tentativa_guard();
