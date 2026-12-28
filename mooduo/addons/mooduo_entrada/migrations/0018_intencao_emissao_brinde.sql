-- Metadados de preparação fiscal; jamais uma prova do autorizador.
-- Sem dependência do emissor opcional e sem criar documento, número ou saída.
CREATE TABLE estoque_brinde_intencao_emissao (
    company_id uuid NOT NULL,
    uso_id uuid NOT NULL,
    ponto_id uuid NOT NULL,
    ambiente smallint NOT NULL CHECK(ambiente IN (1,2)),
    emitente_cnpj text NOT NULL CHECK(emitente_cnpj ~ '^[0-9]{14}$'),
    serie integer NOT NULL CHECK(serie BETWEEN 0 AND 999),
    numero integer NOT NULL CHECK(numero BETWEEN 1 AND 999999999),
    chave text NOT NULL CHECK(chave ~ '^[0-9]{44}$'),
    emissao timestamptz NOT NULL,
    pacote_xsd text NOT NULL CHECK(length(btrim(pacote_xsd)) BETWEEN 1 AND 120),
    snapshot_sha256 text NOT NULL CHECK(snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    xml_sha256 text NOT NULL CHECK(xml_sha256 ~ '^[0-9a-f]{64}$'),
    certificado_sha256 text NOT NULL CHECK(certificado_sha256 ~ '^[0-9a-f]{64}$'),
    autor_id uuid NOT NULL REFERENCES core_user(id),
    criado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(company_id,uso_id),
    FOREIGN KEY(company_id,uso_id) REFERENCES catalogo_promocao_uso(company_id,id),
    FOREIGN KEY(company_id,ponto_id) REFERENCES estoque_ponto(company_id,id),
    UNIQUE(company_id,ambiente,chave),
    UNIQUE(company_id,ambiente,emitente_cnpj,serie,numero),
    CHECK(substring(chave,7,14)=emitente_cnpj AND substring(chave,21,2)='55'
       AND substring(chave,23,3)=lpad(serie::text,3,'0')
       AND substring(chave,26,9)=lpad(numero::text,9,'0') AND substring(chave,35,1)='1'),
    CHECK(NOT (serie=999 AND numero=1 AND substring(chave,36,8)='12345678'))
);
-- Estes eventos descrevem a preparação, NÃO confirmação, retorno ou autorização.
-- Uma tentativa desconhecida não pode iniciar nova remessa automaticamente.
CREATE TABLE estoque_brinde_intencao_evento (
    company_id uuid NOT NULL,
    uso_id uuid NOT NULL,
    acao text NOT NULL CHECK(acao IN ('envio_iniciado','retorno_desconhecido')),
    autor_id uuid NOT NULL REFERENCES core_user(id),
    criado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(company_id,uso_id,acao),
    FOREIGN KEY(company_id,uso_id) REFERENCES estoque_brinde_intencao_emissao(company_id,uso_id)
);
CREATE FUNCTION estoque_brinde_intencao_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Intenção de emissão e histórico são imutáveis' USING ERRCODE='23514';
END $$;
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['estoque_brinde_intencao_emissao','estoque_brinde_intencao_evento'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
    EXECUTE format('CREATE POLICY %I ON %I FOR SELECT USING(company_id=ANY(mooduo_allowed_companies()))',
                   t||'_ler',t);
    EXECUTE format('CREATE POLICY %I ON %I FOR INSERT WITH CHECK(company_id=ANY(mooduo_allowed_companies())
       AND autor_id::text=current_setting(''mooduo.user_id'',true)
       AND EXISTS(SELECT 1 FROM core_user u WHERE u.id=autor_id AND u.ativo AND u.is_admin))',t||'_criar',t);
    EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON %I FOR EACH ROW
       EXECUTE FUNCTION estoque_brinde_intencao_imutavel()',t||'_imutavel',t);
  END LOOP;
END $$;
CREATE FUNCTION estoque_brinde_intencao_guard() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    IF current_setting('transaction_isolation') NOT IN ('read committed','read uncommitted')
        OR NOT pg_try_advisory_xact_lock(hashtextextended('catalogo.promocao.uso:'||NEW.company_id::text,0)) THEN
        RAISE EXCEPTION 'Reserva de brinde em atualização; repita a operação' USING ERRCODE='55P03';
    END IF;
    IF NOT EXISTS(SELECT 1 FROM core_company c WHERE c.id=NEW.company_id
           AND c.cnpj=NEW.emitente_cnpj AND c.ativo)
       OR NOT EXISTS(SELECT 1 FROM catalogo_promocao_uso u
       WHERE u.company_id=NEW.company_id AND u.id=NEW.uso_id AND u.estado='reservado'
       AND NEW.emissao>=date_trunc('second',u.reservado_em) AND NEW.emissao<=clock_timestamp())
       OR NOT EXISTS(SELECT 1 FROM estoque_promocao_brinde e
         WHERE e.company_id=NEW.company_id AND e.uso_id=NEW.uso_id AND e.ponto_id=NEW.ponto_id)
       OR EXISTS(SELECT 1 FROM catalogo_promocao_brinde b
         LEFT JOIN estoque_promocao_brinde e ON (e.company_id,e.uso_id,e.regra_id,e.item)=
                                               (b.company_id,b.uso_id,b.regra_id,b.item)
         WHERE b.company_id=NEW.company_id AND b.uso_id=NEW.uso_id
         AND e.ponto_id IS DISTINCT FROM NEW.ponto_id) THEN
        RAISE EXCEPTION 'Intenção de emissão exige reserva física ativa e íntegra' USING ERRCODE='23514';
    END IF;
    NEW.criado_em=clock_timestamp();
    RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_intencao_admissao BEFORE INSERT ON estoque_brinde_intencao_emissao
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_intencao_guard();

CREATE FUNCTION estoque_brinde_intencao_evento_guard() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    IF current_setting('transaction_isolation') NOT IN ('read committed','read uncommitted')
        OR NOT pg_try_advisory_xact_lock(hashtextextended('catalogo.promocao.uso:'||NEW.company_id::text,0)) THEN
        RAISE EXCEPTION 'Reserva de brinde em atualização; repita a operação' USING ERRCODE='55P03';
    END IF;
    IF NOT EXISTS(SELECT 1 FROM catalogo_promocao_uso u WHERE u.company_id=NEW.company_id
                   AND u.id=NEW.uso_id AND u.estado='reservado')
       OR (NEW.acao='retorno_desconhecido' AND NOT EXISTS(
          SELECT 1 FROM estoque_brinde_intencao_evento e WHERE e.company_id=NEW.company_id
           AND e.uso_id=NEW.uso_id AND e.acao='envio_iniciado')) THEN
        RAISE EXCEPTION 'Evento de emissão fora da sequência' USING ERRCODE='23514';
    END IF;
    NEW.criado_em=clock_timestamp();
    RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_intencao_evento_sequencia BEFORE INSERT ON estoque_brinde_intencao_evento
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_intencao_evento_guard();
