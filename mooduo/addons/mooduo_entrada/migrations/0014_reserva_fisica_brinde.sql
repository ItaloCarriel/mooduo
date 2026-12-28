-- Reserva física de brinde: não é uma saída, faturamento ou promessa no canal.
-- Entrada depende de Catálogo; a dependência nunca é no sentido inverso.
CREATE UNIQUE INDEX catalogo_promocao_brinde_identidade_fisica
    ON catalogo_promocao_brinde(company_id,uso_id,regra_id,item,produto_id,quantidade_brinde);
CREATE UNIQUE INDEX estoque_ponto_empresa_identidade ON estoque_ponto(company_id,id);

CREATE TABLE estoque_promocao_brinde (
    company_id uuid NOT NULL,
    uso_id uuid NOT NULL,
    regra_id uuid NOT NULL,
    item text NOT NULL,
    ponto_id uuid NOT NULL,
    produto_id uuid NOT NULL,
    quantidade numeric(16,3) NOT NULL CHECK (quantidade > 0 AND quantidade <> 'NaN'::numeric),
    criado_em timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(uso_id,regra_id,item),
    FOREIGN KEY(company_id,ponto_id) REFERENCES estoque_ponto(company_id,id),
    FOREIGN KEY(company_id,uso_id,regra_id,item,produto_id,quantidade)
        REFERENCES catalogo_promocao_brinde(company_id,uso_id,regra_id,item,produto_id,quantidade_brinde)
);
CREATE INDEX estoque_promocao_brinde_saldo
    ON estoque_promocao_brinde(company_id,ponto_id,produto_id);
ALTER TABLE estoque_promocao_brinde ENABLE ROW LEVEL SECURITY;
ALTER TABLE estoque_promocao_brinde FORCE ROW LEVEL SECURITY;
CREATE POLICY estoque_promocao_brinde_empresa ON estoque_promocao_brinde
    USING (company_id = ANY(mooduo_allowed_companies()))
    WITH CHECK (company_id = ANY(mooduo_allowed_companies()));

-- TODOS os movimentos e reservas usam a mesma trava até o fim da transação.
-- Não aguardar uma segunda chave: importações/faturas podem adquirir pontos
-- em ordem diferente. Uma disputa provoca retry da transação inteira, não
-- deadlock ou venda da última unidade duas vezes. A leitura VOLATILE após a
-- trava tem snapshot atualizado em READ COMMITTED (padrão do Mooduo).
CREATE FUNCTION estoque_travar_reserva_brinde(c uuid, p uuid, i uuid)
RETURNS void LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    IF current_setting('transaction_isolation') NOT IN ('read committed','read uncommitted') THEN
        RAISE EXCEPTION 'Movimento/reserva de estoque requer READ COMMITTED' USING ERRCODE='25000';
    END IF;
    IF NOT pg_try_advisory_xact_lock(hashtextextended(
        'mooduo:estoque-reserva-brinde:' || c::text || ':' || p::text || ':' || i::text, 0)) THEN
        RAISE EXCEPTION 'Estoque em atualização; repita a operação' USING ERRCODE='55P03';
    END IF;
END;
$$;

CREATE FUNCTION estoque_conferir_reserva_brinde(c uuid, p uuid, i uuid)
RETURNS void LANGUAGE plpgsql VOLATILE AS $$
DECLARE reservada numeric; saldo numeric; sem_lote numeric;
BEGIN
    SELECT coalesce(sum(quantidade),0) INTO reservada FROM estoque_promocao_brinde
      WHERE company_id=c AND ponto_id=p AND produto_id=i;
    -- Preserva o comportamento legado (saldo negativo permitido sem reserva).
    IF reservada = 0 THEN RETURN; END IF;
    SELECT coalesce(sum(quantidade),0),
           coalesce(sum(quantidade) FILTER (WHERE coalesce(lote,'')=''),0)
      INTO saldo, sem_lote FROM estoque_movimento
     WHERE company_id=c AND ponto_id=p AND produto_id=i;
    IF saldo = 'NaN'::numeric OR sem_lote = 'NaN'::numeric
       OR saldo < reservada OR sem_lote < reservada THEN
        RAISE EXCEPTION 'Estoque disponível insuficiente: quantidade reservada para brindes'
            USING ERRCODE='23514';
    END IF;
END;
$$;

CREATE FUNCTION estoque_guardar_movimento_brinde()
RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    IF TG_OP='UPDATE' THEN
        IF (OLD.company_id,OLD.ponto_id,OLD.produto_id,OLD.quantidade,OLD.lote)
            IS NOT DISTINCT FROM (NEW.company_id,NEW.ponto_id,NEW.produto_id,NEW.quantidade,NEW.lote) THEN
            RETURN NULL;
        END IF;
    END IF;
    -- AFTER ROW vê o saldo resultante inclusive em INSERT/UPDATE em lote.
    -- Uma violação desfaz a instrução, inclusive movimentos já inseridos.
    IF TG_OP<>'INSERT' THEN
        PERFORM estoque_travar_reserva_brinde(OLD.company_id,OLD.ponto_id,OLD.produto_id);
        PERFORM estoque_conferir_reserva_brinde(OLD.company_id,OLD.ponto_id,OLD.produto_id);
    END IF;
    IF TG_OP<>'DELETE' THEN
        PERFORM estoque_travar_reserva_brinde(NEW.company_id,NEW.ponto_id,NEW.produto_id);
        PERFORM estoque_conferir_reserva_brinde(NEW.company_id,NEW.ponto_id,NEW.produto_id);
    END IF;
    RETURN NULL;
END;
$$;
CREATE TRIGGER estoque_movimento_reserva_brinde
AFTER INSERT OR UPDATE OR DELETE ON estoque_movimento
FOR EACH ROW EXECUTE FUNCTION estoque_guardar_movimento_brinde();

CREATE FUNCTION estoque_admitir_reserva_brinde()
RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    -- Só admissão; a liberação/consumo dependerá da conciliação própria.
    IF TG_OP<>'INSERT' THEN
        RAISE EXCEPTION 'Reserva física exige conciliação fiscal e de estoque' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM catalogo_promocao_uso u
        WHERE u.company_id=NEW.company_id AND u.id=NEW.uso_id AND u.estado='reservado'
        FOR SHARE
    ) THEN
        RAISE EXCEPTION 'Utilização de brinde não reservada' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM estoque_ponto p
        WHERE p.company_id=NEW.company_id AND p.id=NEW.ponto_id AND p.ativo
        FOR SHARE
    ) THEN
        RAISE EXCEPTION 'Ponto de estoque de brinde inválido' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM core_produto p WHERE p.id=NEW.produto_id
          AND (p.company_id IS NULL OR p.company_id=NEW.company_id)
          AND p.ativo AND p.deleted_at IS NULL AND NOT p.controla_lote AND NOT p.mao_de_obra
        FOR SHARE
    ) THEN
        RAISE EXCEPTION 'Produto de brinde precisa ser ativo e sem controle de lote' USING ERRCODE='23514';
    END IF;
    PERFORM estoque_travar_reserva_brinde(NEW.company_id,NEW.ponto_id,NEW.produto_id);
    RETURN NEW;
END;
$$;
CREATE TRIGGER estoque_promocao_brinde_admissao
BEFORE INSERT OR UPDATE OR DELETE ON estoque_promocao_brinde
FOR EACH ROW EXECUTE FUNCTION estoque_admitir_reserva_brinde();

CREATE FUNCTION estoque_validar_reserva_brinde_inserida()
RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    PERFORM estoque_conferir_reserva_brinde(NEW.company_id,NEW.ponto_id,NEW.produto_id);
    RETURN NULL;
END;
$$;
CREATE TRIGGER estoque_promocao_brinde_conferencia
AFTER INSERT ON estoque_promocao_brinde
FOR EACH ROW EXECUTE FUNCTION estoque_validar_reserva_brinde_inserida();
