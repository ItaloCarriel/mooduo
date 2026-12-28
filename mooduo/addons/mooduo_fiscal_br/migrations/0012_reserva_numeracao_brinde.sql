-- Numeração NF-e reservada antes de preparar XML de brinde.
-- Sem dependência obrigatória dos módulos de catálogo ou estoque.
-- A sequência existente é por empresa/documento/série, inclusive entre ambientes.
CREATE TABLE fiscal_brinde_numero (
 company_id uuid NOT NULL REFERENCES core_company(id),
 uso_id uuid NOT NULL,
 serie integer NOT NULL CHECK(serie BETWEEN 1 AND 999),
 numero bigint NOT NULL CHECK(numero BETWEEN 1 AND 999999999),
 ambiente integer NOT NULL CHECK(ambiente=2),
 snapshot_sha256 text NOT NULL CHECK(snapshot_sha256 ~ '^[0-9a-f]{64}$'),
 emitente_cnpj text NOT NULL CHECK(emitente_cnpj ~ '^[0-9]{14}$'),
 autor_id uuid NOT NULL REFERENCES core_user(id),
 criado_em timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(company_id,uso_id),
 UNIQUE(company_id,serie,numero)
);
ALTER TABLE fiscal_brinde_numero ENABLE ROW LEVEL SECURITY;
ALTER TABLE fiscal_brinde_numero FORCE ROW LEVEL SECURITY;
-- A sequência ordinária precisa enxergar números reservados mesmo para
-- operadores sem acesso fiscal administrativo; não há modelo nem endpoint.
CREATE POLICY fiscal_brinde_numero_ler ON fiscal_brinde_numero FOR SELECT USING(
 company_id=ANY(mooduo_allowed_companies()));
CREATE POLICY fiscal_brinde_numero_criar ON fiscal_brinde_numero FOR INSERT WITH CHECK(
 company_id=ANY(mooduo_allowed_companies()) AND autor_id::text=current_setting('mooduo.user_id',true)
 AND EXISTS(SELECT 1 FROM core_user u JOIN core_user_company uc ON uc.user_id=u.id
 WHERE u.id=autor_id AND uc.company_id=fiscal_brinde_numero.company_id AND u.ativo AND u.is_admin));

CREATE FUNCTION fiscal_brinde_travar_serie(cid uuid, s integer) RETURNS void LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 IF current_setting('transaction_isolation') NOT IN ('read committed','read uncommitted')
 OR NOT pg_try_advisory_xact_lock(hashtext('fiscal:'||cid::text||':nfe:'||s::text)) THEN
   RAISE EXCEPTION 'Numeração NF-e em atualização; revise e tente de novo.' USING ERRCODE='55P03';
 END IF;
END $$;

CREATE FUNCTION fiscal_brinde_numero_guard() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
DECLARE valido boolean;
BEGIN
 IF TG_OP <> 'INSERT' THEN
   RAISE EXCEPTION 'Reserva de numeração fiscal imutável.' USING ERRCODE='23514';
 END IF;
 -- A instalação é independente; só se pode reservar com o fluxo de brinde presente.
 IF to_regclass('catalogo_promocao_uso') IS NULL OR to_regclass('estoque_promocao_brinde') IS NULL THEN
   RAISE EXCEPTION 'Fluxo de brinde indisponível.' USING ERRCODE='23514';
 END IF;
 IF NOT pg_try_advisory_xact_lock(hashtextextended('catalogo.promocao.uso:'||NEW.company_id::text,0)) THEN
   RAISE EXCEPTION 'Reserva de brinde em atualização.' USING ERRCODE='55P03';
 END IF;
 EXECUTE 'SELECT EXISTS(SELECT 1 FROM catalogo_promocao_uso u
 WHERE u.company_id=$1 AND u.id=$2 AND u.estado=''reservado''
 AND EXISTS (SELECT 1 FROM estoque_promocao_brinde b WHERE b.company_id=u.company_id AND b.uso_id=u.id))'
 INTO valido USING NEW.company_id, NEW.uso_id;
 IF NOT valido THEN
   RAISE EXCEPTION 'Uso de brinde sem reserva física.' USING ERRCODE='23514';
 END IF;
 PERFORM fiscal_brinde_travar_serie(NEW.company_id, NEW.serie);
 -- Não reservar lacuna anterior nem número já usado, mesmo em outro ambiente.
 IF NEW.numero <> (SELECT GREATEST(
   COALESCE((SELECT MAX(numero) FROM fiscal_emitido WHERE company_id=NEW.company_id AND documento='nfe'
             AND serie=NEW.serie),0),
   COALESCE((SELECT MAX(numero) FROM fiscal_brinde_numero WHERE company_id=NEW.company_id
             AND serie=NEW.serie),0))+1) THEN
   RAISE EXCEPTION 'Número NF-e não é o próximo da série.' USING ERRCODE='23514';
 END IF;
 NEW.criado_em=clock_timestamp();
 RETURN NEW;
END $$;
CREATE TRIGGER fiscal_brinde_numero_proteger BEFORE INSERT OR UPDATE OR DELETE ON fiscal_brinde_numero
 FOR EACH ROW EXECUTE FUNCTION fiscal_brinde_numero_guard();

-- Também protege os caminhos que informam número explicitamente, antes do
-- envio pelo emissor padrão. Até integrar a adoção autenticada, NENHUM
-- registro fiscal pode ocupar o número reservado de brinde.
CREATE FUNCTION fiscal_emitido_guard_brinde_numero() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 IF NEW.documento='nfe' AND NEW.origem_modelo='catalogo.promocao.brinde' THEN
   RAISE EXCEPTION 'Emissão de brinde ainda indisponível no emissor comum.' USING ERRCODE='23514';
 END IF;
 IF NEW.documento='nfe' AND NEW.serie IS NOT NULL AND NEW.numero IS NOT NULL THEN
   IF TG_OP='UPDATE' AND ROW(OLD.company_id,OLD.documento,OLD.serie,OLD.numero)
       IS NOT DISTINCT FROM ROW(NEW.company_id,NEW.documento,NEW.serie,NEW.numero) THEN
     RETURN NEW;
   END IF;
   PERFORM fiscal_brinde_travar_serie(NEW.company_id, NEW.serie);
   IF EXISTS(SELECT 1 FROM fiscal_brinde_numero r WHERE r.company_id=NEW.company_id
             AND r.serie=NEW.serie AND r.numero=NEW.numero) THEN
     RAISE EXCEPTION 'Número NF-e reservado para remessa de brinde.' USING ERRCODE='23514';
   END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER fiscal_emitido_guard_brinde_numero BEFORE INSERT OR UPDATE OF company_id,documento,serie,numero,origem_modelo
 ON fiscal_emitido FOR EACH ROW EXECUTE FUNCTION fiscal_emitido_guard_brinde_numero();
