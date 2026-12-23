-- Revisões sucessivas no mesmo dia e aprovação/revogação append-only.
-- Minutas anteriores seguem sem aprovação; não há backfill de autorização.
ALTER TABLE estoque_brinde_config_fiscal ADD COLUMN revisao integer NOT NULL DEFAULT 1 CHECK(revisao>0);
DO $$
DECLARE nome text;
BEGIN
    SELECT conname INTO STRICT nome FROM pg_constraint
      WHERE conrelid='estoque_brinde_config_fiscal'::regclass AND contype='u';
    EXECUTE format('ALTER TABLE estoque_brinde_config_fiscal DROP CONSTRAINT %I',nome);
END $$;
CREATE UNIQUE INDEX estoque_brinde_fiscal_revisao
 ON estoque_brinde_config_fiscal(company_id,produto_id,ponto_id,uf_origem,uf_destino,
 municipio_origem,municipio_destino,crt,ind_ie,ind_final,inicio,revisao);
CREATE UNIQUE INDEX estoque_brinde_fiscal_empresa_identidade ON estoque_brinde_config_fiscal(company_id,id);

CREATE FUNCTION estoque_brinde_fiscal_travar(c uuid) RETURNS void LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    IF current_setting('transaction_isolation') NOT IN ('read committed','read uncommitted') THEN
        RAISE EXCEPTION 'Configuração fiscal de brinde requer READ COMMITTED' USING ERRCODE='25000';
    END IF;
    IF NOT pg_try_advisory_xact_lock(hashtextextended('mooduo:brinde:fiscal:'||c::text,0)) THEN
        RAISE EXCEPTION 'Configuração fiscal de brinde em atualização' USING ERRCODE='55P03';
    END IF;
END $$;
CREATE FUNCTION estoque_brinde_fiscal_nova_revisao() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
    PERFORM estoque_brinde_fiscal_travar(NEW.company_id);
    SELECT coalesce(max(revisao),0)+1 INTO NEW.revisao FROM estoque_brinde_config_fiscal
     WHERE (company_id,produto_id,ponto_id,uf_origem,uf_destino,municipio_origem,municipio_destino,crt,ind_ie,ind_final,inicio)
           =(NEW.company_id,NEW.produto_id,NEW.ponto_id,NEW.uf_origem,NEW.uf_destino,NEW.municipio_origem,
             NEW.municipio_destino,NEW.crt,NEW.ind_ie,NEW.ind_final,NEW.inicio);
    NEW.criado_em=now();
    RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_fiscal_revisao_guard BEFORE INSERT ON estoque_brinde_config_fiscal
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_fiscal_nova_revisao();

CREATE TABLE estoque_brinde_fiscal_evento(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 company_id uuid NOT NULL, config_id uuid NOT NULL,
 acao text NOT NULL CHECK(acao IN ('aprovar','revogar')),
 autor_id uuid NOT NULL REFERENCES core_user(id),
 motivo text NOT NULL CHECK(length(btrim(motivo)) BETWEEN 1 AND 2000),
 snapshot jsonb, criado_em timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(company_id,config_id) REFERENCES estoque_brinde_config_fiscal(company_id,id),
 UNIQUE(config_id,acao),
 CHECK((acao='aprovar' AND snapshot IS NOT NULL AND jsonb_typeof(snapshot)='object')
       OR (acao='revogar' AND snapshot IS NULL))
);
ALTER TABLE estoque_brinde_fiscal_evento ENABLE ROW LEVEL SECURITY;
ALTER TABLE estoque_brinde_fiscal_evento FORCE ROW LEVEL SECURITY;
CREATE POLICY estoque_brinde_fiscal_evento_ler ON estoque_brinde_fiscal_evento FOR SELECT
 USING(company_id=ANY(mooduo_allowed_companies()));
CREATE POLICY estoque_brinde_fiscal_evento_criar ON estoque_brinde_fiscal_evento FOR INSERT WITH CHECK(
 company_id=ANY(mooduo_allowed_companies())
 AND autor_id::text=current_setting('mooduo.user_id',true)
 AND EXISTS(SELECT 1 FROM core_user u WHERE u.id=autor_id AND u.ativo AND u.is_admin));
CREATE TRIGGER estoque_brinde_fiscal_evento_imutavel BEFORE UPDATE OR DELETE ON estoque_brinde_fiscal_evento
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_config_fiscal_imutavel();
CREATE FUNCTION estoque_brinde_fiscal_evento_guard() RETURNS trigger LANGUAGE plpgsql VOLATILE AS $$
BEGIN
 PERFORM estoque_brinde_fiscal_travar(NEW.company_id);
 IF NEW.acao='revogar' AND NOT EXISTS(SELECT 1 FROM estoque_brinde_fiscal_evento
     WHERE company_id=NEW.company_id AND config_id=NEW.config_id AND acao='aprovar') THEN
    RAISE EXCEPTION 'A minuta ainda não foi aprovada' USING ERRCODE='23514';
 END IF;
 IF NEW.acao='aprovar' AND EXISTS(SELECT 1 FROM estoque_brinde_fiscal_evento
     WHERE company_id=NEW.company_id AND config_id=NEW.config_id AND acao='revogar') THEN
    RAISE EXCEPTION 'Minuta revogada; crie nova revisão' USING ERRCODE='23514';
 END IF;
 NEW.criado_em=now();
 RETURN NEW;
END $$;
CREATE TRIGGER estoque_brinde_fiscal_evento_sequencia BEFORE INSERT ON estoque_brinde_fiscal_evento
 FOR EACH ROW EXECUTE FUNCTION estoque_brinde_fiscal_evento_guard();
