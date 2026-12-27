-- O papel do ERP é dono das tabelas mas não é superusuário: FORCE RLS.
-- Identidade é aplicada temporariamente pelo servidor na consulta autenticada.
ALTER TABLE core_trial_grant ENABLE ROW LEVEL SECURITY;
ALTER TABLE core_trial_grant FORCE ROW LEVEL SECURITY;

CREATE POLICY core_trial_grant_leitura_propria ON core_trial_grant
  FOR SELECT USING (user_id::text = current_setting('mooduo.user_id', true));
-- Ausência de políticas INSERT/UPDATE/DELETE: o runtime não escreve o grant.

CREATE FUNCTION core_trial_exige_superusuario() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=current_user AND rolsuper) THEN
    RAISE EXCEPTION 'A avaliação só pode ser administrada pelo canal técnico autorizado.'
      USING ERRCODE='42501';
  END IF;
  RETURN NULL;
END;
$$;

-- RLS não controla TRUNCATE; o bloqueio é explícito. DDL de um dono
-- privilegiado não faz parte da fronteira de segurança desta etapa.
CREATE TRIGGER core_trial_grant_truncar BEFORE TRUNCATE ON core_trial_grant
  FOR EACH STATEMENT EXECUTE FUNCTION core_trial_exige_superusuario();

CREATE FUNCTION core_trial_proteger_marcador() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
DECLARE sensivel boolean;
BEGIN
  IF TG_OP = 'INSERT' THEN
    sensivel := NEW.trial_controlado;
  ELSIF TG_OP = 'UPDATE' THEN
    sensivel := NEW.trial_controlado IS DISTINCT FROM OLD.trial_controlado;
  ELSE
    sensivel := OLD.trial_controlado;
  END IF;
  IF sensivel AND NOT EXISTS
       (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=current_user AND rolsuper) THEN
    RAISE EXCEPTION 'O marcador da avaliação não pode ser alterado pelo ERP.'
      USING ERRCODE='42501';
  END IF;
  IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER core_trial_marcador BEFORE INSERT OR UPDATE OR DELETE ON core_user
  FOR EACH ROW EXECUTE FUNCTION core_trial_proteger_marcador();
