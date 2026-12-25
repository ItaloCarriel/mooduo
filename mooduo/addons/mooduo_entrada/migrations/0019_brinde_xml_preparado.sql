-- Preserva os bytes exatos da preparação; nenhuma autorização ou resposta SEFAZ.
ALTER TABLE estoque_brinde_intencao_emissao
 ADD CONSTRAINT estoque_brinde_intencao_identidade_xml UNIQUE(company_id,uso_id,xml_sha256);
CREATE TABLE estoque_brinde_xml_preparado (
 company_id uuid NOT NULL,
 uso_id uuid NOT NULL,
 xml_sha256 text NOT NULL,
 xml_assinado bytea NOT NULL CHECK(octet_length(xml_assinado) BETWEEN 1 AND 16777216),
 autor_id uuid NOT NULL REFERENCES core_user(id),
 criado_em timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(company_id,uso_id),
 FOREIGN KEY(company_id,uso_id,xml_sha256)
  REFERENCES estoque_brinde_intencao_emissao(company_id,uso_id,xml_sha256),
 CHECK(xml_sha256=encode(sha256(xml_assinado),'hex'))
);
ALTER TABLE estoque_brinde_xml_preparado ENABLE ROW LEVEL SECURITY;
ALTER TABLE estoque_brinde_xml_preparado FORCE ROW LEVEL SECURITY;
-- XML contém dados fiscais do destinatário: leitura mais restrita que a
-- listagem de metadados. Nenhum modelo genérico, anexo ou rota pública.
CREATE POLICY estoque_brinde_xml_preparado_ler ON estoque_brinde_xml_preparado FOR SELECT
 USING(company_id=ANY(mooduo_allowed_companies()) AND EXISTS(
   SELECT 1 FROM core_user u WHERE u.id::text=current_setting('mooduo.user_id',true) AND u.ativo AND u.is_admin));
CREATE POLICY estoque_brinde_xml_preparado_criar ON estoque_brinde_xml_preparado FOR INSERT
 WITH CHECK(company_id=ANY(mooduo_allowed_companies()) AND autor_id::text=current_setting('mooduo.user_id',true)
 AND EXISTS(SELECT 1 FROM core_user u WHERE u.id=autor_id AND u.ativo AND u.is_admin));
CREATE TRIGGER estoque_brinde_xml_preparado_imutavel BEFORE UPDATE OR DELETE ON estoque_brinde_xml_preparado
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_intencao_imutavel();

CREATE FUNCTION estoque_brinde_xml_preparado_guard() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 IF current_setting('transaction_isolation') NOT IN ('read committed','read uncommitted')
     OR NOT pg_try_advisory_xact_lock(hashtextextended('catalogo.promocao.uso:'||NEW.company_id::text,0)) THEN
    RAISE EXCEPTION 'Reserva de brinde em atualização; repita a operação' USING ERRCODE='55P03';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM catalogo_promocao_uso u WHERE u.company_id=NEW.company_id
               AND u.id=NEW.uso_id AND u.estado='reservado')
    OR NOT EXISTS(SELECT 1 FROM estoque_brinde_intencao_emissao i WHERE i.company_id=NEW.company_id
       AND i.uso_id=NEW.uso_id AND i.autor_id=NEW.autor_id)
    OR EXISTS(SELECT 1 FROM estoque_brinde_intencao_evento e WHERE e.company_id=NEW.company_id AND e.uso_id=NEW.uso_id) THEN
    RAISE EXCEPTION 'XML exige preparação íntegra antes de qualquer tentativa' USING ERRCODE='23514';
 END IF;
 NEW.criado_em=clock_timestamp();
 RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_xml_preparado_admissao BEFORE INSERT ON estoque_brinde_xml_preparado
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_xml_preparado_guard();

-- Sem os bytes exatos persistidos, até o evento de início fica bloqueado.
-- Isso ainda NÃO comprova transmissão nem torna um XML uma NF-e autorizada.
CREATE FUNCTION estoque_brinde_intencao_requer_xml() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM estoque_brinde_xml_preparado x WHERE x.company_id=NEW.company_id
               AND x.uso_id=NEW.uso_id) THEN
    RAISE EXCEPTION 'Tentativa exige XML assinado persistido' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_intencao_evento_requer_xml BEFORE INSERT ON estoque_brinde_intencao_evento
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_intencao_requer_xml();
