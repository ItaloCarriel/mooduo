-- Preserva a prova comercial/fiscal congelada após a reserva.
-- Transições do estado e datas do ciclo continuam possíveis.
CREATE FUNCTION catalogo_promocao_uso_snapshot_imutavel() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.id,NEW.company_id,NEW.canal,NEW.referencia,NEW.impressao,
        NEW.bruto,NEW.liquido,NEW.snapshot,NEW.reservado_em)
       IS DISTINCT FROM
       (OLD.id,OLD.company_id,OLD.canal,OLD.referencia,OLD.impressao,
        OLD.bruto,OLD.liquido,OLD.snapshot,OLD.reservado_em) THEN
        RAISE EXCEPTION 'Snapshot de promoção imutável' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER catalogo_promocao_uso_snapshot_guard
    BEFORE UPDATE ON catalogo_promocao_uso FOR EACH ROW
    EXECUTE FUNCTION catalogo_promocao_uso_snapshot_imutavel();
