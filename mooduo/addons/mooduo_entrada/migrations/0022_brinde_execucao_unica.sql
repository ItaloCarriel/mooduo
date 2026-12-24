-- Cerca durável de execução. O registro significa apenas que uma operação
-- foi comprometida e não pode ser reivindicada novamente. Não é prova de envio.
CREATE TABLE estoque_brinde_execucao (
 tentativa_id uuid PRIMARY KEY REFERENCES estoque_brinde_tentativa(id),
 id uuid NOT NULL UNIQUE,
 company_id uuid NOT NULL,
 uso_id uuid NOT NULL,
 operacao text NOT NULL CHECK(operacao IN ('autorizacao','consulta')),
 xml_sha256 text NOT NULL CHECK(xml_sha256 ~ '^[0-9a-f]{64}$'),
 requisicao_sha256 text NOT NULL CHECK(requisicao_sha256 ~ '^[0-9a-f]{64}$'),
 destino_sha256 text NOT NULL CHECK(destino_sha256 ~ '^[0-9a-f]{64}$'),
 certificado_sha256 text NOT NULL CHECK(certificado_sha256 ~ '^[0-9a-f]{64}$'),
 autor_id uuid NOT NULL REFERENCES core_user(id),
 criado_em timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE estoque_brinde_execucao ENABLE ROW LEVEL SECURITY;
ALTER TABLE estoque_brinde_execucao FORCE ROW LEVEL SECURITY;
CREATE POLICY estoque_brinde_execucao_ler ON estoque_brinde_execucao FOR SELECT USING(
 company_id=ANY(mooduo_allowed_companies()) AND EXISTS(SELECT 1 FROM core_user u JOIN core_user_company uc
 ON uc.user_id=u.id WHERE u.id::text=current_setting('mooduo.user_id',true)
 AND uc.company_id=estoque_brinde_execucao.company_id AND u.ativo AND u.is_admin));
CREATE POLICY estoque_brinde_execucao_criar ON estoque_brinde_execucao FOR INSERT WITH CHECK(
 company_id=ANY(mooduo_allowed_companies()) AND autor_id::text=current_setting('mooduo.user_id',true)
 AND EXISTS(SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
 WHERE u.id=autor_id AND uc.company_id=estoque_brinde_execucao.company_id AND u.ativo AND u.is_admin));
CREATE TRIGGER estoque_brinde_execucao_imutavel BEFORE UPDATE OR DELETE ON estoque_brinde_execucao
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_intencao_imutavel();

CREATE FUNCTION estoque_brinde_execucao_guard() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 IF current_setting('transaction_isolation') NOT IN ('read committed','read uncommitted')
    OR NOT pg_try_advisory_xact_lock(hashtextextended('catalogo.promocao.uso:'||NEW.company_id::text,0)) THEN
    RAISE EXCEPTION 'Reserva de brinde em atualização' USING ERRCODE='55P03';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM estoque_brinde_tentativa t JOIN estoque_brinde_intencao_emissao i
       ON (i.company_id,i.uso_id)=(t.company_id,t.uso_id)
      JOIN catalogo_promocao_uso u ON (u.company_id,u.id)=(t.company_id,t.uso_id)
      WHERE t.id=NEW.tentativa_id AND t.company_id=NEW.company_id AND t.uso_id=NEW.uso_id
       AND t.operacao=NEW.operacao AND t.xml_sha256=NEW.xml_sha256
       AND t.requisicao_sha256=NEW.requisicao_sha256 AND t.destino_sha256=NEW.destino_sha256
       AND i.ambiente=2 AND i.certificado_sha256=NEW.certificado_sha256 AND u.estado='reservado')
    OR EXISTS(SELECT 1 FROM estoque_brinde_captura_sintetica s
       WHERE s.company_id=NEW.company_id AND s.uso_id=NEW.uso_id)
    OR (NEW.operacao='autorizacao' AND EXISTS(SELECT 1 FROM estoque_brinde_intencao_evento e
       WHERE e.company_id=NEW.company_id AND e.uso_id=NEW.uso_id AND e.acao='retorno_desconhecido'))
    OR (NEW.operacao='consulta' AND (
       NOT EXISTS(SELECT 1 FROM estoque_brinde_execucao x
         WHERE x.company_id=NEW.company_id AND x.uso_id=NEW.uso_id AND x.operacao='autorizacao')
       OR NOT EXISTS(SELECT 1 FROM estoque_brinde_intencao_evento e
         WHERE e.company_id=NEW.company_id AND e.uso_id=NEW.uso_id AND e.acao='retorno_desconhecido'))) THEN
    RAISE EXCEPTION 'Execução incompatível com a tentativa ou laboratório' USING ERRCODE='23514';
 END IF;
 NEW.criado_em=clock_timestamp();
 RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_execucao_sequencia BEFORE INSERT ON estoque_brinde_execucao
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_execucao_guard();

-- Exclusão mútua por USO, inclusive entre operações distintas, não só pelo
-- identificador da tentativa. A mesma trava serializa ambos os escritores.
CREATE FUNCTION estoque_brinde_lab_sem_execucao() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 IF current_setting('transaction_isolation') NOT IN ('read committed','read uncommitted')
    OR NOT pg_try_advisory_xact_lock(hashtextextended('catalogo.promocao.uso:'||NEW.company_id::text,0)) THEN
    RAISE EXCEPTION 'Reserva de brinde em atualização' USING ERRCODE='55P03';
 END IF;
 IF EXISTS(SELECT 1 FROM estoque_brinde_execucao x
           WHERE x.company_id=NEW.company_id AND x.uso_id=NEW.uso_id) THEN
    RAISE EXCEPTION 'Laboratório incompatível com execução registrada' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_captura_sintetica_sem_execucao BEFORE INSERT ON estoque_brinde_captura_sintetica
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_lab_sem_execucao();
