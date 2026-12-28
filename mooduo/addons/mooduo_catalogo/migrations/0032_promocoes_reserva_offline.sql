-- Cota offline preparada exclusivamente no servidor conectado. A reserva permanece
-- ocupada mesmo após vencer: uma venda desconectada pode ainda não ter sido enviada.
-- Sem conciliação, nenhuma rotina monetária pode confirmá-la ou devolvê-la.
CREATE FUNCTION catalogo_promocao_offline_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.canal='pdv' AND OLD.referencia LIKE 'offline:%' THEN
        RAISE EXCEPTION 'Reserva offline exige conciliação própria' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER catalogo_promocao_offline_ciclo
    BEFORE UPDATE OR DELETE ON catalogo_promocao_uso
    FOR EACH ROW EXECUTE FUNCTION catalogo_promocao_offline_guard();

CREATE FUNCTION catalogo_promocao_offline_consumo_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM catalogo_promocao_uso u
        WHERE (u.company_id,u.id)=(OLD.company_id,OLD.uso_id)
          AND u.canal='pdv' AND u.referencia LIKE 'offline:%'
    ) THEN
        RAISE EXCEPTION 'Cota offline não pode ser alterada' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    IF EXISTS (
        SELECT 1 FROM catalogo_promocao_uso u
        WHERE (u.company_id,u.id)=(NEW.company_id,NEW.uso_id)
          AND u.canal='pdv' AND u.referencia LIKE 'offline:%'
    ) THEN
        RAISE EXCEPTION 'Cota offline não pode ser alterada' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER catalogo_promocao_offline_consumo_imutavel
    BEFORE UPDATE OR DELETE ON catalogo_promocao_consumo
    FOR EACH ROW EXECUTE FUNCTION catalogo_promocao_offline_consumo_guard();

ALTER TABLE catalogo_promocao_uso ADD CONSTRAINT catalogo_promocao_offline_identidade
CHECK (canal <> 'pdv' OR referencia NOT LIKE 'offline:%' OR (
    estado='reservado' AND liquido < bruto AND
    (snapshot->'documento'->>'tipo' = 'cota_offline_v1') IS TRUE AND
    (referencia = 'offline:' || (snapshot->'documento'->>'uuid_local')) IS TRUE AND
    (snapshot->'documento'->>'venda' ~ '^[0-9a-f-]{36}$') IS TRUE AND
    (snapshot->'documento'->>'caixa' ~ '^[0-9a-f-]{36}$') IS TRUE AND
    (snapshot->'documento'->>'sessao' ~ '^[0-9a-f-]{36}$') IS TRUE AND
    (snapshot->'documento'->>'forma' ~ '^[0-9a-f-]{36}$') IS TRUE
));
CREATE UNIQUE INDEX catalogo_promocao_offline_venda
    ON catalogo_promocao_uso(company_id, (snapshot->'documento'->>'venda'))
    WHERE canal='pdv' AND referencia LIKE 'offline:%';
