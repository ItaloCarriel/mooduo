-- Recepção de uma alegação, NÃO comprovação da venda, hora, terminal ou pagamento.
-- Um candidato continua reservando a cota até conciliação efetiva independente.
CREATE TABLE catalogo_promocao_offline_reconciliacao (
    company_id uuid NOT NULL,
    uso_id uuid NOT NULL,
    uuid_local uuid NOT NULL,
    venda_id uuid NOT NULL,
    payload_sha256 text NOT NULL CHECK(payload_sha256 ~ '^[0-9a-f]{64}$'),
    autor_id uuid NOT NULL REFERENCES core_user(id),
    terminal_declarado uuid NOT NULL,
    ocorrido_em_declarado timestamptz NOT NULL CHECK(isfinite(ocorrido_em_declarado)),
    total_centavos bigint NOT NULL CHECK(total_centavos BETWEEN 1 AND 9999999999999999),
    recebido_em timestamptz NOT NULL DEFAULT clock_timestamp(),
    estado text NOT NULL DEFAULT 'pendente' CHECK(estado='pendente'),
    PRIMARY KEY(company_id,uso_id),
    UNIQUE(company_id,uuid_local),
    UNIQUE(company_id,venda_id),
    FOREIGN KEY(company_id,uso_id) REFERENCES catalogo_promocao_offline_voucher(company_id,uso_id)
);
ALTER TABLE catalogo_promocao_offline_reconciliacao ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_promocao_offline_reconciliacao FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_promocao_offline_reconciliacao_empresa ON catalogo_promocao_offline_reconciliacao
    USING (company_id=ANY(mooduo_allowed_companies()) AND EXISTS (
        SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
        WHERE u.id::text=current_setting('mooduo.user_id',true)
          AND u.ativo AND u.is_admin AND uc.company_id=catalogo_promocao_offline_reconciliacao.company_id))
    WITH CHECK (company_id=ANY(mooduo_allowed_companies())
        AND autor_id::text=current_setting('mooduo.user_id',true) AND EXISTS (
        SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
        WHERE u.id=autor_id AND u.ativo AND u.is_admin
          AND uc.company_id=catalogo_promocao_offline_reconciliacao.company_id));

CREATE FUNCTION catalogo_promocao_offline_reconciliacao_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Alegação offline imutável' USING ERRCODE='23514';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('catalogo.promocao.uso:' || NEW.company_id::text,0));
    -- O horário atribuído pelo banco é somente o horário de recepção.
    NEW.recebido_em := clock_timestamp();
    IF NOT EXISTS (
        SELECT 1 FROM catalogo_promocao_offline_voucher v
        JOIN catalogo_promocao_uso u ON (u.company_id,u.id)=(v.company_id,v.uso_id)
        WHERE (v.company_id,v.uso_id)=(NEW.company_id,NEW.uso_id)
          AND u.estado='reservado' AND u.canal='pdv' AND u.referencia='offline:' || NEW.uuid_local::text
          AND u.snapshot->'documento'->>'venda'=NEW.venda_id::text
          AND v.payload_sha256=NEW.payload_sha256 AND v.impressao=u.impressao
          AND NEW.total_centavos=u.liquido*100 AND NEW.recebido_em>=v.emitido_em
    ) THEN
        RAISE EXCEPTION 'Alegação não corresponde ao candidato da reserva' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER catalogo_promocao_offline_reconciliacao_imutavel BEFORE INSERT OR UPDATE OR DELETE
    ON catalogo_promocao_offline_reconciliacao FOR EACH ROW
    EXECUTE FUNCTION catalogo_promocao_offline_reconciliacao_guard();
