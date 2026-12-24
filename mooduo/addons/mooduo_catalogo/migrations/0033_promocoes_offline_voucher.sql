-- Candidato assinado de uma reserva já confirmada no banco.
-- Não é resgate nem recibo de pagamento. Não habilita cobrança offline.
CREATE TABLE catalogo_promocao_offline_voucher (
    company_id uuid NOT NULL,
    uso_id uuid NOT NULL,
    autor_id uuid NOT NULL REFERENCES core_user(id),
    impressao text NOT NULL CHECK (impressao ~ '^[0-9a-f]{64}$'),
    chave_sha256 text NOT NULL CHECK (chave_sha256 ~ '^[0-9a-f]{64}$'),
    payload bytea NOT NULL CHECK (octet_length(payload) BETWEEN 1 AND 524288),
    payload_sha256 text NOT NULL CHECK (payload_sha256 = encode(sha256(payload),'hex')),
    assinatura bytea NOT NULL CHECK (octet_length(assinatura)=64),
    emitido_em timestamptz NOT NULL,
    expira_em timestamptz NOT NULL CHECK (emitido_em < expira_em),
    PRIMARY KEY(company_id,uso_id),
    FOREIGN KEY(company_id,uso_id) REFERENCES catalogo_promocao_uso(company_id,id)
);
ALTER TABLE catalogo_promocao_offline_voucher ENABLE ROW LEVEL SECURITY;
ALTER TABLE catalogo_promocao_offline_voucher FORCE ROW LEVEL SECURITY;
CREATE POLICY catalogo_promocao_offline_voucher_empresa ON catalogo_promocao_offline_voucher
    USING (company_id=ANY(mooduo_allowed_companies()) AND EXISTS (
        SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
        WHERE u.id::text=current_setting('mooduo.user_id',true)
          AND u.ativo AND u.is_admin AND uc.company_id=catalogo_promocao_offline_voucher.company_id))
    WITH CHECK (company_id=ANY(mooduo_allowed_companies())
        AND autor_id::text=current_setting('mooduo.user_id',true) AND EXISTS (
        SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
        WHERE u.id=autor_id AND u.ativo AND u.is_admin
          AND uc.company_id=catalogo_promocao_offline_voucher.company_id));

CREATE FUNCTION catalogo_promocao_offline_voucher_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Candidato offline imutável' USING ERRCODE='23514';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('catalogo.promocao.uso:' || NEW.company_id::text,0));
    IF NOT EXISTS (
        SELECT 1 FROM catalogo_promocao_uso u
        WHERE (u.company_id,u.id)=(NEW.company_id,NEW.uso_id)
          AND u.canal='pdv' AND u.referencia LIKE 'offline:%' AND u.estado='reservado'
          AND u.impressao=NEW.impressao
          AND NEW.emitido_em>=u.reservado_em
          AND NEW.expira_em=(u.snapshot->'documento'->>'expira_em')::timestamptz
    ) THEN
        RAISE EXCEPTION 'Candidato não corresponde à reserva offline' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER catalogo_promocao_offline_voucher_imutavel BEFORE INSERT OR UPDATE OR DELETE
    ON catalogo_promocao_offline_voucher FOR EACH ROW
    EXECUTE FUNCTION catalogo_promocao_offline_voucher_guard();
